import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { categoryLabels } from "./taxonomy.ts";
import { ModelLabelEditor, type LabelResetPreview, type ModelConfiguration } from "./ModelLabelEditor";
import type { StatusSnapshot } from "./engineStatus";
import { engineStatus, engineStatusText } from "./useEngineStatus";

type Step = {
  component: string;
  capability: string;
  max_candidates?: number;
  decoder?: {
    version: 1;
    mode: "argmax" | "constrained";
    min_confidence: number;
    outside_bias: number;
    normalize_arabic: boolean;
  };
};
type Budget = { max_latency_ms: number; max_memory_mb: number; max_invocations: number };
type Profile = {
  id?: string;
  schema: 1;
  name: string;
  policy: "static";
  legacy_nlp: boolean;
  languages: string[];
  budget: Budget;
  steps: Step[];
  recipe?: { id: string; version: number };
};
type Adapter = { adapter: string; capability: string | null; languages?: string[]; labels?: string[] };
type Model = {
  id: string;
  name: string;
  version: string;
  license: string;
  size: number;
  loaded: boolean;
  configurable: boolean;
  execution_status?: string;
  runtime?: string | null;
  compatibility_note?: string;
  adapters: Adapter[];
  files: Record<string, { size: number; sha256: string }>;
  source?: { repository: string; revision: string };
};
type CatalogModel = {
  id: string;
  name: string;
  revision: string;
  license: string;
  size: number;
  languages: string[];
  source: string;
  installed_id: string | null;
  capability?: string;
  runtime?: string;
  experimental?: boolean;
};

const glinerName = "GLiNER2.5 Multi";
const glinerNote = "Requires the optional GLiNER CPU runtime. Review its suggestions before applying replacements.";
const modelDescriptions: Record<string, string> = {
  [glinerName]: "Suggests names of people, organizations, and places in Arabic, English, French, and Spanish.",
  "Horizon-Labs/pii-redactor-small": "Finds names, contact details, account identifiers, and other personal information.",
  "Horizon-Labs/pii-redactor-base": "Finds names, contact details, account identifiers, and other personal information.",
  "Wismut/nym-pii-multilingual-small": "Finds names, addresses, contact details, and other personal identifiers across languages.",
  "Wismut/nym-pii-multilingual": "Finds names, addresses, contact details, and other personal identifiers across languages.",
};

function displayModelName(name: string) {
  return /^GLiNER2\.5 Multi(?: \(experimental\))?$/i.test(name) ? glinerName : name;
}

function modelSummary(name: string, size: number, status: string) {
  const description = Object.hasOwn(modelDescriptions, name) ? modelDescriptions[name] : undefined;
  return <summary className="model-summary">
    <strong>{name}</strong><span>{readableSize(size)} · {status}</span>
    {description && <small className="model-description">{description}</small>}
  </summary>;
}
type Metric = {
  component: string;
  capability: string;
  invocations: number;
  failures: number;
  model_calls: number;
  latency_ms: number;
  memory_bytes: number | null;
  decision: string;
};
type Algorithm = {
  id: string;
  name: string;
  capabilities: string[];
  mandatory: boolean;
  languages?: string[] | null;
  description?: string;
  experimental?: boolean;
};
type ProfileOption = Pick<Algorithm, "id" | "name" | "description" | "experimental" | "languages">;
export type EngineStatus = {
  tracer_pack?: {source: string; ready: boolean};
  active_profile: string | null;
  custom_categories: string[];
  profiles: Profile[];
  models: Model[];
  catalog?: CatalogModel[];
  profile_template?: Profile;
  recommended_profile?: { id: string; version: number; name: string; saved_id: string | null; models: CatalogModel[] };
  runtime_capabilities?: { legacy: { languages: Record<string, boolean> } };
  algorithms: Algorithm[];
  last_run: { complete: boolean; status?: string; language?: string; metrics: Metric[] } | null;
};
type Download = {
  id: string;
  status: "running" | "pausing" | "paused" | "interrupted" | "cancelling" | "finished" | "cancelled" | "failed";
  progress: { received: number; total: number | null; file: string } | null;
  error: string | null;
};

const capabilities: Record<string, string> = {
  span_detection: "Sensitive span detection",
  candidate_generation: "Contextual candidate generation",
  contextual_classification: "Contextual classification",
  candidate_adjudication: "Candidate verification",
  detection_fusion: "Detection fusion",
  entity_ranking: "Entity ranking",
  privacy_verification: "Source offset verification",
};
const languages: Record<string, string> = { en: "English", fr: "French", es: "Spanish", ar: "Arabic" };
const modelStatus: Record<string, string> = {
  compatible: "Compatible · installed",
  missing_artifacts: "Model files missing",
  corrupt: "Installed artifact changed or is unsafe",
  missing_runtime: "Missing optional runtime",
  runtime_unusable: "Optional runtime could not start",
  needs_configuration: "Needs configuration",
  incompatible: "Incompatible or research artifact",
};
const outcomes: Record<string, string> = {
  complete: "completed", timeout: "timed out", cancelled: "cancelled",
  model_unavailable: "model unavailable", invalid_model: "invalid model",
  out_of_memory: "out of memory", memory_budget: "memory limit reached",
  invocation_budget: "invocation limit reached", unsupported_input: "unsupported input",
};

function config<T>(action: string, id?: string, profile?: Omit<Profile, "id">) {
  return invoke<T>("engine_configuration", { action, id, profile });
}

function readableSize(size: number) {
  if (size < 1_000) return `${size} B`;
  if (size < 1_000_000) return `${(size / 1_000).toFixed(1)} KB`;
  return `${(size / 1_000_000).toFixed(1)} MB`;
}

export function EnginePanel({ view, visible, busy, onBusy, onProfileChanged, onShowModels, statusRead }: {
  view: "Model Library" | "Profiles";
  visible: boolean;
  busy: boolean;
  onBusy: (busy: boolean) => void;
  onProfileChanged: () => void;
  onShowModels: () => void;
  statusRead: StatusSnapshot<EngineStatus>;
}) {
  const { snapshot: status, phase } = statusRead;
  const [download, setDownload] = useState<Download | null>(null);
  const [source, setSource] = useState("");
  const lastFinishedDownload = useRef("");
  const [modelEditor, setModelEditor] = useState<{
    id: string; configuration: ModelConfiguration; resetPreview?: LabelResetPreview;
  } | null>(null);
  const [draft, setDraft] = useState<Profile | null>(null);
  const [error, setError] = useState("");
  const [pollError, setPollError] = useState("");
  const [message, setMessage] = useState("");
  const [changingDownload, setChangingDownload] = useState(false);
  const downloading = download?.status === "running" || download?.status === "pausing" || download?.status === "cancelling";
  const resumable = download?.status === "paused" || download?.status === "interrupted";

  useEffect(() => {
    if (!visible && !downloading) return;
    let alive = true;
    let timer: number | undefined;
    async function poll() {
      try {
        const job = await invoke<Download | null>("model_download_status");
        if (!alive) return;
        setPollError("");
        setDownload(job);
        if (job?.status === "finished" && job.id !== lastFinishedDownload.current) {
          lastFinishedDownload.current = job.id;
          if (!["detection", "model_operation"].includes(engineStatus.getSnapshot().phase)) {
            engineStatus.invalidate();
            void engineStatus.refresh();
          }
        }
        const running = job?.status === "running" || job?.status === "pausing" || job?.status === "cancelling";
        if (running || visible) timer = window.setTimeout(() => void poll(), running ? 350 : 1000);
      } catch (error) {
        if (alive) {
          setPollError(String(error));
          timer = window.setTimeout(() => void poll(), 1000);
        }
      }
    }
    void poll();
    return () => { alive = false; window.clearTimeout(timer); };
  }, [visible, downloading]);

  async function perform(action: () => Promise<unknown>, changed = false) {
    if (busy) return;
    engineStatus.invalidate("model_operation");
    onBusy(true);
    setError("");
    setMessage("");
    try {
      await action();
      if (changed) onProfileChanged();
    } catch (error) {
      setError(String(error));
    } finally {
      onBusy(false);
      void engineStatus.refresh();
    }
  }

  async function localImport(kind: "model_file" | "model_directory" | "profile") {
    await perform(async () => {
      const result = await invoke<Model | Profile | null>("import_engine_file", { kind });
      if (result) setMessage(kind === "profile" ? "Profile imported." : "Model installed.");
    });
  }

  async function downloadModel(modelSource: string) {
    await perform(async () => {
      const job = await invoke<Download>("start_model_download", { source: modelSource, authorized: true });
      setDownload(job);
    });
  }

  async function repairModel(model: Model) {
    await perform(async () => {
      if (model.loaded) await config("model_unload", model.id);
      const job = await invoke<Download>("start_model_download", { modelId: model.id, authorized: true });
      setModelEditor(null);
      setDownload(job);
    });
  }

  async function changeDownload(action: "pause" | "resume" | "cancel") {
    if (!download || changingDownload) return;
    setChangingDownload(true);
    setError("");
    try {
      if (action === "resume") {
        setDownload(await invoke<Download>("resume_model_download", { id: download.id }));
      } else {
        await invoke(`${action}_model_download`, { id: download.id });
        setDownload(await invoke<Download | null>("model_download_status"));
      }
    } catch (failure) {
      setError(String(failure));
    } finally {
      setChangingDownload(false);
    }
  }

  const active = status?.profiles.find(profile => profile.id === status.active_profile);
  const recommended = status?.recommended_profile;
  const [choice, setChoice] = useState("");
  const packs = [
    {name:"Multilingual", langs:["en","fr","es","ar"], ids:["horizon-small","nym-small"], shared:false},
    ...["en","fr","es"].map(l => ({name:languages[l], langs:[l], ids:[] as string[], shared:true})),
    {name:"Arabic", langs:["ar"], ids:["horizon-small","nym-base"], shared:false},
  ];
  const recommendedMissing = recommended?.models.some(model => !model.installed_id);
  const recommendedNeedsRepair = recommended?.models.some(model => model.installed_id &&
    status?.models.find(item => item.id === model.installed_id)?.execution_status !== "compatible");

  const optionsFor = (capability: string): ProfileOption[] => [
    ...(status?.algorithms ?? []).filter(item => !item.mandatory && item.capabilities.includes(capability)),
    ...(status?.models ?? []).filter(item => item.adapters.some(adapter => adapter.capability === capability))
      .map(item => ({ id: `model:${item.id}`, name: displayModelName(item.name),
        description: ["missing_runtime", "runtime_unusable"].includes(item.execution_status ?? "")
          ? modelStatus[item.execution_status ?? ""] : displayModelName(item.name) === glinerName
            ? glinerNote : item.runtime ?? undefined,
        languages: item.adapters.find(adapter => adapter.capability === capability)?.languages })),
  ];
  const series = Object.keys(capabilities).slice(0, 6);
  const sharedLanguages = (profile: Profile) => {
    const detectors = profile.steps.filter(step => step.capability === "span_detection");
    if (profile.legacy_nlp || !detectors.length) return [];
    const options = optionsFor("span_detection").filter(option => detectors.some(step => step.component === option.id));
    return profile.languages.filter(language =>
      !options.some(option => !option.languages || option.languages.includes(language)));
  };
  function changeSteps(capability: string, components: string[]) {
    if (!draft) return;
    const steps = series.flatMap(task => task === capability
      ? components.map(component => draft.steps.find(step => step.component === component
          && step.capability === capability) ?? { component, capability })
      : draft.steps.filter(step => step.capability === task));
    setDraft({ ...draft, steps });
  }

  async function saveProfile(event: React.FormEvent) {
    event.preventDefault();
    if (!draft) return;
    const { id, ...profile } = draft;
    delete profile.recipe;
    await perform(async () => {
      await config("profile_save", id, profile);
      setDraft(null);
      setMessage("Profile saved.");
    }, !!id && id === active?.id);
  }

  const availableModels = (status?.catalog ?? []).filter(model => !model.installed_id);
  const statusNotice = phase !== "ready" && <div role="status">
    <p>{statusRead.error || engineStatusText[phase]}</p>
    {(phase === "error" || phase === "stale") && <button className="secondary-button"
      onClick={() => void engineStatus.refresh()}>Retry engine status</button>}
  </div>;

  const received = download?.progress?.received ?? 0;
  const total = download?.progress?.total ?? 0;
  const percentage = total > 0 ? Math.floor(Math.max(0, Math.min(100, 100 * received / total))) : undefined;
  const downloadNotice = download && (downloading || resumable ? <div className="engine-download-status">
    <div className="engine-download-heading">
      <strong role="status">{download.status === "cancelling" ? "Cancelling download…"
        : download.status === "pausing" ? "Pausing download…"
        : download.status === "paused" ? "Download paused"
        : download.status === "interrupted" ? "Download interrupted"
        : percentage === 100 ? "Finishing installation…"
          : download.progress?.file || "Preparing download…"}</strong>
      {percentage !== undefined && <span className="engine-download-percent" aria-hidden="true">{percentage}%</span>}
    </div>
    <progress aria-label="Model download progress" max={100} value={percentage} />
    <div className="engine-download-controls">
      <span>{percentage !== undefined ? `${readableSize(received)} of ${readableSize(total)}`
        : received > 0 ? `${readableSize(received)} downloaded` : "Waiting for download size"}</span>
      <div className="engine-download-actions">
        {resumable ? <button type="button" className="primary" disabled={changingDownload}
          onClick={() => void changeDownload("resume")}>Resume download</button>
          : <button type="button" className="secondary-button" disabled={changingDownload || download.status !== "running" || percentage === 100}
            onClick={() => void changeDownload("pause")}>Pause</button>}
        <button type="button" className="secondary-button" disabled={changingDownload || download.status === "pausing" || download.status === "cancelling"}
          onClick={() => void changeDownload("cancel")}>Cancel download</button>
      </div>
    </div>
    {resumable && (download.error ? <p role="alert">{download.error}</p>
      : <p className="helper-note">Veil saved the download. Resume when you’re ready.</p>)}
  </div> : <p className={download.status === "failed" ? "error" : undefined} role={download.status === "failed" ? "alert" : "status"}>
    {download.status === "finished" ? "Model download complete." : download.status === "cancelled"
      ? "Model download cancelled." : download.error || "Model download failed."}
  </p>);

  return <>
    <section className="inference-panel engine-panel" role="tabpanel" id="inference-panel-models"
        aria-labelledby="inference-tab-models" hidden={view !== "Model Library"} tabIndex={0}>
      {error && <div className="error" role="alert">{error}</div>}
      {pollError && <div className="error" role="alert">{pollError}</div>}
      {statusNotice}
      {message && <p role="status">{message}</p>}
      {downloadNotice}
      <h2>Installed models</h2>
      <p className="helper-note">Installing adds model files to this device. Select the model in an inference profile and activate that profile to use it for detection.</p>
      {status && !status.models.length && <p>No models installed.</p>}
      {status?.models.map(model => {
        const supported = model.adapters.some(adapter => adapter.capability);
        const required = active?.steps.some(step => step.component === `model:${model.id}`);
        const name = displayModelName(model.name);
        const availability = model.loaded && model.execution_status === "compatible" ? "Loaded and validated" :
          modelStatus[model.execution_status ?? ""] ?? (supported ? "Installed" : "Needs configuration");
        const categories = [...new Set(model.adapters.flatMap(adapter => adapter.labels ?? [])
          .filter(label => label !== "O").map(label => label.replace(/^[BILU]-/, "")))].sort();
        return <details key={model.id} className={`engine-item${required ? " model-in-use" : ""}`}>
          {modelSummary(name, model.size, required ? `Active profile · ${availability}` : availability)}
          <dl className="model-metadata">
            <dt>Library ID</dt><dd><code>{model.id}</code></dd>
            <dt>Version</dt><dd>{model.version}</dd>
            <dt>License</dt><dd>{model.license}</dd>
            {model.runtime && <><dt>Runtime</dt><dd>{model.runtime}</dd></>}
            {model.source && <><dt>Source</dt><dd>{model.source.repository} · <code>{model.source.revision}</code></dd></>}
            <dt>Capabilities</dt><dd>{model.adapters.map(adapter => adapter.capability
              ? `${capabilities[adapter.capability]} (${adapter.languages?.map(lang => languages[lang]).join(", ")})`
              : `${adapter.adapter} (unsupported)`).join(" · ") || "No compatible adapter"}</dd>
          </dl>
          {model.compatibility_note && <p>{model.compatibility_note}</p>}
          {name === glinerName && <p className="helper-note">{glinerNote}</p>}
          {!!categories.length && <details className="engine-file-list">
            <summary>Mapped categories ({categories.length})</summary>
            <ul>{categories.map(code => <li key={code}>{categoryLabels.get(code) ?? code}</li>)}</ul>
          </details>}
          {required && <p>Switch profiles to change this model's files or mappings.</p>}
          <details className="engine-file-list"><summary>Files and SHA-256 hashes</summary>
            <ul>{Object.entries(model.files).map(([name, file]) => <li key={name}><strong>{name}</strong> · {readableSize(file.size)}<code>{file.sha256}</code></li>)}</ul>
          </details>
          {modelEditor?.id === model.id && <ModelLabelEditor key={model.id}
            configuration={modelEditor.configuration} busy={busy || !!required}
            resetPreview={modelEditor.resetPreview}
            onPreviewReset={() => void perform(async () => {
              const resetPreview = await config<LabelResetPreview>("model_label_reset_preview", model.id);
              setModelEditor({ ...modelEditor, resetPreview });
            })}
            onCancelReset={() => setModelEditor({ ...modelEditor, resetPreview: undefined })}
            onConfirmReset={resetToken => void perform(async () => {
              await invoke("engine_configuration", { action: "model_label_reset", id: model.id, resetToken });
              setModelEditor(null);
              setMessage("Recommended mappings saved.");
            })}
            onClose={() => setModelEditor(null)}
            onSave={mappings => void perform(async () => {
              await invoke("engine_configuration", { action: "model_configure", id: model.id, mappings });
              setModelEditor(null);
              setMessage("Label mapping saved.");
            })} />}
          <div className="engine-actions">
            {model.source && <button className="secondary-button" disabled={busy || required || downloading || resumable}
              onClick={() => void repairModel(model)}>Repair from Hugging Face</button>}
            {model.configurable && <button className="secondary-button" disabled={busy || required || downloading}
              onClick={() => void perform(async () => {
                const configuration = await config<ModelConfiguration>("model_configuration", model.id);
                setModelEditor({ id: model.id, configuration });
              })}>Configure labels</button>}
            <button className="secondary-button" disabled={busy || !supported}
              onClick={() => void perform(() => config(model.loaded ? "model_unload" : "model_load", model.id))}>
              {model.loaded ? "Unload" : "Load and validate"}
            </button>
            <button className="secondary-button" disabled={busy || required}
              onClick={() => { if (window.confirm(`Remove ${name} from this device?`)) void perform(() => config("model_remove", model.id)); }}>Remove</button>
            {required && <span>Required by the active profile. Detection reloads it if unloaded.</span>}
          </div>
        </details>;
      })}
      {availableModels.length > 0 && <details className="engine-disclosure">
        <summary>Available models · {availableModels.length}</summary>
        {availableModels.map(model => <details className="engine-item" key={model.id}>
          {modelSummary(displayModelName(model.name), model.size, "Available")}
          <dl className="model-metadata">
            <dt>Revision</dt><dd><code>{model.revision}</code></dd>
            <dt>License</dt><dd>{model.license || "Unknown"}</dd>
            <dt>Document languages</dt><dd>{(model.languages ?? []).map(lang => languages[lang]).join(", ")}</dd>
            {model.runtime && <><dt>Runtime</dt><dd>{model.runtime}</dd></>}
            {model.capability && <><dt>Role</dt><dd>{capabilities[model.capability]}</dd></>}
          </dl>
          {displayModelName(model.name) === glinerName ? <p className="helper-note">{glinerNote}</p>
            : model.experimental && <p className="helper-note">Optional runtime. Review suggestions before applying replacements.</p>}
          {!model.installed_id && <button className="secondary-button" disabled={busy || downloading || resumable}
            onClick={() => void downloadModel(model.source)}>Download and install {readableSize(model.size)}</button>}
        </details>)}
      </details>}
      <details className="engine-disclosure">
        <summary>Add a model</summary>
      <div className="engine-actions">
        <button className="secondary-button" disabled={busy} onClick={() => void localImport("model_file")}>Import model file or package</button>
        <button className="secondary-button" disabled={busy} onClick={() => void localImport("model_directory")}>Import model folder</button>
      </div>
      <form className="identity-form engine-download" onSubmit={event => {
        event.preventDefault();
        void downloadModel(source.trim());
      }}>
        <label>Hugging Face URL or repository ID
          <input value={source} onChange={event => setSource(event.target.value)} placeholder="owner/repository" maxLength={640} disabled={busy || downloading || resumable} />
        </label>
        <button className="primary" type="submit" disabled={busy || downloading || resumable || !source.trim()}>Download and install</button>
      </form>
      </details>
    </section>
    <section className="inference-panel engine-panel" role="tabpanel" id="inference-panel-profiles"
      aria-labelledby="inference-tab-profiles" hidden={view !== "Profiles"} tabIndex={0}>
    {error && <div className="error" role="alert">{error}</div>}
    {statusNotice}
    {message && <p role="status">{message}</p>}
    {downloadNotice}
    {status && <p className="active-engine-profile"><strong>Active profile</strong> {active?.name || "None selected"}</p>}
    {status?.tracer_pack && status.profile_template ? <>
      <h2>Language profiles</h2>
      <p className="helper-note">Choose a profile to see its downloads. Shared models install once. Activation is separate.</p>
      <div className="engine-actions">
        {packs.map(pack => <button type="button" className="secondary-button" key={pack.name}
          aria-pressed={choice === pack.name} disabled={busy || downloading}
          onClick={() => { setChoice(pack.name); setMessage(""); setError(""); }}>{pack.name}</button>)}
      </div>
      {packs.filter(pack => pack.name === choice).map(pack => {
        const list = pack.ids.map(id => status.catalog?.find(m => m.id === id));
        if (list.some(m => !m)) return <p key={pack.name}>Model catalog unavailable.</p>;
        const models = list.filter((m): m is CatalogModel => !!m);
        const missing = models.filter(m => !m.installed_id);
        const sources = missing.map(m => m.source);
        const tracer = status.tracer_pack;
        if (pack.shared && tracer && !tracer.ready) sources.push(tracer.source);
        const steps: Step[] = [
          ...(pack.shared ? ["veil-tracer-79"] : models.map(m => "model:" + m.installed_id))
            .map(component => ({component, capability: "span_detection"})),
          {component: "contextual-regions", capability: "candidate_generation"},
          {component: "contextual-linear", capability: "contextual_classification"},
          {component: "taxonomy-aware", capability: "detection_fusion"},
          {component: "veil-ranking", capability: "entity_ranking"},
        ];
        const name = "Veil " + pack.name;
        const existing = status.profiles.find(p => p.name === name && !p.legacy_nlp &&
          p.languages.join() === pack.langs.join() && p.steps.length === steps.length &&
          p.steps.every((s,i) => s.component === steps[i].component && s.capability === steps[i].capability &&
            !s.decoder && !s.max_candidates) && p.budget.max_invocations === status.profile_template?.budget.max_invocations &&
          p.budget.max_memory_mb === status.profile_template?.budget.max_memory_mb &&
          p.budget.max_latency_ms === status.profile_template?.budget.max_latency_ms);
        const current = !!existing && existing.id === active?.id;
        return <div className="recommended-profile" key={pack.name}>
          <h2>{name} <span>Preview</span></h2>
          <p>{pack.langs.map(l => languages[l]).join(" · ")}</p>
          {pack.shared && <p>PII-Tracer · 1.12 GiB shared by English, French and Spanish · {tracer?.ready ? "Installed" : "Required"}. Long scans can take several minutes. You can cancel while detection is running. Uses verified publisher code and the local research runtime. Resuming this preview restarts the Tracer transfer.</p>}
          {models.map(m => <p key={m.id}>{displayModelName(m.name)} · {readableSize(m.size)} · {m.installed_id ? "Installed" : "Required"}</p>)}
          {sources.length ? <button className="primary" disabled={busy || downloading || resumable}
            onClick={() => void perform(async () => {
              for (const source of sources) {
                let job = await invoke<Download>("start_model_download", {source, authorized:true});
                const id = job.id;
                setDownload(job);
                while (job.status === "running" || job.status === "pausing" || job.status === "cancelling") {
                  await new Promise(resolve => window.setTimeout(resolve, 450));
                  job = await invoke<Download>("model_download_status");
                  if (!job || job.id !== id) throw new Error("Download changed. Check Model Library.");
                  setDownload(job);
                }
                if (job.status === "paused" || job.status === "interrupted") return;
                if (job.status !== "finished") throw new Error(job.error || "Download cancelled.");
              }
              setMessage("Models installed. Choose Activate when ready.");
            })}>Download {pack.shared ? "1.12 GiB" : readableSize(missing.reduce((a,m) => a+m.size,0))}</button>
          : <button className="primary" disabled={current || busy || downloading}
              onClick={() => void perform(async () => {
                if (!status.profile_template) throw new Error("Refresh profiles.");
                const saved = existing ?? await config<Profile>("profile_save", undefined,
                  {...status.profile_template, name, languages:pack.langs, steps});
                if (!saved.id) throw new Error("Unable to save profile.");
                await config("profile_activate", saved.id);
                setMessage(name + " activated.");
              }, true)}>{current ? "Active" : "Activate"}</button>}
        </div>;
      })}
    </> : recommended && <div className="recommended-profile">
      <h2>{recommended.name} v{recommended.version} <span>Recommended</span></h2>
      <p className="helper-note">Supports English, French, Spanish, and Arabic.</p>
      <ul>
        {recommended.models.map(model => {
          const installed = status?.models.find(item => item.id === model.installed_id);
          return <li key={model.id}>
            {displayModelName(model.name)} · {readableSize(model.size)} · {installed ? modelStatus[installed.execution_status ?? ""] ?? "Installed" : "Missing"}
            {!model.installed_id && <> <button type="button" className="secondary-button" disabled={busy || downloading || resumable}
              onClick={() => void downloadModel(model.source)}>Download</button></>}
          </li>;
        })}
      </ul>
      {recommendedMissing && <p>Download the listed models, then activate the profile. Model downloads need internet access.</p>}
      {recommendedNeedsRepair && <button type="button" className="secondary-button" onClick={onShowModels}>Check installed models</button>}
      {!recommendedMissing && !recommendedNeedsRepair && (recommended.saved_id && active?.id === recommended.saved_id
        ? <p>Veil Default is active.</p>
        : <div className="engine-actions">
          <button className="primary" disabled={busy || downloading} onClick={() => void perform(async () => {
            const saved = await config<Profile>("profile_save_recommended");
            await config("profile_activate", saved.id);
            setMessage("Veil Default activated.");
          }, true)}>Activate {recommended.name}</button>
          {!recommended.saved_id && <button className="secondary-button" disabled={busy || downloading} onClick={() => void perform(async () => {
            await config("profile_save_recommended");
            setMessage("Veil Default saved.");
          })}>Save profile</button>}
        </div>)}
    </div>}
    <div className="engine-actions">
      <button className="primary" disabled={busy || !status?.profile_template}
        onClick={() => setDraft(status?.profile_template ?? null)}>Create profile</button>
      <button className="secondary-button" disabled={busy} onClick={() => void localImport("profile")}>Import profile</button>
      <button className="secondary-button" disabled={busy || !active}
        onClick={() => void perform(() => config("profile_activate"), true)}>Use existing detection</button>
    </div>
    {draft && <form className="settings-form profile-form" onSubmit={saveProfile} onInvalidCapture={event => {
      let section = (event.target as HTMLElement).closest("details");
      while (section) { section.open = true; section = section.parentElement?.closest("details") ?? null; }
    }}>
      <h2>{draft.id ? "Edit profile" : "New profile"}</h2>
      <fieldset disabled={busy}>
        <label>Profile name<input required maxLength={80} value={draft.name}
          onChange={event => setDraft({ ...draft, name: event.target.value })} /></label>
        <details className="engine-disclosure"><summary>Document languages · {draft.languages.length} selected</summary>
          {Object.entries(languages).map(([value, name]) => <label key={value} className="engine-option">
            <input type="checkbox" checked={draft.languages.includes(value)} onChange={event => setDraft({ ...draft,
              languages: event.target.checked ? [...draft.languages, value] : draft.languages.filter(lang => lang !== value),
            })} />{name}</label>)}
        </details>
        <label className="engine-option"><input type="checkbox" checked={draft.legacy_nlp}
          onChange={event => setDraft({ ...draft, legacy_nlp: event.target.checked })} />Include Veil’s legacy language models</label>
        <p className="helper-note">Shared rules and offset checks always run. Legacy NLP adds local spaCy or Stanza models.</p>
        {series.map((capability, index) => {
          const options = optionsFor(capability);
          const selected = draft.steps.filter(step => step.capability === capability).map(step => step.component);
          const chosen = options.find(option => option.id === selected[0]);
          if (index >= 4) return <details className="engine-disclosure" key={capability}>
            <summary>{capabilities[capability]} · {selected.length} selected</summary>
            <label>{capabilities[capability]}
            <select value={selected[0]} onChange={event => changeSteps(capability, [event.target.value])}>
              {options.map(option => <option key={option.id} value={option.id}>
                {option.name}
              </option>)}
            </select>
            {chosen?.description && <small>{chosen.description}</small>}
          </label></details>;
          const missing: ProfileOption[] = selected.filter(component => !options.some(option => option.id === component))
            .map(id => ({ id, name: `Missing component ${id.slice(0, 18)}…` }));
          const generator = draft.steps.find(step => step.component === "contextual-regions");
          return <details className="engine-disclosure" key={capability}>
            <summary>{capabilities[capability]} · {selected.length} selected</summary>
            {!options.length && !missing.length && <span>No compatible components installed.</span>}
            {[...options, ...missing].map(option =>
              <label className="engine-option" key={option.id}><input type="checkbox" checked={selected.includes(option.id)}
                onChange={event => changeSteps(capability, event.target.checked ? [...selected, option.id] : selected.filter(id => id !== option.id))} />
                <span>{option.name}
                  {(option.description || option.languages || option.id === "affiliated-roles-v1") && <small className="helper-note">
                    {option.id === "affiliated-roles-v1" ? "Finds explicitly unique specialist roles. Confirm each suggestion." : option.description}{option.languages
                      ? ` Runs for ${option.languages.map(lang => languages[lang]).join(", ")}.` : ""}
                  </small>}
                </span>
              </label>)}
            {capability === "candidate_generation" && generator && <label>Maximum context candidates
              <input type="number" required min={16} max={4096} value={generator.max_candidates ?? 1024}
                onChange={event => setDraft({ ...draft, steps: draft.steps.map(step =>
                  step === generator ? { ...step, max_candidates: event.target.valueAsNumber } : step) })} />
            </label>}
          </details>;
        })}
        {!!sharedLanguages(draft).length && <p className="helper-note">
          {sharedLanguages(draft).map(language => languages[language]).join(", ")}: add a detector for broader coverage.
        </p>}
        <details className="engine-disclosure"><summary>Advanced limits</summary>
          <div className="engine-budget">
            {([
              ["max_latency_ms", "Latency (ms)", 1, 170000],
              ["max_memory_mb", "Process memory (MiB, 0 for no limit)", 0, 65536],
              ["max_invocations", "Component and model calls", 1, 50000],
            ] as const).map(([key, label, min, max]) => <label key={key}>{label}
              <input type="number" required min={min} max={max} value={draft.budget[key]}
                onChange={event => setDraft({ ...draft, budget: { ...draft.budget, [key]: event.target.valueAsNumber } })} />
            </label>)}
          </div>
        </details>
        <div className="engine-actions">
          <button className="primary" type="submit">Save profile</button>
          <button className="secondary-button" type="button" onClick={() => setDraft(null)}>Cancel</button>
        </div>
      </fieldset>
    </form>}
    <h2>Saved profiles</h2>
    {status && !status.profiles.length && <p>No custom profiles saved.</p>}
    {status?.profiles.map(profile => <article className="engine-item profile-item" key={profile.id}>
      <div><strong>{profile.name}</strong><span>{profile.languages.map(lang => languages[lang]).join(", ")}{profile.id === active?.id ? " · Active" : ""}</span>
        {sharedLanguages(profile).map(language => <small key={language}>{languages[language]} uses shared rules and applicable context steps.</small>)}</div>
      <div className="engine-actions">
        <button className="secondary-button" disabled={busy || profile.id === active?.id}
          onClick={() => void perform(() => config("profile_activate", profile.id), true)}>Activate</button>
        <button className="secondary-button" disabled={busy} onClick={() => setDraft(profile)}>Edit</button>
        <button className="secondary-button" disabled={busy} onClick={() => setDraft({ ...profile, id: undefined, name: `${profile.name.slice(0, 75)} copy` })}>Duplicate</button>
        <button className="secondary-button" disabled={busy}
          onClick={() => void perform(async () => { if (await invoke("export_engine_profile", { id: profile.id })) setMessage("Profile exported."); })}>Export</button>
        <button className="secondary-button" disabled={busy || profile.id === active?.id}
          onClick={() => {
            if (window.confirm(`Delete the profile ${profile.name}?`)) void perform(async () => {
              await config("profile_delete", profile.id);
              if (draft?.id === profile.id) setDraft(null);
            });
          }}>Delete</button>
      </div>
    </article>)}
    {status?.last_run && <details className="engine-item run-metrics">
      <summary>Last detection {status.last_run.language ? `· ${languages[status.last_run.language]} ` : ""}· {outcomes[status.last_run.status ?? ""] ?? (status.last_run.complete ? "completed" : "incomplete")}</summary>
      {status.last_run.metrics.length ? <table>
        <thead><tr><th>Component</th><th>Task</th><th>Component calls</th><th>Model calls</th><th>Failures</th><th>Latency</th><th>Memory</th><th>Decision</th></tr></thead>
        <tbody>{status.last_run.metrics.map(item => <tr key={`${item.component}:${item.capability}`}>
          <th scope="row">{status.algorithms.find(algorithm => algorithm.id === item.component)?.name
              || displayModelName(status.models.find(model => `model:${model.id}` === item.component)?.name ?? item.component)}</th>
          <td>{capabilities[item.capability] ?? item.capability}</td><td>{item.invocations}</td><td>{item.model_calls}</td><td>{item.failures}</td><td>{item.latency_ms.toFixed(1)} ms</td>
          <td>{item.memory_bytes === null ? "Unavailable" : readableSize(item.memory_bytes)}</td>
          <td>{{ skipped_language: "Skipped for language", skipped_categories: "Skipped for selected categories" }[item.decision] ?? item.decision}</td>
        </tr>)}</tbody>
      </table> : <p>Detection stopped before the first component ran.</p>}
    </details>}
    </section>
  </>;
}
