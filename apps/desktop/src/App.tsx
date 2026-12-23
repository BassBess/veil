import { exportOutcomes, type SaveOutcome } from "./saveOutcome";
import { changeLanguage, language, t } from "./i18n";
import { PdfResultPreview } from "./PdfResultPreview";
import { EverydayDetectionContext, initialDeveloperMode, saveDeveloperMode, useEverydayDetection } from "./useEverydayDetection";
import { EverydayDetectionSetup } from "./EverydayDetection";
import { RuntimeDiagnostics } from "./RuntimeDiagnostics";
import { DetectionStatus } from "./DetectionStatus";
import { useMemo, useCallback, useEffect, useEffectEvent, useLayoutEffect, useRef, useState, type MouseEvent } from "react";
import { invoke } from "@tauri-apps/api/core";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { getCurrentWindow } from "@tauri-apps/api/window";
import "./App.css";
import { categoryGroups, categoryStorage, enabledCategories, previousCategoryStorage,
  privacyCategories as PRIVACY_CATEGORIES, restoreCategoryPreferences, setAllCategories,
  toggleCategorySelection } from "./taxonomy.ts";
import { EnginePanel } from "./EnginePanel";
import { HistoryRestoration } from "./HistoryRestoration";
import OfficePanel from "./OfficePanel";
import { inferenceReadiness } from "./inferenceReadiness";
import { DeveloperHelp, HelpPanel } from "./HelpPanel";
import { Icon } from "./Icon";
import { engineStatus, engineStatusText, useEngineStatus } from "./useEngineStatus";
import { SettingsPanel, SettingsTabs } from "./SettingsTabs";
import { captureSourceEdit, rebaseDetections, rebaseExclusions, type SourceEdit } from "./rebaseDetections";
import { applyReviewDecision, groupDetections, manualScalarSelection, matchKey, prepareProcessing } from "./reviewActions";
import { completionSoundEnabled, prepareCompletionClick, setCompletionSoundEnabled } from "./completionSound";
import { DocumentWorkspace, type DocumentWorkspaceHandle } from "./DocumentWorkspace";
import type { Replacement } from "./documentProjection";

const settingsTabs = [
  { id: "language", label: "Language" },
  { id: "documents", label: "Documents" },
  { id: "detection", label: "Detection Categories" },
  { id: "phrases", label: "Saved phrases" },
  { id: "security", label: "Vault & Security" },
  { id: "data", label: "Data Management" },
  { id: "developer", label: "Developer mode" },
] as const;

const inferenceTabs = [
  { id: "profiles", label: "Profiles" },
  { id: "models", label: "Model Library" },
] as const;

type VaultStatus = { exists: boolean; unlocked: boolean; account_supported: boolean; authentication_required: boolean; code_required: boolean; needs_migration: boolean };
type Project = { id: string; name: string; documents: number; identities: number };
type DetectionRule = { phrase: string; entity_type: string };
type SavedIdentity = { id: string; entity_type: string; original: string; pseudonym: string };
type Verification = { exact: number; ambiguous_numeric?: number; token_matches: number; variant_advisory: boolean; limited: boolean; offsets_utf8: number[] };
type ProcessedRecord = { id: string; mode: string; text: string; count: number; verification?: Verification };
type HistoryEntry = Pick<ProcessedRecord, "id" | "mode" | "count"> & { position: number };
function historyLabel(entry: HistoryEntry) {
  return t("Document {0} · {1}", entry.position + 1, entry.id.slice(0, 8));
}

type ProcessedPreview = ProcessedRecord & { replacements: Replacement[]; bracketed_pseudonyms?: boolean };
type Detection = {
  entity_type: string;
  text: string;
  start: number;
  end: number;
  confidence: number | null;
  provenance?: string[];
  requires_review?: boolean;
  suggested_entity_type?: string;
};

type ReviewStatus = "pending" | "accepted" | "rejected";

type ReviewedDetection = Omit<Detection, "confidence"> & {
  id: string;
  status: ReviewStatus;
  confidence: number | null;
  needsCorrection?: boolean;
  pseudonym?: string;
};

type DetectionResponse = {
  detections: Detection[];
  suppressed?: (Detection & { reason: string })[];
};

type ValidatedDetection = Pick<
  ReviewedDetection,
  "id" | "entity_type" | "text" | "start" | "end"
>;
type IdentityProposal = {
  id: string; representative: string; members: string[]; category: string; reasons: string[]; separate: boolean;
};
const linkReasons: Record<string, string> = {
  unique_surname: "One matching surname among reviewed people",
  nearby_unique_given_name: "One nearby matching given name among reviewed people",
  title_and_surname: "Title and one matching surname",
  initial_and_surname: "Matching initial and surname",
  declared_acronym: "Acronym declared beside the full organization name",
  unique_organization_short_name: "One organization begins with this short name",
  same_spelling: "Identical spelling at different source positions",
};

type ParsedDocument = {
  text: string;
  file_name: string;
  file_type: string;
  pages: number | null;
  warnings: string[];
  source_id?: string | null;
  pdf_layout_export?: boolean;
  pdf_layout_reason?: string;
  pdf_layout_limits?: { replacements: number; max_code_point: number };
};

function localizedImportError(message: string) {
  const width = /^CSV record (\d+) has (\d+) fields; expected (\d+)\.$/.exec(message);
  return width ? t("CSV record {0} has {1} fields; expected {2}.", width[1], width[2], width[3]) : t(message);
}

function importErrorMessage(error: unknown): string {
  if (typeof error === "object" && error !== null && "message" in error && typeof error.message === "string") return error.message;
  if (typeof error === "string") return error;
  return "The document could not be imported. Please try another file.";
}

type ManualSelection = {
  start: number;
  end: number;
  text: string;
};

function CategoryPicker({ selected, custom, toggle, toggleGroup, setAll, disabled }: {
  selected: string[];
  custom?: { value: string; label: string }[];
  toggle: (value: string) => void;
  toggleGroup: (values: string[]) => void;
  setAll: (enabled: boolean) => void;
  disabled: boolean;
}) {
  const [activeCategoryGroup, setActiveCategoryGroup] = useState<string>(categoryGroups[0]);
  const sections = categoryGroups.map(label => ({
    label, entries: PRIVACY_CATEGORIES.filter(category => category.group === label),
  }));
  const groups = custom?.length ? [...sections, { label: "Custom categories", entries: custom }] : sections;
  const activeGroup = groups.find(group => group.label === activeCategoryGroup) ?? groups[0];
  const total = PRIVACY_CATEGORIES.length + (custom?.length ?? 0);
  function checkbox(category: { value: string; label: string }) {
    return <label key={category.value} className="privacy-category">
      <input type="checkbox" disabled={disabled} checked={selected.includes(category.value)}
        onChange={() => toggle(category.value)} />
      <span>{t(category.label)}</span>
    </label>;
  }

  function count(codes: string[]) {
    return t("{0} of {1} selected", codes.filter(code => selected.includes(code)).length, codes.length);
  }

  function controls(label: string, codes: string[]) {
    const all = codes.every(code => selected.includes(code));
    return <button type="button" className="secondary-button category-group-toggle" disabled={disabled}
      onClick={() => toggleGroup(codes)} aria-label={t("{0} all {1}", t(all ? "Clear" : "Select"), t(label))}>
      {all ? t("Clear group") : t("Select group")}
    </button>;
  }

  return <div className="taxonomy-groups">
    <div className="category-actions">
      <span role="status">{selected.length} {t("of")} {total} {t("enabled")}</span>
      <button type="button" className="secondary-button" disabled={disabled || selected.length === total}
        onClick={() => setAll(true)}>{t("Select all")}</button>
      <button type="button" className="secondary-button" disabled={disabled || selected.length === 0}
        onClick={() => setAll(false)}>{t("Clear all")}</button>
    </div>
      <div className="settings-category-groups" role="group" aria-label={t("Category group")}>
        {groups.map(({ label }) => <button type="button" className="secondary-button" key={label}
          aria-pressed={activeGroup.label === label} onClick={() => setActiveCategoryGroup(label)}>{t(label)}</button>)}
      </div>
      <section className="settings-category-content" aria-label={t(activeGroup.label)}>
        <header><span>{count(activeGroup.entries.map(item => item.value))}</span>
          {activeGroup.entries.length > 1 && controls(activeGroup.label, activeGroup.entries.map(item => item.value))}
        </header>
        {activeGroup.label === "Indirect identifiers" && <p className="helper-note">{t("Distinctive details such as a rare job title.")}</p>}
        <div className="taxonomy-choices">{activeGroup.entries.map(checkbox)}</div>
      </section>
  </div>;
}

function invalidCustomPseudonym(value: string) {
  return Array.from(value).length > 64 || /[\u005b\u005d\p{Cc}\u2028\u2029]/u.test(value) || value.startsWith("ANON: ");
}

function rangesOverlap(
  first: { start: number; end: number },
  second: { start: number; end: number }
) {
  return first.start < second.end && first.end > second.start;
}

const noConfirmedLinks: string[] = [];

function snapshotFor(context: string, rows: ReviewedDetection[], links: string[]) {
  return JSON.stringify([context, rows, links]);
}

function App() {
  const [developerMode, setDeveloperMode] = useState(initialDeveloperMode);
  const [interfaceLanguage, setInterfaceLanguage] = useState(language);
  useLayoutEffect(() => {
    document.documentElement.lang = interfaceLanguage;
  }, [interfaceLanguage]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState("default");
  const [projectQuery, setProjectQuery] = useState("");
  const [vaultTab, setVaultTab] = useState<"identities" | "history" | "phrases" | "restore">("identities");
  const [restoreInput, setRestoreInput] = useState<ParsedDocument | null>(null);
  const [projectName, setProjectName] = useState("");
  const [vaultProtection, setVaultProtection] = useState<"account" | "system" | "passphrase">("system");
  const [documentLanguage, setDocumentLanguage] = useState("en");
  const [suppressed, setSuppressed] = useState<(Detection & { reason: string })[]>([]);
  const [savedRules, setSavedRules] = useState<DetectionRule[]>([]);
  const [rulesDraft, setRulesDraft] = useState<string | null>(null);
  const [settingsMessage, setSettingsMessage] = useState("");
  const [resetError, setResetError] = useState("");
  const importInFlightRef = useRef(false);
  const [dragging, setDragging] = useState(false);
  const exportDialogRef = useRef<HTMLDialogElement>(null);
  const vaultPromptRef = useRef<HTMLDialogElement>(null);
  const vaultUnlockInFlight = useRef(false);
  const projectRenameDialogRef = useRef<HTMLDialogElement>(null);
  const projectRenameNameRef = useRef<HTMLInputElement>(null);
  const projectCreateRef = useRef<HTMLDetailsElement>(null);
  const [projectRenameError, setProjectRenameError] = useState("");
  const projectDeleteDialogRef = useRef<HTMLDialogElement>(null);
  const projectDeleteNameRef = useRef<HTMLInputElement>(null);
  const [projectDeleteError, setProjectDeleteError] = useState("");
  const resetDialogRef = useRef<HTMLDialogElement>(null);
  const resetConfirmationRef = useRef<HTMLInputElement>(null);
  const protectionPasswordRef = useRef<HTMLInputElement>(null);
  const protectionConfirmRef = useRef<HTMLInputElement>(null);
  const dropRegionRef = useRef<HTMLElement>(null);
  const [vaultStatus, setVaultStatus] = useState<VaultStatus>({ exists: false, unlocked: false, account_supported: false, authentication_required: false, code_required: false, needs_migration: false });
  const [vaultRevealing, setVaultRevealing] = useState(false);
  const [vaultContentsLoading, setVaultContentsLoading] = useState(false);
  const showVaultProjects = vaultStatus.unlocked && !vaultRevealing;
  const lockedSafeRef = useRef<HTMLDivElement>(null);
  const unlockedVaultRef = useRef<HTMLDivElement>(null);
  const wasVaultUnlocked = useRef(false);
  const animateVaultLock = useRef(false);
  useLayoutEffect(() => {
    const justUnlocked = showVaultProjects && !wasVaultUnlocked.current;
    wasVaultUnlocked.current = showVaultProjects;
    const layout = unlockedVaultRef.current;
    if (justUnlocked && layout) {
      layout.closest("main")?.scrollTo({ top: 0, behavior: "instant" });
      layout.querySelector<HTMLElement>(".vault-panel-title h2")?.focus({ preventScroll: true });
      return;
    }
    if (showVaultProjects || !animateVaultLock.current) return;
    animateVaultLock.current = false;
    const safe = lockedSafeRef.current;
    if (!safe || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const easing = "cubic-bezier(.2,.7,.2,1)";
    safe.querySelector(".vault-door")?.animate(
      [{ transform: "rotateY(-55deg)" }, { transform: "rotateY(0)" }],
      { duration: 650, easing },
    );
    safe.querySelector(".vault-wheel")?.animate(
      [{ transform: "rotate(180deg)" }, { transform: "rotate(0)" }],
      { duration: 350, delay: 250, fill: "backwards", easing },
    );
  }, [showVaultProjects]);
  const vaultLoadRef = useRef(0);
  const vaultActionEpoch = useRef(0);
  const processingInFlight = useRef(false);
  const outputEpoch = useRef(0);
  const [vaultBusy, setVaultBusy] = useState(false);
  const [savedIdentities, setSavedIdentities] = useState<SavedIdentity[]>([]);
  const [identityQuery, setIdentityQuery] = useState("");
  const [identityCategory, setIdentityCategory] = useState("PERSON");
  const identityNameRef = useRef<HTMLInputElement>(null);
  const [processed, setProcessed] = useState<{
    record: ProcessedPreview; snapshot: string; mode: string; revision: number;
  } | null>(null);
  const [vaultRecords, setVaultRecords] = useState<HistoryEntry[]>([]);
  const [latestProcessedId, setLatestProcessedId] = useState("");
  const [vaultError, setVaultError] = useState("");
  const [historyRestoration, setHistoryRestoration] = useState<{ id: string; mode: "occurrences" | "original" } | null>(null);
  const [expandedHistoryId, setExpandedHistoryId] = useState<string | null>(null);
  const [historyQuery, setHistoryQuery] = useState("");
  const [historyLimit, setHistoryLimit] = useState(20);
  const [historyBody, setHistoryBody] = useState<{ id: string; project: string; text?: string; error?: string }>();
  const visibleHistory = vaultRecords.filter(entry => historyLabel(entry).toLocaleLowerCase().includes(historyQuery.trim().toLocaleLowerCase()));

  const [exportMessage, setExportMessage] = useState("");


  const [workspaceView, updateWorkspaceView] = useState("Anonymize");
  const [helpOpen, setHelpOpen] = useState(false);
  const [officeInferenceOpen, setOfficeInferenceOpen] = useState(false);
  const personalView = useRef("Anonymize");
  const [officeReturnHost, setOfficeReturnHost] = useState<HTMLSpanElement | null>(null);
  const [officeOpened, setOfficeOpened] = useState(false);
  const [officeActivity, setOfficeActivity] = useState<"hosting" | "connected" | null>(null);
  useEffect(() => {
    // A WebView reload can happen while the native Office session is still active.
    let current = true;
    void invoke<{ mode: string }>("office_action", { action: { action: "status" } }).then(
      ({ mode }) => { if (current && mode !== "personal") updateWorkspaceView("Office"); },
      () => { /* Personal mode works independently of Office storage. */ },
    );
    return () => { current = false; };
  }, []);
  useEffect(() => {
    if (!expandedHistoryId || !vaultStatus.unlocked || workspaceView !== "Vault" || vaultTab !== "history") return;
    let active = true;
    void invoke<ProcessedRecord>("read_vault_record", { id: expandedHistoryId, projectId }).then(
      record => { if (active) setHistoryBody({ id: expandedHistoryId, project: projectId, text: record.text }); },
      error => { if (active) setHistoryBody({ id: expandedHistoryId, project: projectId, error: String(error) }); },
    );
    return () => { active = false; };
  }, [expandedHistoryId, projectId, vaultStatus.unlocked, vaultTab, workspaceView]);
  function setWorkspaceView(view: string) {
    if (view !== workspaceView) {
      setHistoryRestoration(null); setRestorationPlan(null); setInspectOccurrence(false);
      setExpandedHistoryId(null); setHistoryBody(undefined);
    }
    setHelpOpen(false);
    updateWorkspaceView(view);
  }
  const [soundEnabled, setSoundEnabled] = useState(completionSoundEnabled);
  const [settingsTab, setSettingsTab] = useState<(typeof settingsTabs)[number]["id"]>(settingsTabs[0].id);
  const [inferenceTab, setInferenceTab] = useState<(typeof inferenceTabs)[number]["id"]>("profiles");
  const [engineBusy, setEngineBusy] = useState(false);
  const [detecting, setDetecting] = useState(false);
  const [cancellingDetection, setCancellingDetection] = useState(false);
  const statusRead = useEngineStatus();
  const detection = useEverydayDetection(statusRead, developerMode);
  const engineSnapshot = statusRead.snapshot;
  const activeProfile = engineSnapshot?.profiles.find(profile => profile.id === engineSnapshot.active_profile)?.name ?? "";
  const engineReady = statusRead.phase === "ready";
  const readiness = inferenceReadiness(engineSnapshot, documentLanguage);
  const detectionReady = developerMode ? readiness.available : detection.ready;
  const [customManualCategory, setCustomManualCategory] = useState("");
  const activeCustomCategories = engineSnapshot?.custom_categories ?? [];
  const customCategories = activeCustomCategories.map(value => ({
    value, label: value.slice(7).split("_").map(word => word[0] + word.slice(1).toLowerCase()).join(" "),
  }));
  const documentCategories = [...PRIVACY_CATEGORIES, ...customCategories];
  const pseudonymizing = workspaceView === "Pseudonymize";
  const documentView = workspaceView === "Anonymize" || pseudonymizing;
  const [reviewQuery, setReviewQuery] = useState("");
  const [reviewFilter, setReviewFilter] = useState("all");
  const [reviewCategory, setReviewCategory] = useState("all");
  const [reviewNotice, setReviewNotice] = useState<string | {
    status: ReviewStatus; changed: number; added: number; skipped: number; truncated: boolean;
  }>("");
  const [activeOccurrences, setActiveOccurrences] = useState<Record<string, string>>({});
  const [reviewPage, setReviewPage] = useState(0);
  const [importLimitMb, setImportLimitMb] = useState<number>(() => {
    try { const saved = Number(localStorage.getItem("veil.importLimitMb")); return [20, 50, 100].includes(saved) ? saved : 100; }
    catch { return 100; }
  });
  useEffect(() => {
    try { localStorage.setItem("veil.importLimitMb", String(importLimitMb)); } catch { /* Optional preference. */ }
  }, [importLimitMb]);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const inputEdit = useRef<SourceEdit | undefined>(undefined);
  const bindDocumentInput = useCallback((input: HTMLTextAreaElement | null) => {
    inputRef.current = input;
    if (!input) return;
    function beforeInput(event: InputEvent) {
      if (input) inputEdit.current = captureSourceEdit(input, event);
    }
    input.addEventListener("beforeinput", beforeInput);
    return () => {
      input.removeEventListener("beforeinput", beforeInput);
      inputRef.current = null;
      inputEdit.current = undefined;
    };
  }, []);
  const [inspectOccurrence, setInspectOccurrence] = useState(false);
  const documentWorkspace = useRef<DocumentWorkspaceHandle>(null);
  const [resultNeedsRefresh, setResultNeedsRefresh] = useState(false);
  const [selectionHint, setSelectionHint] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [text, setText] = useState(
    "John Smith lives in New York. Contact him at john.smith@example.com."
  );

  const [detections, setDetections] = useState<ReviewedDetection[]>([]);
  const [identityReview, setIdentityReview] = useState<{
    context: string; rows: ReviewedDetection[]; proposals: IdentityProposal[]; confirmed: string[];
  } | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [analyzed, setAnalyzed] = useState(false);
  const [reviewError, setReviewError] = useState("");
  const [documentEdited, setDocumentEdited] = useState(false);
  const [importedDocument, setImportedDocument] = useState<ParsedDocument | null>(null);
  useEffect(() => {
    const sourceId = importedDocument?.source_id;
    return () => {
      if (sourceId) void invoke("clear_docx_source", { sourceId }).catch(() => undefined);
    };
  }, [importedDocument?.source_id]);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState("");

  const [categoryPreferences, setCategoryPreferences] = useState(() => {
    try {
      return restoreCategoryPreferences(localStorage.getItem(categoryStorage), ...previousCategoryStorage.map(key => localStorage.getItem(key)));
    } catch {
      return restoreCategoryPreferences(null);
    }
  });
  const detectionEntities = enabledCategories(categoryPreferences, activeCustomCategories);

  useEffect(() => {
    try { localStorage.setItem(categoryStorage, JSON.stringify(categoryPreferences)); }
    catch { /* Detection remains available without saved preferences. */ }
  }, [categoryPreferences]);

  const [manualSelection, setManualSelection] =
    useState<ManualSelection | null>(null);
  const [manualCategory, setManualCategory] = useState("PERSON");
  const [manualError, setManualError] = useState("");

  const [validation, setValidation] = useState<{
    snapshot: string;
    success: boolean;
    message: string;
  } | null>(null);

  const activeProjectName = projects.find((project) => project.id === projectId)?.name ?? (projectId === "default" ? "General" : "Loading project…");

  const identityContext = useMemo(
    () => JSON.stringify([text, workspaceView, projectId]),
    [text, workspaceView, projectId],
  );
  const currentIdentityReview = identityReview?.rows === detections
    && identityReview.context === identityContext ? identityReview : null;
  const confirmedIdentityLinks = currentIdentityReview?.confirmed ?? noConfirmedLinks;
  const reviewSnapshot = useMemo(
    () => snapshotFor(identityContext, detections, confirmedIdentityLinks),
    [identityContext, detections, confirmedIdentityLinks],
  );
  const currentPreview = processed?.snapshot === reviewSnapshot && processed.mode === workspaceView ? processed : null;
  const { pending: unresolvedCount, rejected: rejectedCount, accepted: acceptedCount } = useMemo(() => {
    const counts = { pending: 0, rejected: 0, accepted: 0 };
    for (const item of detections) counts[item.status]++;
    return counts;
  }, [detections]);
  useEffect(() => {
    if (processed && reviewSnapshot !== processed.snapshot) {
      void invoke("invalidate_review_export", { recordId: processed.record.id }).catch(() => undefined);
    }
  }, [processed, reviewSnapshot]);

  function invalidateOutput(keepRefreshNotice = false) {
    ++outputEpoch.current;
    if (keepRefreshNotice) {
      if (processed) setResultNeedsRefresh(true);
    } else setResultNeedsRefresh(false);
    setProcessed(null);
    setExportMessage("");
    return invoke<number>("invalidate_review_export").catch(() => undefined);
  }

  function navigatePersonal(event: MouseEvent<HTMLButtonElement>) {
    const view = event.currentTarget.value;
    if (view !== workspaceView) void invalidateOutput();
    setWorkspaceView(view);
  }

  function refreshVault(scopeId = projectId) {
    const request = ++vaultLoadRef.current;
    return invoke<VaultStatus>("vault_status").then(async (status) => {
      if (request !== vaultLoadRef.current) return;
      setVaultContentsLoading(status.unlocked);
      if (status.exists) setVaultProtection(status.code_required ? "passphrase" : status.authentication_required ? "system" : "account");
      else if (!status.account_supported) setVaultProtection("passphrase");
      setVaultStatus(status);
      if (status.unlocked) {
        const [records, identities, rules, projectList] = await Promise.all([
          invoke<HistoryEntry[]>("list_vault_records", { projectId: scopeId }),
          invoke<SavedIdentity[]>("list_saved_identities", { projectId: scopeId }),
          invoke<DetectionRule[]>("list_detection_rules", { projectId: scopeId }),
          invoke<Project[]>("list_projects"),
        ]);
        if (request !== vaultLoadRef.current) return;
        setProjects(projectList);
        setVaultRecords(records);
        setSavedIdentities(identities);
        setSavedRules(rules);
      } else {
        setProjects([]); setSavedRules([]);
        setVaultRecords([]);
        setSavedIdentities([]);
        setHistoryRestoration(null);
      }
    }).catch((error) => {
      if (request === vaultLoadRef.current) setVaultError(String(error));
    }).finally(() => {
      if (request === vaultLoadRef.current) setVaultContentsLoading(false);
    });
  }

  const loadVault = useEffectEvent(() => { void refreshVault(); });
  useEffect(() => {
    loadVault();
  }, [projectId]);
  useEffect(() => {
    if (workspaceView === "Vault" && latestProcessedId) loadVault();
  }, [workspaceView, latestProcessedId]);

  function selectProject(id: string) {
    if (id === projectId) return;
    void invalidateOutput();
    ++vaultLoadRef.current;
    ++vaultActionEpoch.current;
    setProjectId(id);
    setHistoryQuery(""); setHistoryLimit(20);
    setRestorationPlan(null);
    setSavedIdentities([]); setVaultRecords([]); setSavedRules([]); setRulesDraft(null);
    setExpandedHistoryId(null); setHistoryBody(undefined);
    setHistoryRestoration(null); setProcessed(null); setIdentityQuery(""); setSettingsMessage("");
    setDetections([]); setSuppressed([]); setAnalyzed(false);
    setIdentityReview(null);
    setEditingId(null); setManualSelection(null); setReviewError(""); setManualError(""); setReviewNotice("");
    setVaultError(""); setExportMessage(""); setValidation(null);
  }

  async function createProject(event: React.FormEvent) {
    event.preventDefault();
    setVaultBusy(true); setVaultError("");
    try {
      const id = await invoke<string>("create_project", { name: projectName });
      setProjectName("");
      if (projectCreateRef.current) projectCreateRef.current.open = false;
      selectProject(id);
    } catch (error) { setVaultError(String(error)); }
    finally { setVaultBusy(false); }
  }

  function openProjectRename() {
    const project = projects.find((entry) => entry.id === projectId);
    if (!project || !projectRenameNameRef.current) return;
    setProjectRenameError("");
    projectRenameNameRef.current.value = project.name;
    projectRenameDialogRef.current?.showModal();
    projectRenameNameRef.current.select();
  }

  async function renameProject(event: React.FormEvent) {
    event.preventDefault();
    const name = projectRenameNameRef.current?.value ?? "";
    setVaultBusy(true);
    setProjectRenameError("");
    try {
      const saved = await invoke<string>("rename_project", { projectId, name });
      setProjects((current) => current.map((project) => project.id === projectId ? { ...project, name: saved } : project));
      projectRenameDialogRef.current?.close();
    } catch (error) { setProjectRenameError(String(error)); }
    finally { setVaultBusy(false); }
  }

  async function deleteProject(event: React.FormEvent) {
    event.preventDefault();
    const confirmation = projectDeleteNameRef.current?.value ?? "";
    setVaultBusy(true); setProjectDeleteError("");
    try {
      await invoke("delete_project", { projectId, confirmation });
      projectDeleteDialogRef.current?.close();
      selectProject("default");
    } catch (error) { setProjectDeleteError(String(error)); }
    finally { setVaultBusy(false); }
  }

  const needsVaultPassphrase = vaultStatus.code_required
    || (!vaultStatus.exists && (vaultProtection === "passphrase" || !vaultStatus.account_supported));

  function openVaultUnlock() {
    if (vaultBusy || vaultUnlockInFlight.current || vaultStatus.unlocked) return;
    setVaultError("");
    if (vaultStatus.exists && !needsVaultPassphrase) {
      void unlockVault();
    } else {
      vaultPromptRef.current?.showModal();
    }
  }

  async function unlockVault(event?: React.FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    if (vaultUnlockInFlight.current || vaultStatus.unlocked) return;
    const form = event?.currentTarget;
    const fields = form ? new FormData(form) : null;
    const password = String(fields?.get("passphrase") ?? "");
    const confirmation = String(fields?.get("confirmPassphrase") ?? "");
    const needsCode = needsVaultPassphrase;
    if (needsCode && !vaultStatus.exists && password !== confirmation) {
      setVaultError("The passphrases do not match.");
      return;
    }
    vaultUnlockInFlight.current = true;
    setVaultBusy(true);
    setVaultError("");
    try {
      await invoke("unlock_vault", { password: needsCode ? password : "", create: !vaultStatus.exists, useAccount: vaultStatus.exists ? !vaultStatus.code_required : vaultProtection !== "passphrase" && vaultStatus.account_supported, requireAuthentication: vaultProtection === "system" });
      vaultPromptRef.current?.close();
      const animate = lockedSafeRef.current && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      if (animate) {
        setVaultRevealing(true);
      }
      setVaultStatus((status) => ({ ...status, exists: true, unlocked: true }));
      setVaultContentsLoading(true);
      void refreshVault();
      if (animate) {
        // Keep the open safe visible until the Projects view can take its place.
        await new Promise(resolve => setTimeout(resolve, 620));
        setVaultRevealing(false);
      }
    } catch (error) { setVaultError(String(error)); }
    finally {
      form?.reset();
      vaultUnlockInFlight.current = false;
      setVaultRevealing(false);
      setVaultBusy(false);
    }
  }

  async function checkVaultIntegrity() {
    setVaultBusy(true);
    setVaultError("");
    setSettingsMessage("");
    try {
      await invoke("verify_vault_integrity");
      setSettingsMessage("Encrypted database, SQLCipher page authentication and foreign-key checks passed.");
    } catch (error) { setVaultError(String(error)); }
    finally { setVaultBusy(false); }
  }

  async function lockVault() {
    void invalidateOutput();
    ++vaultLoadRef.current;
    ++vaultActionEpoch.current;
    setVaultBusy(true);
    setHistoryRestoration(null);
    try {
      await invoke("lock_vault");
      animateVaultLock.current = true;
      setVaultStatus((status) => ({ ...status, unlocked: false }));
      setRestoreInput(null);
      setRestorationPlan(null);
      setSavedIdentities([]);
      setVaultRecords([]);
      setExpandedHistoryId(null); setHistoryBody(undefined);
      setSavedRules([]);
      setProjects([]);
      setProcessed(null);
      setValidation(null);
      setIdentityQuery("");
      if (identityNameRef.current) identityNameRef.current.value = "";
      setRulesDraft(null);
      await refreshVault();
    } catch (error) { setVaultError(String(error)); }
    finally { setVaultBusy(false); }
  }

  async function addIdentity(event: React.FormEvent) {
    event.preventDefault();
    setVaultBusy(true);
    setVaultError("");
    try {
      await invoke("save_identity", { projectId,
        original: identityNameRef.current?.value ?? "",
        entityType: identityCategory,
      });
      if (identityNameRef.current) identityNameRef.current.value = "";
      await refreshVault();
    } catch (error) { setVaultError(String(error)); }
    finally { setVaultBusy(false); }
  }

  async function deleteMapping(identity: SavedIdentity) {
    if (!window.confirm(t("Delete the saved mapping for “{0}” ({1}) from this project? This may permanently prevent re-identification of exported documents using this mapping. Saved originals in document history can still be restored. Processing this identity again will create a new token.", identity.original, identity.pseudonym))) return;
    setVaultBusy(true); setVaultError("");
    try {
      await invoke("delete_saved_identity", { id: identity.id, projectId });
      await refreshVault();
    } catch (error) { setVaultError(String(error)); }
    finally { setVaultBusy(false); }
  }

  async function applySavedIdentity(id: string) {
    const epoch = vaultActionEpoch.current;
    setLoading(true);
    setVaultError("");
    try {
      const found = await invoke<ValidatedDetection[]>("find_saved_identity", { id, text, projectId });
      if (epoch !== vaultActionEpoch.current) return;
      if (!found.length) {
        setVaultError("No matches in the current document. Paste or upload a document containing this identity first.");
        return;
      }
      const additions = found.filter(hit => ![...detections, ...suppressed].some(item => rangesOverlap(hit, item)));
      setDetections((current) => [...current, ...additions.map((item) => ({
        ...item, status: "pending" as ReviewStatus, confidence: null, provenance: ["vault"], requires_review: true,
      }))].sort((a, b) => a.start - b.start));
      setAnalyzed(true);
      setProcessed(null);
      setValidation(null);
      setReviewError(""); setReviewNotice("");
      setWorkspaceView("Pseudonymize");
    } catch (error) { setVaultError(String(error)); }
    finally { setLoading(false); }
  }


  async function changeProtection(event: React.FormEvent) {
    event.preventDefault();
    const password = protectionPasswordRef.current?.value ?? "";
    if (vaultProtection === "passphrase" && password !== protectionConfirmRef.current?.value) {
      setVaultError("The passphrases do not match."); return;
    }
    setVaultBusy(true); setVaultError(""); setSettingsMessage("");
    try {
      await invoke("set_vault_protection", { useAccount: vaultProtection !== "passphrase", requireAuthentication: vaultProtection === "system", password });
      await refreshVault();
      setSettingsMessage("Vault protection updated. Saved identities and documents were kept.");
    } catch (error) { setVaultError(String(error)); }
    finally {
      if (protectionPasswordRef.current) protectionPasswordRef.current.value = "";
      if (protectionConfirmRef.current) protectionConfirmRef.current.value = "";
      setVaultBusy(false);
    }
  }

  async function saveRules(event: React.FormEvent) {
    event.preventDefault();
    const rules = (rulesDraft ?? savedRules.map(rule => rule.phrase).join("\n")).split("\n").map((phrase) => phrase.trim())
      .filter(Boolean).map((phrase) => ({ phrase, entity_type: "INDIRECT_IDENTIFIER" }));
    setVaultBusy(true); setVaultError(""); setSettingsMessage("");
    try {
      await invoke("save_detection_rules", { rules, projectId });
      setSavedRules(rules);
      setRulesDraft(null);
      setSettingsMessage("Custom phrases saved.");
    } catch (error) { setVaultError(String(error)); }
    finally { setVaultBusy(false); }
  }

  function clearWorkspace() {
    if (!window.confirm(t("Clear the current document, review decisions, and preview? Saved Vault data will be kept."))) return;
    replaceDocumentText("");
    setImportedDocument(null); setProcessed(null); setHistoryRestoration(null);
    setExportMessage(""); setReviewQuery(""); setReviewFilter("all");
  }

  async function resetVault(event: React.FormEvent) {
    event.preventDefault();
    const confirmation = resetConfirmationRef.current?.value ?? "";
    setVaultBusy(true); setResetError("");
    try {
      ++vaultActionEpoch.current;
      const synced = await invoke<boolean>("reset_vault", { confirmation });
      setProjectId("default");
      ++vaultLoadRef.current;
      setVaultRecords([]); setSavedIdentities([]); setSavedRules([]);
      setRulesDraft(null);
      if (identityNameRef.current) identityNameRef.current.value = "";
      setExportMessage("");
      setProcessed(null); setHistoryRestoration(null); setIdentityQuery("");
      setExpandedHistoryId(null); setHistoryBody(undefined);
      setSettingsMessage(synced ? "Vault reset. Saved identities, mappings, rules, and history were cleared."
        : "Veil switched to an empty Vault, but could not sync the change to disk. After an unexpected shutdown, check which Vault opens before continuing.");
      await refreshVault("default");
      resetDialogRef.current?.close();
      if (resetConfirmationRef.current) resetConfirmationRef.current.value = "";
    } catch (error) { setResetError(String(error)); }
    finally { setVaultBusy(false); }
  }

  async function exportText(record: Pick<ProcessedRecord, "id">, format = "txt", history = false, openAfterSave = false) {
    if (loading || (!history && currentPreview?.record.id !== record.id)) return;
    setLoading(true);
    setExportMessage("Preparing export…");
    const epoch = outputEpoch.current;
    try {
      const saved = await invoke<SaveOutcome>("export_processed_text", {
        recordId: record.id, format, historyProject: history ? projectId : null, interfaceLanguage, openAfterSave,
      });
      if (epoch === outputEpoch.current) setExportMessage(exportOutcomes[saved]);
    } catch (error) {
      if (epoch === outputEpoch.current) setExportMessage(t("Export failed: {0}", t(String(error))));
    } finally {
      setLoading(false);
    }
  }

  async function exportWithOriginalLayout(format: "docx" | "pdf" | "csv" | "xlsx" | "pptx", openAfterSave: boolean) {
    if (!currentPreview || !importedDocument?.source_id || loading) return;
    setLoading(true);
    setExportMessage("Preparing export…");
    const epoch = outputEpoch.current;
    const command = format === "pdf" ? "export_processed_pdf_layout"
      : format === "docx" ? "export_processed_docx" : "export_processed_native";
    try {
      const saved = await invoke<SaveOutcome>(command, {
        sourceId: importedDocument.source_id, recordId: currentPreview.record.id, interfaceLanguage, openAfterSave,
        ...(command === "export_processed_native" ? { format } : {}),
      });
      if (epoch === outputEpoch.current) setExportMessage(exportOutcomes[saved]);
    } catch (error) {
      if (epoch === outputEpoch.current) setExportMessage(t("Export failed: {0}", t(String(error))));
    } finally {
      setLoading(false);
    }
  }

  async function clearVault() {
    if (!window.confirm(t("Clear this project’s history? Exact restoration and recovery of document-only pseudonyms may be lost. Current project mappings will be kept."))) return;
    setVaultBusy(true);
    try {
      await invoke("clear_vault_records", { projectId });
      setVaultRecords([]);
      setHistoryRestoration(null);
      setProcessed(null);
      setVaultError("");
      await refreshVault();
    } catch (error) { setVaultError(String(error)); }
    finally { setVaultBusy(false); }
  }

  async function deleteHistoryDocument(id: string, label: string) {
    if (vaultBusy || loading || !window.confirm(t("Delete {0} from this project's history? You will lose the saved original for this document.", label))) return;
    setVaultBusy(true);
    setVaultError("");
    try {
      await invoke("delete_vault_record", { projectId, id });
      setVaultRecords(records => records.filter(record => record.id !== id));
      setHistoryRestoration(current => current?.id === id ? null : current);
      await refreshVault();
    } catch (error) { setVaultError(String(error)); }
    finally { setVaultBusy(false); }
  }



  const filteredDetections = useMemo(() => detections.filter(item =>
    (reviewFilter === "all" || item.status === reviewFilter)
    && (reviewCategory === "all" || item.entity_type === reviewCategory)
    && item.text.toLowerCase().includes(reviewQuery.trim().toLowerCase())
  ), [detections, reviewFilter, reviewCategory, reviewQuery]);
  const reviewGroups = useMemo(() => groupDetections(filteredDetections), [filteredDetections]);
  const textBytes = useMemo(() => new TextEncoder().encode(text).length, [text]);
  const reviewPageCount = Math.max(1, Math.ceil(reviewGroups.length / 50));
  const visibleReviewPage = Math.min(reviewPage, reviewPageCount - 1);
  const editingDetection = detections.find((item) => item.id === editingId);

  function cancelEdit() {
    setEditingId(null);
    setManualSelection(null);
    setReviewError(""); setReviewNotice("");
  }

  function revealDetection(item: ReviewedDetection) {
    if (!item.needsCorrection && editingId === null && (pseudonymizing || currentPreview)) {
      setInspectOccurrence(true);
      documentWorkspace.current?.reveal(item.id);
      return;
    }
    const input = inputRef.current;
    if (!input || item.needsCorrection) return;
    const chars = Array.from(text);
    input.focus();
    input.setSelectionRange(chars.slice(0, item.start).join("").length, chars.slice(0, item.end).join("").length);
    // Focus the selection within a long textarea as well as the page.
    input.blur();
    input.focus();
    input.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function nextOccurrence(item: ReviewedDetection) {
    const group = reviewGroups.find(group => matchKey(group[0]) === matchKey(item));
    if (!group) return;
    const next = group[(group.findIndex(hit => hit.id === item.id) + 1) % group.length];
    setActiveOccurrences(current => ({ ...current, [matchKey(item)]: next.id }));
    revealDetection(next);
  }

  function startEdit(item: ReviewedDetection) {
    setEditingId(item.id);
    setManualSelection(null);
    setSelectionHint(false);
    setReviewError(""); setReviewNotice("");
    setManualError("");
    const input = inputRef.current;
    if (input) {
      input.focus();
      // Convert code-point offsets back to the textarea's UTF-16 offsets.
      const chars = Array.from(text);
      input.setSelectionRange(chars.slice(0, item.start).join("").length, chars.slice(0, item.end).join("").length);
      input.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  function toggleCategoryGroup(values: string[]) {
    if (loading) return;
    setCategoryPreferences(current => toggleCategorySelection(current, values));
  }

  function changeAllCategories(enabled: boolean) {
    if (loading) return;
    setCategoryPreferences(setAllCategories(enabled));
  }

  function updateText(value: string, edit?: SourceEdit) {
    if (value === text) return;
    if (!pseudonymizing || processed) void invalidateOutput(pseudonymizing);
    {
      setDetections(current => rebaseDetections(text, value, current, { edit, requireIndividualReview: true }).map((item, index) => {
        const previous = current[index];
        if (item.text !== previous.text || item.needsCorrection || (item.requires_review && item.status === "pending"
          && (item.status !== previous.status || !previous.requires_review))) {
          return { ...item, pseudonym: undefined };
        }
        return item;
      }));
      if (analyzed) setDocumentEdited(true);
    }
    setText(value);
    setSuppressed(current => rebaseExclusions(text, value, current, edit));
    setEditingId(null);
    setSelectionHint(false);
    setError("");
    setValidation(null);
    setReviewError(""); setReviewNotice("");
    setManualError("");
    setManualSelection(null);
  }

  function replaceDocumentText(value: string) {
    setInspectOccurrence(false);
    documentWorkspace.current?.resetContext();
    void invalidateOutput();
    setText(value);
    setSuppressed([]);
    setDetections([]);
    setIdentityReview(null);
    setAnalyzed(false);
    setDocumentEdited(false);
    setEditingId(null);
    setSelectionHint(false);
    setManualSelection(null);
    setValidation(null);
    setError("");
    setReviewError(""); setReviewNotice("");
    setManualError("");
    setImportError("");
  }

  async function uploadDocument(droppedPath?: string) {
    if (loading || importInFlightRef.current) return;
    importInFlightRef.current = true;
    setLoading(true);
    setImporting(true);
    setImportError("");
    try {
      const document = droppedPath ? await invoke<ParsedDocument>("parse_dropped_document", { path: droppedPath, maxFileMb: importLimitMb }) : await invoke<ParsedDocument | null>("parse_document", { maxFileMb: importLimitMb, interfaceLanguage });
      // Cancellation and failures preserve the current text and review decisions.
      if (document) {
        replaceDocumentText(document.text);
        setImportedDocument(document);
        setRestoreInput(workspaceView === "Vault" && vaultTab === "restore" ? document : null);
      }
    } catch (error) {
      setImportError(importErrorMessage(error));
    } finally {
      setLoading(false);
      setImporting(false);
      importInFlightRef.current = false;
    }
  }

  const onNativeDrop = useEffectEvent((payload: { type: string; paths?: string[]; position?: { x: number; y: number } }, scale: number) => {
    const area = dropRegionRef.current?.getBoundingClientRect();
    const point = payload.position;
    const inside = !!area && !!point && point.x / scale >= area.left && point.x / scale <= area.right
      && point.y / scale >= area.top && point.y / scale <= area.bottom;
    if (payload.type === "leave") { setDragging(false); return; }
    if (payload.type === "enter" || payload.type === "over") {
      setDragging(inside && !loading); return;
    }
    if (payload.type === "drop") {
      setDragging(false);
      if (!inside || loading || !documentView) return;
      if (payload.paths?.length !== 1) { setImportError("Drop one document at a time."); return; }
      void uploadDocument(payload.paths[0]);
    }
  });

  useEffect(() => {
    let disposed = false;
    let unlisten: (() => void) | undefined;
    const connect = async () => {
      try {
        const scale = await getCurrentWindow().scaleFactor();
        const stop = await getCurrentWebview().onDragDropEvent((event) => {
          if (event.payload.type !== "drop") { onNativeDrop(event.payload, window.devicePixelRatio || scale); return; }
          void getCurrentWindow().scaleFactor().then(
            current => { if (!disposed) onNativeDrop(event.payload, current); },
            () => { if (!disposed) onNativeDrop(event.payload, window.devicePixelRatio || scale); },
          );
        });
        if (disposed) stop(); else unlisten = stop;
      } catch { /* Browser previews use the native upload button in the desktop app. */ }
    };
    void connect();
    return () => { disposed = true; unlisten?.(); };
  }, []);


  function removeDocument() {
    if (loading) return;
    setImportedDocument(null);
    replaceDocumentText("");
    requestAnimationFrame(() => inputRef.current?.focus());
  }

  function addManualDetection() {
    if (!manualSelection || !analyzed || loading) {
      return;
    }
    if (manualCategory === "custom"
      && (!/^CUSTOM_[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$/.test(customManualCategory) || customManualCategory.length > 39)) {
      setManualError("Enter a custom code such as CUSTOM_TEAM_CODE, with up to 32 characters after CUSTOM_.");
      return;
    }

    const overlaps = detections.some(
      (item) =>
        item.status !== "rejected" &&
        rangesOverlap(manualSelection, item)
    );

    if (overlaps) {
      setManualError(
        "This selection overlaps an existing detection. Reject that detection first if you want to replace it."
      );
      return;
    }

    const newDetection: ReviewedDetection = {
      id: crypto.randomUUID(),
      text: manualSelection.text,
      start: manualSelection.start,
      end: manualSelection.end,
      entity_type: manualCategory === "custom" ? customManualCategory : manualCategory,
      confidence: null,
      status: "pending",
    };

    setDetections((current) =>
      [...current, newDetection].sort(
        (first, second) => first.start - second.start
      )
    );

    setManualSelection(null);
    setManualError("");
    setReviewError(""); setReviewNotice("");
  }

  function updateDetectionBoundary(id: string) {
    if (!manualSelection || !analyzed || loading) {
      return;
    }

    const target = detections.find((item) => item.id === id);

    if (!target) {
      return;
    }

    const overlaps = detections.some(
      (item) =>
        item.id !== id &&
        item.status !== "rejected" &&
        rangesOverlap(manualSelection, item)
    );

    if (overlaps) {
      setReviewError(
        "The selected text overlaps another active detection. Reject that detection first."
      );
      return;
    }

    if (pseudonymizing && processed) void invalidateOutput(true);
    setDetections((current) =>
      current
        .map((item) =>
          item.id === id
            ? {
                ...item,
                text: manualSelection.text,
                start: manualSelection.start,
                end: manualSelection.end,
                confidence: null,
                pseudonym: undefined,
                needsCorrection: false,
                status: "pending" as ReviewStatus,
              }
            : item
        )
        .sort((first, second) => first.start - second.start)
    );

    setEditingId(null);
    setManualSelection(null);
    setManualError("");
    setReviewError(""); setReviewNotice("");
  }

  function updateDetectionCategory(id: string, entityType: string, requiresReview = false) {
    if (loading) return;
    if (pseudonymizing && processed) void invalidateOutput(true);
    setReviewError(""); setReviewNotice("");
    setManualError("");

    setDetections((current) =>
      current.map((item) =>
        item.id === id
          ? {
              ...item,
              entity_type: entityType,
              requires_review: item.requires_review || requiresReview,
              suggested_entity_type: undefined,
              pseudonym: undefined,
              status:
                item.status === "rejected" ? "rejected" : "pending",
            }
          : item
      )
    );
  }

  function applyDecision(ids: string[], status: ReviewStatus, findRepeats = false) {
    if (loading || editingId !== null) return;
    const result = applyReviewDecision(text, detections, ids, status, findRepeats, suppressed);
    if (pseudonymizing && processed && (result.changed || result.added)) void invalidateOutput(true);
    setDetections(result.items);
    setReviewError(""); setManualError("");
    setReviewNotice({ status, changed: result.changed, added: result.added, skipped: result.skipped, truncated: result.truncated });
  }

  function updateReviewStatus(id: string, status: ReviewStatus) {
    applyDecision([id], status);
  }

  async function detectPII(vaultOnly = false) {
    if (loading || engineBusy || vaultBusy || !text.trim() || textBytes > 500_000 || detectionEntities.length === 0) {
      return;
    }
    if (vaultOnly ? !pseudonymizing || !vaultStatus.unlocked : !engineReady || !detectionReady) return;

    const playCompletion = prepareCompletionClick();
    const epoch = outputEpoch.current;
    if (!vaultOnly) engineStatus.invalidate("detection");
    setLoading(true);
    setDetecting(!vaultOnly);
    setCancellingDetection(false);
    setError("");

    try {
      let ambiguous = 0;
      let response: DetectionResponse;
      if (vaultOnly) {
        const result = await invoke<{ matches: ValidatedDetection[]; ambiguous: number }>(
          "find_vault_matches", { projectId, text, categories: detectionEntities },
        );
        ambiguous = result.ambiguous;
        response = { detections: result.matches.map(item => ({
          ...item, confidence: null, provenance: ["vault"], requires_review: true,
        })) };
      } else {
        response = await invoke<DetectionResponse>("detect_with_rules", { projectId,
          sourceId: importedDocument?.source_id,
          text,
          entities: detectionEntities,
          options: {
            language: documentLanguage,
          },
        });
      }

      if (epoch !== outputEpoch.current) return;
      const key = (item: Pick<Detection, "start" | "end" | "entity_type" | "text">) =>
        JSON.stringify([item.start, item.end, item.entity_type, item.text]);
      const prior = new Map(detections.filter(item => !item.needsCorrection).map(item => [key(item), item]));
      const nextDetections = response.detections.map(item => {
        const identity = key(item);
        const previous = prior.get(identity);
        prior.delete(identity);
        return {
          ...item,
          id: previous?.id ?? crypto.randomUUID(),
          status: previous?.status ?? "pending" as const,
          pseudonym: previous?.pseudonym,
          requires_review: item.requires_review || previous?.requires_review,
        };
      });
      if ([...prior.values()].some(item => item.status !== "pending" || item.confidence === null)
        && !window.confirm(t("Apply the new scan? Some reviewed or manually added occurrences are missing. Cancel to keep reviewing."))) return;
      void invalidateOutput(pseudonymizing);
      playCompletion();
      documentWorkspace.current?.resetContext();
      setInspectOccurrence(false);
      setValidation(null);
      setReviewError("");
      setReviewNotice(vaultOnly
        ? t("{0} exact Vault matches. {1} ambiguous occurrences left for manual review.", nextDetections.length, ambiguous)
        : "");
      setManualError("");
      setManualSelection(null);
      setIdentityReview(null);
      setReviewPage(0);
      setEditingId(null);
      setSelectionHint(false);
      setDetections(nextDetections);
      setSuppressed(response.suppressed ?? []);
      setAnalyzed(true);
      setDocumentEdited(false);
    } catch (err) {
      if (epoch === outputEpoch.current) setError(String(err));
      else if (String(err).includes("cancelled")) setError("Detection cancelled.");
    } finally {
      setLoading(false);
      setDetecting(false);
      setCancellingDetection(false);
      if (!vaultOnly) void engineStatus.refresh();
    }
  }


  function cancelDetection() {
    void invalidateOutput(pseudonymizing);
    setCancellingDetection(true);
    void invoke("cancel_detection").catch(error => { setError(String(error)); setCancellingDetection(false); });
  }

  function openInferenceSetup() {
    setInferenceTab("profiles");
    setSettingsTab("developer");
    if (workspaceView === "Office") {
      setOfficeInferenceOpen(true);
      return;
    }
    setWorkspaceView("Settings");
  }

  function inferenceSettings(visible: boolean) {
    return <>
      <SettingsTabs name="Inference" tabs={inferenceTabs} active={inferenceTab} onChange={setInferenceTab} nested />
      <EnginePanel view={inferenceTab === "models" ? "Model Library" : "Profiles"}
        visible={visible} busy={engineBusy || loading || !engineReady} onBusy={setEngineBusy}
        onProfileChanged={() => setError("")} onShowModels={() => setInferenceTab("models")} statusRead={statusRead} />
    </>;
  }

  async function reviewIdentityLinks() {
    setReviewError("");
    try {
      const approved = prepareProcessing(text, detections, false);
      const proposals = await invoke<IdentityProposal[]>("propose_identity_links", {
        text, detections: approved, projectId,
      });
      const previous = identityReview?.context === identityContext ? identityReview.confirmed : [];
      setIdentityReview({
        context: identityContext, rows: detections, proposals,
        confirmed: previous.filter(id => proposals.some(proposal => proposal.id === id)),
      });
    } catch (error) {
      setReviewError(error instanceof Error ? error.message : String(error));
    }
  }

  function setWorkspaceSelection(selection: ManualSelection | null, message = "") {
    setManualSelection(current => current?.start === selection?.start && current?.end === selection?.end
      && current?.text === selection?.text ? current : selection);
    setManualError(message);
    if (selection) setSelectionHint(false);
  }

  function addWorkspaceSelection(selection: ManualSelection, entity_type: string, pseudonym: string, superseded: string[]) {
    if (loading || editingId !== null) return;
    if (invalidCustomPseudonym(pseudonym) || /^[A-Z0-9_]+_\d{3,}$/.test(pseudonym)) {
      setManualError("Choose a pseudonym of 1–64 characters without brackets or reserved prefixes.");
      return;
    }
    const replacementIds = new Set(superseded);
    const original = Array.from(text).slice(selection.start, selection.end).join("");
    if (!selection.text.trim() || original !== selection.text) {
      setManualError("Select the phrase again. The document has changed.");
      return;
    }
    if (detections.some(item => item.status !== "rejected" && !item.needsCorrection
      && rangesOverlap(selection, item) && !replacementIds.has(item.id))) {
      setManualError("The selection overlaps another occurrence. Review the highlighted conflict.");
      return;
    }
    if (processed) void invalidateOutput(true);
    const updated = superseded.length
      ? applyReviewDecision(text, detections, superseded, "rejected").items
      : detections;
    const item: ReviewedDetection = {
      ...selection, id: crypto.randomUUID(), entity_type, pseudonym: pseudonym || undefined,
      status: "pending", confidence: null,
    };
    setDetections([...updated, item].sort((first, second) => first.start - second.start));
    setAnalyzed(true);
    setWorkspaceSelection(null);
    setReviewError("");
    setReviewNotice("Selected phrase added for review.");
    documentWorkspace.current?.reveal(item.id);
  }

  async function saveWorkspacePseudonym(ids: string[], value: string): Promise<string | undefined> {
    if (loading || processingInFlight.current || editingId !== null) return "Wait for the current review action to finish.";
    if (invalidCustomPseudonym(value)) {
      return "Choose a pseudonym of 1–64 characters without brackets or reserved prefixes.";
    }
    const targets = new Set(ids);
    const previous = new Map(currentPreview?.record.replacements.map(replacement => [replacement.start, replacement.replacement]));
    const editingPreview = currentPreview && detections.some(item =>
      targets.has(item.id) && item.status === "accepted" && previous.has(item.start));
    // Separate occurrences get fresh defaults on each processing run. Keep their
    // displayed tokens when editing a different identity in the same preview.
    const separate = new Set(currentIdentityReview?.proposals.filter(proposal =>
      proposal.separate && confirmedIdentityLinks.includes(proposal.id)).flatMap(proposal => proposal.members));
    const rows = detections.map(item => {
      if (targets.has(item.id)) return { ...item, pseudonym: value || undefined };
      if (editingPreview && separate.has(item.id) && item.status === "accepted" && item.pseudonym === undefined) {
        const token = previous.get(item.start);
        return { ...item, pseudonym: currentPreview?.record.bracketed_pseudonyms ? token?.slice(1, -1) : token };
      }
      return item;
    });
    if (editingPreview && value) return processReview(rows, currentIdentityReview, currentPreview.revision);
    if (processed) void invalidateOutput(true);
    setDetections(rows);
    if (currentIdentityReview) setIdentityReview({ ...currentIdentityReview, rows });
  }

  const [restorationPlan, setRestorationPlan] = useState<{
    context: string; mode: "exact" | "mapping"; historyId?: string;
    matches: string[]; occurrences: Replacement[]; unmatched: number; fingerprint: string;
  } | null>(null);
  const [restoreSelected, setRestoreSelected] = useState<Set<number>>(new Set());
  const [restoreLimit, setRestoreLimit] = useState(100);
  const activeRestoration = restorationPlan?.context === reviewSnapshot && vaultStatus.unlocked
    && vaultTab === "restore" && workspaceView === "Vault" ? restorationPlan : null;

  const [restorationSearching, setRestorationSearching] = useState(false);

  async function inspectRestoration(mode: "exact" | "mapping", historyId?: string) {
    if (!restoreInput?.source_id || loading || !vaultStatus.unlocked) return;
    const ready = invalidateOutput();
    const epoch = outputEpoch.current;
    setRestorationPlan(null);
    setRestoreSelected(new Set());
    setRestoreLimit(100);
    setLoading(true);
    setRestorationSearching(mode === "exact" && !historyId);
    setExportMessage("");
    setValidation(null);
    try {
      if (await ready === undefined || epoch !== outputEpoch.current) return;
      const result = await invoke<Pick<NonNullable<typeof restorationPlan>, "matches" | "occurrences" | "unmatched" | "fingerprint">>(
        "inspect_imported_restoration", { projectId, sourceId: restoreInput.source_id, mode, historyId },
      );
      if (epoch !== outputEpoch.current) return;
      setRestorationPlan({ ...result, mode, historyId, context: reviewSnapshot });
    } catch (error) {
      if (epoch === outputEpoch.current) setValidation({ snapshot: reviewSnapshot, success: false, message: String(error) });
    } finally {
      setRestorationSearching(false);
      setLoading(false);
    }
  }

  async function restoreImportedDocument() {
    if (!activeRestoration || !restoreSelected.size || !restoreInput?.source_id || loading) return;
    const ready = invalidateOutput();
    const epoch = outputEpoch.current;
    setLoading(true);
    try {
      const reviewRevision = await ready;
      if (epoch !== outputEpoch.current || reviewRevision === undefined) return;
      const result = await invoke<ProcessedPreview>("restore_imported_project_text", {
        projectId, sourceId: restoreInput.source_id, mode: activeRestoration.mode,
        historyId: activeRestoration.historyId, fingerprint: activeRestoration.fingerprint,
        selected: [...restoreSelected], reviewRevision,
      });
      if (epoch !== outputEpoch.current) {
        void invoke("invalidate_review_export", { recordId: result.id }).catch(() => undefined);
        return;
      }
      setProcessed({ record: result, snapshot: reviewSnapshot, mode: workspaceView, revision: reviewRevision });
      setValidation({
        snapshot: reviewSnapshot, success: true,
        message: t("{0} occurrences restored. {1} proposed occurrences left unchanged. {2} unmatched generated tokens.",
          result.count, activeRestoration.occurrences.length - result.count, activeRestoration.unmatched),
      });
    } catch (error) {
      if (epoch === outputEpoch.current) setValidation({ snapshot: reviewSnapshot, success: false, message: String(error) });
    } finally {
      setLoading(false);
    }
  }

  async function processReview(rows: ReviewedDetection[], links: typeof currentIdentityReview,
    previousRevision?: number): Promise<string | undefined> {
    const playCompletion = prepareCompletionClick();
    const ready = previousRevision === undefined ? invalidateOutput(pseudonymizing) : Promise.resolve(previousRevision);
    setLoading(true);
    if (previousRevision === undefined) setValidation(null);
    const epoch = outputEpoch.current;
    processingInFlight.current = true;
    try {
      const reviewRevision = await ready;
      if (epoch !== outputEpoch.current) return;
      if (reviewRevision === undefined) throw new Error("The review session is unavailable. Try again.");
      const mode = workspaceView === "Pseudonymize" ? "pseudonymize" : "anonymize";
      const accepted = prepareProcessing(text, rows, false, true);
      let linkReview = links;
      const previous = mode === "pseudonymize" && identityReview?.context === identityContext ? identityReview.confirmed : [];
      if (!linkReview && previous.length && accepted.length >= 2) {
        const proposals = await invoke<IdentityProposal[]>("propose_identity_links", {
          text, detections: accepted, projectId,
        });
        linkReview = {
          context: identityContext, rows, proposals,
          confirmed: previous.filter(id => proposals.some(proposal => proposal.id === id)),
        };
      }
      if (epoch !== outputEpoch.current) return;
      const confirmed = linkReview?.confirmed ?? [];
      const snapshot = snapshotFor(identityContext, rows, confirmed);
      const pseudonyms = mode === "pseudonymize" ? Object.fromEntries(
        accepted.filter(item => item.pseudonym).map(item => [item.id, item.pseudonym]),
      ) : undefined;
      const result = await invoke<ProcessedPreview>("process_reviewed_text", {
        text,
        detections: accepted.map(({ id, entity_type, text, start, end }) => ({ id, entity_type, text, start, end })),
        mode, projectId, operationId: crypto.randomUUID(), confirmedIdentityLinks: confirmed,
        pseudonyms, acknowledgePartial: true, reviewRevision,
      });
      if (mode === "pseudonymize" && result.count) setLatestProcessedId(result.id);
      if (epoch !== outputEpoch.current) {
        void invoke("invalidate_review_export", { recordId: result.id }).catch(() => undefined);
        return;
      }
      playCompletion();
      setDetections(rows);
      if (linkReview) setIdentityReview({ ...linkReview, rows });
      setProcessed({ record: result, snapshot, mode: workspaceView, revision: reviewRevision });
      setResultNeedsRefresh(false);
      setExportMessage("");
      setValidation({
        snapshot,
        success: true,
        message: t("{0} accepted item(s) processed.", result.count)
          + (previous.length > confirmed.length ? " " + t("Some identity links changed. Review links before processing again.") : ""),
      });
      if (previousRevision === undefined) documentWorkspace.current?.showResult();
    } catch (err) {
      if (epoch !== outputEpoch.current) return;
      const message = t("Processing failed: {0}", String(err));
      if (previousRevision !== undefined) return message;
      setValidation({ snapshot: reviewSnapshot, success: false, message });
    } finally {
      processingInFlight.current = false;
      setLoading(false);
    }
  }

  async function validateAcceptedDetections(includePending = false) {
    if (loading || processingInFlight.current || !analyzed || editingId !== null) return;
    if (workspaceView === "Pseudonymize" && !vaultStatus.unlocked) {
      openVaultUnlock();
      return;
    }
    let rows = detections;
    try {
      const chosen = prepareProcessing(text, detections, includePending, true);
      const unresolved = detections.length - rejectedCount - chosen.length;
      const skipped = unresolved + suppressed.length;
      const summary = t("{0} selected for replacement, {1} unresolved, {2} rejected, {3} skipped (including excluded suggestions).", chosen.length, unresolved, rejectedCount, skipped);
      if ((!chosen.length || skipped || rejectedCount) &&
          !window.confirm(summary + (chosen.length ? " " + t("Process the selected subset?") : " " + t("Keep all text unchanged?")))) return;
      if (includePending) {
        const ids = new Set(chosen.map(item => item.id));
        rows = detections.map(item => ids.has(item.id) ? { ...item, status: "accepted" } : item);
      }
    } catch (error) {
      setValidation({ snapshot: reviewSnapshot, success: false, message: error instanceof Error ? error.message : String(error) });
      return;
    }
    await processReview(rows, currentIdentityReview);
  }

  const categoryPicker = () => <CategoryPicker selected={detectionEntities} custom={customCategories}
    toggle={code => toggleCategoryGroup([code])} toggleGroup={toggleCategoryGroup}
    setAll={changeAllCategories} disabled={loading} />;
  const phrasesEditor = <form className="settings-form vault-phrases-form" onSubmit={saveRules}>
    <label>{t("Identifying phrases")}<textarea aria-label={t("Custom identifying phrases")}
      value={rulesDraft ?? savedRules.map(rule => rule.phrase).join("\n")}
      onChange={event => setRulesDraft(event.target.value)}
      placeholder={t("A distinctive job title or description")} disabled={vaultBusy || loading} /></label>
    <button className="primary" disabled={vaultBusy || loading}>{t("Save phrases")}</button>
  </form>;

  const documentInput = <div className="document-input" aria-busy={importing}>
    <span className="input-size" id="input-size">{textBytes.toLocaleString()} {t("/ 500,000 text bytes")}</span>
    <textarea
      ref={bindDocumentInput}
      aria-label={t("Document input")}
      dir="auto"
      value={text}
      onChange={(event) => {
        const edit = inputEdit.current;
        inputEdit.current = undefined;
        updateText(event.target.value, edit);
      }}
      disabled={loading}
      aria-describedby={editingDetection ? "input-size edit-instructions" : "input-size"}
      placeholder={t("Type or paste your text here…")}
      onSelect={(event) => {
        const input = event.currentTarget;
        const start = input.selectionStart;
        const end = input.selectionEnd;
        const selectedText = input.value.slice(start, end);
        setManualError("");
        if ((!analyzed && workspaceView !== "Pseudonymize") || loading || textBytes > 500_000 || !selectedText.trim()) {
          setManualSelection(null);
          return;
        }
        setSelectionHint(false);
        const selected = manualScalarSelection(input.value, start, end);
        setWorkspaceSelection(selected, selected ? undefined : "Select whole visible characters, including any combined marks.");
      }}
    />
  </div>;
  const verificationDetails = currentPreview && <>
    {currentPreview.record.verification && <p role="status">
      {t("{0} exact matches to approved values in unchanged text. Check their context before sharing.", currentPreview.record.verification.exact)}
      {!!currentPreview.record.verification.ambiguous_numeric && " " + t("{0} matches are short numbers with potentially unrelated uses.", currentPreview.record.verification.ambiguous_numeric)}
      {currentPreview.record.verification.token_matches > 0 && " " + t("A generated token matches a reviewed value.")}
      {currentPreview.record.verification.variant_advisory && " " + t("A case or whitespace variant may remain.")}
      {currentPreview.record.verification.limited && " " + t("The known-value check reached its search limit.")}
    </p>}
    {!!currentPreview.record.verification?.offsets_utf8.length && <details><summary>{t("Known-value locations in the preview")}</summary>
      <p>{t("UTF-8 byte offsets start at zero.")} {currentPreview.record.verification.offsets_utf8.join(", ")}</p></details>}
  </>;
  const pdfLayoutMessages: Record<string, string> = {
    missing_runtime: "Original-layout PDF is unavailable in this runtime. Choose a fresh PDF.",
    unsupported_structure: "This PDF has unsupported structure for original-layout export. Choose a fresh PDF.",
    annotations_or_forms: "This PDF contains annotations or forms. Choose a fresh PDF.",
    hidden_text: "This PDF contains hidden text. Review the extracted text and choose a fresh PDF.",
    page_mismatch: "PDF readers disagree on the page count. Choose a fresh PDF.",
    could_not_inspect: "Veil could not inspect the original PDF layout. Choose a fresh PDF.",
    no_selectable_text: "This PDF has no selectable text. Veil does not review scanned images.",
  };
  const pdfLayoutReason = importedDocument?.pdf_layout_reason;
  const hasOriginalDocx = importedDocument?.file_type === "docx" && !!importedDocument.source_id
    && text === importedDocument.text && !!currentPreview?.record.count;

  const layoutLimits = importedDocument?.pdf_layout_limits;
  const pdfEditUnsupported = layoutLimits && currentPreview?.record.replacements.some(item =>
    Array.from(item.replacement).some(char => (char.codePointAt(0) ?? 0) > layoutLimits.max_code_point));
  const pdfTooManyEdits = layoutLimits && (currentPreview?.record.count ?? 0) > layoutLimits.replacements;
  const hasOriginalPdf = !pdfEditUnsupported && !pdfTooManyEdits && importedDocument?.file_type === "pdf" && importedDocument.pdf_layout_export
    && !!importedDocument.source_id && text === importedDocument.text && !!currentPreview?.record.count;

  const importedFormat = importedDocument?.file_type;
  const originalDataFormat = importedFormat === "csv" || importedFormat === "xlsx" || importedFormat === "pptx"
    ? importedFormat : null;
  const canExportOriginalData = !!originalDataFormat && !!importedDocument?.source_id
    && text === importedDocument.text && !!currentPreview?.record.count;
  const [exportChoice, setExportChoice] = useState("txt");
  const exportScope: Record<string, string> = {
    txt: "UTF-8 copy of the processed text. The source encoding and line endings may differ.",
    pdf: "Fresh copy from processed text. Source formatting and package components are excluded.",
    docx: "Fresh copy from processed text. Source formatting and package components are excluded.",
    "original-docx": "Edits supported Word text. Properties, notes, revisions, objects and links can remain. Images are outside text review.",
    "original-pdf": "Edits selectable PDF text and preserves page graphics. Images and scanned content are outside text review.",
    csv: "Edits reviewed CSV fields and preserves the other fields and record structure.",
    xlsx: "Edits supported cells. Hidden content, formulas, cached values, worksheet names, comments, links and objects can remain.",
    pptx: "Edits supported slide text. Notes, masters, fields, links, charts and images can remain. Check long replacements for clipping.",
  };

  function saveDocument(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!currentPreview || loading) return;
    const form = new FormData(event.currentTarget);
    const format = form.get("format");
    const openAfterSave = form.has("open-after-save");
    exportDialogRef.current?.close();
    if (format === "original-docx" && hasOriginalDocx) void exportWithOriginalLayout("docx", openAfterSave);
    else if (format === "original-pdf" && hasOriginalPdf) void exportWithOriginalLayout("pdf", openAfterSave);
    else if (canExportOriginalData && originalDataFormat && format === originalDataFormat) {
      void exportWithOriginalLayout(originalDataFormat, openAfterSave);
    }
    else if (format === "txt" || format === "pdf" || format === "docx") void exportText(currentPreview.record, format, false, openAfterSave);
  }

  const correctionPanel = editingDetection && <div className="edit-panel" aria-label={t("Correct detection")}>
              <div id="edit-instructions" role="status">
                <strong>{t("Editing “")}{editingDetection.text}”</strong>
                <p>{t("Select the corrected text in")} {pseudonymizing ? "Original" : t("the document above")}{t(", then save your correction.")}</p>
                <p>{t("Replacement:")} <strong>{manualSelection?.text ?? t("Select text above")}</strong></p>
              </div>
              <div className="edit-actions">
                <button className="secondary-button" onClick={cancelEdit} disabled={loading}>{t("Cancel")}</button>
                <button className="primary" disabled={loading || !manualSelection} onClick={() => updateDetectionBoundary(editingDetection.id)}>{t("Save correction")}</button>
              </div>
              {reviewError && <div className="error" role="alert">{t(reviewError)}</div>}
            </div>;
  const identityControls = acceptedCount >= 2 && <>
              <button className="secondary-button" disabled={loading || editingId !== null}
                onClick={() => void reviewIdentityLinks()}>{t("Find identity links")}</button>
              {currentIdentityReview && (currentIdentityReview.proposals.length === 0
                ? <p>{t("No unambiguous aliases among accepted occurrences.")}</p>
                : <><p>{t("Confirm aliases that should share a token. If identical names refer to different identities, choose separate tokens.")}</p>
                  {currentIdentityReview.proposals.map(proposal => <label className="engine-option" key={proposal.id}>
                    <input type="checkbox" checked={currentIdentityReview.confirmed.includes(proposal.id)}
                      disabled={loading || editingId !== null || currentIdentityReview.proposals.some(other =>
                        other.id !== proposal.id && currentIdentityReview.confirmed.includes(other.id)
                        && other.members.some(id => proposal.members.includes(id)))} onChange={event => {
                        const confirmed = event.target.checked
                          ? [...currentIdentityReview.confirmed, proposal.id]
                          : currentIdentityReview.confirmed.filter(id => id !== proposal.id);
                        if (pseudonymizing && processed) void invalidateOutput(true);
                        setIdentityReview({ ...currentIdentityReview, confirmed });
                      }} />
                    <span>{proposal.separate ? t("Use separate tokens for") : t("Use one token for")}
                    {proposal.members.map((id, index) => <span key={id}>
                      {index > 0 && " · "}<bdi>{detections.find(item => item.id === id)?.text}</bdi>
                    </span>)}<small>{proposal.reasons.map(reason => t(linkReasons[reason])).filter(Boolean).join(" · ")}</small></span>
                  </label>)}</>)}
            </>;
  const bulkAcceptIds = detections.filter(item =>
    item.status === "pending" && !item.requires_review && !item.needsCorrection
  ).map(item => item.id);

  function reviewList() {
    return <>
          <div className="panel-header">
            <h2 id="results-heading">{t("Review detections")}</h2>
            <span className="result-count">{detections.length - unresolvedCount} / {detections.length} {t("reviewed")}</span>
          </div>
          {documentEdited && <p className="selection-hint" role="status">{t("Review the affected detections after editing.")}</p>}
          {reviewError && !editingDetection && <div className="error" role="alert">{t(reviewError)}</div>}
          {detections.length > 0 && <div className="review-controls">
            <button className="secondary-button" disabled={loading || editingId !== null || bulkAcceptIds.length === 0}
              title={t("Accept all eligible pending detections. Individually flagged items still need review.")}
              onClick={() => applyDecision(bulkAcceptIds, "accepted")}>{t("Accept all")}</button>
            <details className="review-options">
              <summary>{t("Review options")}</summary>
          <div className="review-toolbar">
            <input type="search" aria-label={t("Search detected information")} placeholder={t("Search detected information")} value={reviewQuery} onChange={(event) => { setReviewQuery(event.target.value); setReviewPage(0); }} />
            <select aria-label={t("Filter review status")} value={reviewFilter} onChange={(event) => { setReviewFilter(event.target.value); setReviewPage(0); }}>
              <option value="all">{t("All detections")}</option>
              <option value="pending">{t("Pending review")}</option>
              <option value="accepted">{t("Accepted")}</option>
              <option value="rejected">{t("Rejected")}</option>
            </select>
            <select aria-label={t("Filter detection category")} value={reviewCategory} onChange={event => { setReviewCategory(event.target.value); setReviewPage(0); }}>
              <option value="all">{t("All categories")}</option>{documentCategories.map(category => <option key={category.value} value={category.value}>{t(category.label)}</option>)}
            </select>
            <button className="secondary-button" disabled={!reviewQuery && reviewFilter === "all" && reviewCategory === "all"} onClick={() => { setReviewQuery(""); setReviewFilter("all"); setReviewCategory("all"); setReviewPage(0); }}>{t("Clear filters")}</button>
          </div>
              <div className="bulk-review-actions">
                <button className="secondary-button" disabled={loading || editingId !== null || !filteredDetections.length}
                  onClick={() => applyDecision(filteredDetections.map(item => item.id), "rejected", false)}>{t("Reject filtered detections")}</button>
                {identityControls}
              </div>
            </details>
          </div>}
          {suppressed.length > 0 && <details className="suppressed-results"><summary>{suppressed.length} {t("suggestions excluded during detection")}</summary><p>{t("Excluded suggestions will stay unchanged. Select text in the document to add an item manually if needed.")}</p><ul>{suppressed.map((item, index) => <li key={index}><bdi>{item.text}</bdi> · {t(documentCategories.find(category => category.value === item.entity_type)?.label ?? item.entity_type)} · {t(item.reason)}</li>)}</ul></details>}
          {reviewNotice && <p className="review-notice" role="status">{typeof reviewNotice === "string" ? t(reviewNotice) : <>
            {t(reviewNotice.status === "pending" ? "{0} item(s) reset for review." :
              reviewNotice.status === "accepted" ? "{0} item(s) accepted." : "{0} item(s) rejected.", reviewNotice.changed)}
            {reviewNotice.added > 0 && " " + t("Found {0} additional occurrence(s) for individual review.", reviewNotice.added)}
            {reviewNotice.truncated && " " + t("More matches are available. Run Find repeats again to continue.")}
            {reviewNotice.skipped > 0 && " " + t("{0} item(s) need correction or overlap another detection.", reviewNotice.skipped)}
          </>}</p>}
          {detections.length > 0 && filteredDetections.length === 0 && <p role="status" className="selection-hint">{t("No detections match these filters.")}</p>}
          {detections.length === 0 ? (
            <div className="empty-results">{analyzed ? t("No detections to review.") : t("No detections yet.")}</div>
          ) : (
            <div className="detection-list">
              {reviewGroups.slice(visibleReviewPage * 50, (visibleReviewPage + 1) * 50).map(group => {
                const activeId = activeOccurrences[matchKey(group[0])];
                const item = group.find(occurrence => occurrence.id === activeId) ?? group[0];
                return <div className={`detection-item review-row ${item.status} ${editingId === item.id ? "editing" : ""}`}
                  key={item.id}>
                  <div className="entity-text">
                    <button className="detected-text-link" disabled={loading || !!item.needsCorrection} onClick={() => revealDetection(item)}
                      title={t("Show in document")}><strong><bdi>{item.text}</bdi></strong></button>
                    <p className="review-row-description">
                      {t(documentCategories.find(category => category.value === item.entity_type)?.label ?? item.entity_type)}
                      {item.status !== "pending" ? ` · ${t(item.status)}`
                        : item.needsCorrection ? " " + t("? Needs correction") : item.requires_review ? " " + t("? Review individually") : ""}
                    </p>
                  </div>
                  <div className="row-actions">
                    {item.status !== "accepted" && <button className="review-button accept-button" aria-label={t("Accept {0}", item.text)}
                      disabled={loading || editingId !== null || item.needsCorrection} onClick={() => updateReviewStatus(item.id, "accepted")}>{t("Accept")}</button>}
                    {item.status !== "rejected" && <button className="review-button reject-button" aria-label={t("Reject {0}", item.text)}
                      disabled={loading || editingId !== null} onClick={() => updateReviewStatus(item.id, "rejected")}>{t("Reject")}</button>}
                    <details className="review-item-options">
                      <summary aria-label={t("More actions for {0}", item.text)}>{t("More")}</summary>
                      <div className="review-item-fields">
                        <label>{t("Category")}<select aria-label={t("Category for {0}", item.text)} value={item.entity_type}
                          disabled={loading || editingId !== null} onChange={event => updateDetectionCategory(item.id, event.target.value)}>
                          {documentCategories.map(category => <option key={category.value} value={category.value}>{t(category.label)}</option>)}
                        </select></label>
                        <button className="secondary-button edit-button" aria-label={t("Edit {0}", item.text)} disabled={loading || editingId !== null}
                          onClick={() => startEdit(item)}><Icon name="edit" />{t("Edit range")}</button>
                        {group.length > 1 && <button type="button" className="secondary-button"
                          disabled={loading || editingId !== null} onClick={() => nextOccurrence(item)}>{t("Next match")}</button>}
                        {item.suggested_entity_type === "EMPLOYEE_ID" && item.status === "pending" &&
                          <button className="secondary-button" disabled={loading || editingId !== null || item.needsCorrection}
                            onClick={() => updateDetectionCategory(item.id, "EMPLOYEE_ID", true)}>{t("Use employee ID category")}</button>}
                        {item.status === "accepted" && <button className="secondary-button" disabled={loading || editingId !== null}
                          onClick={() => applyDecision([item.id], "accepted", true)}>{t("Find repeated text")}</button>}
                        {item.status !== "pending" && <button className="secondary-button" disabled={loading || editingId !== null}
                          onClick={() => updateReviewStatus(item.id, "pending")} aria-label={t("Reset review for {0}", item.text)}>{t("Reset decision")}</button>}
                      </div>
                    </details>
                  </div>
                </div>
              })}
            </div>
          )}
          {reviewGroups.length > 50 && <div className="review-pagination" aria-label={t("Detection pages")}>
            <button className="secondary-button" disabled={loading || visibleReviewPage === 0} onClick={() => setReviewPage(visibleReviewPage - 1)}>{t("Previous")}</button>
            <span>{t("Page")} {visibleReviewPage + 1} {t("of")} {reviewPageCount} - {reviewGroups.length} {t("matching groups")}</span>
            <button className="secondary-button" disabled={loading || visibleReviewPage + 1 >= reviewPageCount} onClick={() => setReviewPage(visibleReviewPage + 1)}>{t("Next")}</button>
          </div>}
    </>;
  }

  const detectDisabled = loading || engineBusy || !engineReady || !detectionReady || vaultBusy
    || !text.trim() || textBytes > 500_000 || detectionEntities.length === 0;
  const processingDisabled = loading || !analyzed || editingId !== null || !text.trim() || textBytes > 500_000;
  const hasEligible = detections.some(item => item.status === "accepted"
    || (item.status === "pending" && !item.requires_review && !item.needsCorrection));
  const includesPending = !confirmedIdentityLinks.length && detections.some(item =>
    item.status === "pending" && !item.requires_review && !item.needsCorrection);
  const documentLanguageControl = <label className="document-language">{t("Document language")}
    <select aria-label={t("Document language")} disabled={loading} value={documentLanguage}
      onChange={event => { setDocumentLanguage(event.target.value); }}>
      <option value="en">{t("English")}</option><option value="fr">Français</option><option value="es">{t("Español")}</option><option value="ar">{t("العربية")}</option>
    </select>
  </label>;
  const workspaceNotice = validation?.snapshot === reviewSnapshot ? validation : undefined;

  function occurrenceActions(id: string) {
    const item = detections.find(row => row.id === id);
    if (!item) return null;
    return <div className="document-context-actions">
      {item.suggested_entity_type === "EMPLOYEE_ID" && item.status === "pending" && <button className="secondary-button"
        disabled={loading || item.needsCorrection} onClick={() => updateDetectionCategory(id, "EMPLOYEE_ID", true)}>{t("Use employee ID category")}</button>}
      <button type="button" className="secondary-button" disabled={loading} onClick={() => startEdit(item)}>{t("Correct range")}</button>
      {item.status === "accepted" && <button type="button" className="secondary-button" disabled={loading}
        onClick={() => applyDecision([id], "accepted", true)}>{t("Find repeated text")}</button>}
    </div>;
  }

  const vaultPassphraseFields = needsVaultPassphrase && <>
    <label>{t("Passphrase")}<input name="passphrase" type="password" autoComplete={vaultStatus.exists ? "current-password" : "new-password"}
      required minLength={vaultStatus.exists ? 1 : 12} maxLength={1024} disabled={vaultBusy} /></label>
    {!vaultStatus.exists && <label>{t("Confirm passphrase")}<input name="confirmPassphrase" type="password" autoComplete="new-password"
      required minLength={12} maxLength={1024} disabled={vaultBusy} /></label>}
  </>;

  const showingSettings = workspaceView === "Settings" || (workspaceView === "Office" && officeInferenceOpen);
  const settingsContent = <section className="view-details settings-view">
          <SettingsTabs name="Settings" tabs={settingsTabs} active={settingsTab} onChange={setSettingsTab} />
          <div className="settings-content">
          <SettingsPanel id="detection" visible={settingsTab === "detection"}>
            <h2>{t("Detection categories")}</h2>
            {categoryPicker()}
            <a className="settings-text-link" href="#settings-panel-phrases" onClick={event => {
              event.preventDefault();
              setSettingsTab("phrases");
              document.getElementById("settings-tab-phrases")?.focus();
            }}>{t("Manage saved phrases")}</a>
          </SettingsPanel>
          <SettingsPanel id="phrases" visible={settingsTab === "phrases"}>
            <h2>{t("Saved phrases")}</h2>
            {vaultStatus.unlocked ? <>
              <p>{t("One phrase per line for")} <strong>{activeProjectName}</strong>{t(". Used when indirect identifiers are enabled.")}</p>
              {phrasesEditor}
            </> : <button className="secondary-button" onClick={() => { setVaultTab("phrases"); setWorkspaceView("Vault"); }}>{t("Open Vault to manage phrases")}</button>}
          </SettingsPanel>
          <SettingsPanel id="language" visible={settingsTab === "language"}>
            <h2>{t("Language")}</h2>
            <div className="settings-preferences"><label>{t("Interface language")}
              <select aria-label={t("Interface language")}
          title={t("Interface language")} value={interfaceLanguage} onChange={event => {
            const next = event.currentTarget.value === "fr" ? "fr" : "en";
            changeLanguage(next);
            setInterfaceLanguage(next);
          }}>
          <option lang="en" value="en">English</option>
          <option lang="fr" value="fr">Français</option>
        </select>
            </label></div>
            <h3>{t("Detection languages")}</h3>
            <p className="helper-note">{t("Standard detection covers English, French, Spanish, and Arabic.")}</p>
            <EverydayDetectionSetup />
            <a className="settings-text-link" href="#settings-panel-developer" onClick={event => {
              event.preventDefault();
              setInferenceTab("profiles");
              setSettingsTab("developer");
              document.getElementById("settings-tab-developer")?.focus();
            }}>{t("Language-specific downloads")}</a>
          </SettingsPanel>
          <SettingsPanel id="developer" visible={settingsTab === "developer"}>
            <h2>{t("Developer mode")}</h2>
            <p className="helper-note">{t("Manage detection models, language downloads, and profiles. Leave this off for standard multilingual detection.")}</p>
            <div className="settings-preferences"><label>
              {t("Show advanced detection controls")}
              <input type="checkbox" role="switch" checked={developerMode} disabled={engineBusy || loading || detection.busy}
                onChange={event => {
                  const enabled = event.currentTarget.checked;
                  saveDeveloperMode(enabled);
                  setDeveloperMode(enabled);
                }} />
            </label></div>
            <RuntimeDiagnostics language={documentLanguage} categories={detectionEntities} developerMode={developerMode} />
            {developerMode && <>
              <DeveloperHelp />
              {inferenceSettings(showingSettings && !helpOpen && settingsTab === "developer")}
              <section className="settings-recovery">
                <h3>{t("Vault diagnostics")}</h3>
                <button className="secondary-button" disabled={!vaultStatus.unlocked || vaultBusy || loading}
                  onClick={() => void checkVaultIntegrity()}>{t("Verify Vault integrity")}</button>
                {vaultError && <div className="error" role="alert">{t(vaultError)}</div>}
                {settingsMessage && <p role="status">{t(settingsMessage)}</p>}
              </section>
            </>}
          </SettingsPanel>
          <SettingsPanel id="documents" visible={settingsTab === "documents"}>
            <h2>{t("Document preferences")}</h2>
            <div className="settings-preferences">
              <fieldset className="settings-file-sizes" disabled={loading || importing}>
                <legend>{t("Maximum file size")}</legend>
                <div>{[20, 50, 100].map(size => <label key={size}>
                  <input type="radio" name="import-file-size" checked={importLimitMb === size}
                    onChange={() => setImportLimitMb(size)} /> {size} {t("MB")}
                </label>)}</div>
              </fieldset>
              <label>{t("Completion sound")}<input type="checkbox" checked={soundEnabled} onChange={event => {
                setSoundEnabled(event.target.checked);
                setCompletionSoundEnabled(event.target.checked);
              }} /></label>
              <p className="helper-note">{t("Extracted text is limited to 500,000 UTF-8 bytes.")}</p>
            </div>
          </SettingsPanel>
          <SettingsPanel id="security" visible={settingsTab === "security"}>
            <h2>{t("Vault sign-in")}</h2>
            <form className="settings-form settings-sign-in" onSubmit={changeProtection}>
              <label><input type="radio" name="vault-protection" value="system" checked={vaultProtection === "system"} disabled={!vaultStatus.account_supported || vaultBusy || (vaultStatus.exists && !vaultStatus.unlocked)} onChange={() => setVaultProtection("system")} />{t("Windows Hello / macOS sign-in")}</label>
              <label><input type="radio" name="vault-protection" value="account" checked={vaultProtection === "account"} disabled={!vaultStatus.account_supported || vaultBusy || (vaultStatus.exists && !vaultStatus.unlocked)} onChange={() => setVaultProtection("account")} />{t("No extra Vault password")}</label>
              <label><input type="radio" name="vault-protection" value="passphrase" checked={vaultProtection === "passphrase"} disabled={vaultBusy || (vaultStatus.exists && !vaultStatus.unlocked)} onChange={() => setVaultProtection("passphrase")} />{t("Separate Vault passphrase")}</label>
              {vaultProtection === "passphrase" && vaultStatus.unlocked && <>
                <label>{t("New passphrase")}<input type="password" ref={protectionPasswordRef} autoComplete="new-password" required minLength={12} maxLength={1024} /></label>
                <label>{t("Confirm passphrase")}<input type="password" ref={protectionConfirmRef} autoComplete="new-password" required minLength={12} maxLength={1024} /></label>
              </>}
              {vaultStatus.exists && !vaultStatus.unlocked && <p>{t("Unlock the Vault before changing its password setting.")}</p>}
              {!vaultStatus.exists && <p>{t("Your choice will be used when you create the Vault.")}</p>}
              {vaultStatus.unlocked && <button className="primary" disabled={vaultBusy || loading}>{t("Apply Vault setting")}</button>}
            </form>
          </SettingsPanel>
          <SettingsPanel id="data" visible={settingsTab === "data"}>
            <h2>{t("Data management")}</h2>
            <div className="data-actions">
              <button className="secondary-button" disabled={loading} onClick={clearWorkspace}>{t("Clear workspace")}</button>
              <button className="secondary-button" disabled={!vaultStatus.unlocked || vaultBusy || loading} onClick={clearVault}>{t("Clear document history")}</button>
              <button type="button" className="danger-button" disabled={vaultBusy || loading || !vaultStatus.exists || (!vaultStatus.unlocked && !vaultStatus.account_supported)}
                onClick={() => resetDialogRef.current?.showModal()}>{t("Reset Vault")}</button>
            </div>
            {vaultStatus.exists && !vaultStatus.unlocked && !vaultStatus.account_supported &&
              <p>{t("Unlock this Vault before resetting it.")}</p>}
          </SettingsPanel>
          {settingsTab !== "developer" && vaultError && <div className="error" role="alert">{t(vaultError)}</div>}
          {settingsTab !== "developer" && settingsMessage && <p role="status">{t(settingsMessage)}</p>}
          </div>
        </section>;

  return (
    <EverydayDetectionContext.Provider value={detection}>
    <div className="app" aria-busy={loading}>
      <header className="sidebar">
        <div className="brand">
          <div className={`vault-mark vault-reactive ${workspaceView === "Vault" && vaultStatus.unlocked ? "is-open" : ""}`} aria-hidden="true">
            <div className="vault-door"><span className="vault-wheel"><i /><i /></span><span className="vault-handle" /></div>
          </div>
          <span>VEIL</span>
        </div>
        <nav aria-label={t("Main navigation")}>
          {workspaceView !== "Office" && ([{ name: "Anonymize", icon: "shield" }, { name: "Pseudonymize", icon: "database" },
            { name: "Vault", icon: "vault" }] as const).map(({ name, icon }) => (
            <button key={name} type="button" value={name} className={`nav-item ${!helpOpen && workspaceView === name ? "active" : ""}`}
              aria-current={!helpOpen && workspaceView === name ? "page" : undefined} onClick={navigatePersonal}>
              <Icon name={icon} />{t(name)}
            </button>
          ))}
          {workspaceView !== "Office" && <button type="button" value="Settings"
            className={`nav-item ${!helpOpen && workspaceView === "Settings" ? "active" : ""}`}
            aria-current={!helpOpen && workspaceView === "Settings" ? "page" : undefined} onClick={navigatePersonal}>
            <Icon name="settings" />{t("Settings")}
          </button>}
          <button type="button" className={`nav-item nav-office-tab ${!helpOpen && !officeInferenceOpen && workspaceView === "Office" ? "active" : ""}`}
            aria-current={!helpOpen && !officeInferenceOpen && workspaceView === "Office" ? "page" : undefined}
            onClick={() => {
              setHelpOpen(false);
              if (workspaceView === "Office") { setOfficeInferenceOpen(false); return; }
              personalView.current = workspaceView;
              setOfficeOpened(true);
              setWorkspaceView("Office");
            }}>
            <Icon name="office" />Office
          </button>
            {workspaceView !== "Office" && officeActivity && <small role="status">{t(officeActivity === "hosting" ? "Hosting" : "Connected")}</small>}
          <div className="nav-trailing">
            {workspaceView === "Office" && <>
              <span className="nav-office-return" ref={setOfficeReturnHost} />
              <button type="button" className={`nav-item ${officeInferenceOpen && !helpOpen ? "active" : ""}`}
                onClick={() => { setHelpOpen(false); setOfficeInferenceOpen(true); }}>
                <Icon name="settings" />{t("Settings")}
              </button>
            </>}
            <button type="button" className={`nav-item nav-help ${helpOpen ? "active" : ""}`}
              aria-current={helpOpen ? "page" : undefined} onClick={() => setHelpOpen(true)}>
              <Icon name="help" />{t("Help")}
            </button>
          </div>
        </nav>
        <span className={`app-mode-badge ${workspaceView === "Office" ? "app-mode-office" : "app-mode-personal"}`}
          aria-label={t("Current mode: {0}", workspaceView === "Office" ? "Office" : t("Personal"))}>
          <span aria-hidden="true" />{workspaceView === "Office" ? "Office" : t("Personal")}
        </span>
        <div className="sidebar-wave" aria-hidden="true" />
      </header>

      <main hidden={helpOpen} className={`workspace ${workspaceView === "Vault" && showVaultProjects ? "vault-workspace" : ""}`}>
        <div hidden={workspaceView !== "Office"}>
          {workspaceView === "Office" && <header className="intro office-intro">
            <span className="help-heading-icon" aria-hidden="true">
              <span className="help-heading-document office-heading-building"><Icon name="office" /></span>
              <span className="help-heading-question office-heading-team"><Icon name="users" /></span>
            </span>
            <h1>Veil Office</h1>
          </header>}
          <div hidden={officeInferenceOpen}>
            {officeOpened && <OfficePanel entities={categoryPreferences.selected} returnHost={officeReturnHost} onActivity={setOfficeActivity}
              visible={workspaceView === "Office" && !officeInferenceOpen && !helpOpen}
              onInferenceSetup={openInferenceSetup} onPersonal={() => {
              setOfficeInferenceOpen(false);
              setWorkspaceView(personalView.current);
            }} />}
          </div>
        </div>
        {workspaceView !== "Office" && <>
        <header className={documentView ? "intro document-intro" : "intro"} hidden={workspaceView === "Vault" && showVaultProjects}>
          <h1>{t(workspaceView)}</h1>
        </header>

        {vaultStatus.unlocked && workspaceView === "Settings" && (settingsTab === "detection" || settingsTab === "phrases" || settingsTab === "data") && <section className="project-toolbar" aria-label={t("Project")}>
          <label>{t("Project")}<select value={projectId} disabled={loading || vaultBusy || importing} onChange={(event) => selectProject(event.target.value)}>
            {projects.map((project) => <option key={project.id} value={project.id}>{project.name} · {t("History entries: {0} · Identities: {1}", project.documents, project.identities)}</option>)}
          </select></label>
          <p className="helper-note">{t("Mappings and documents are shared within this project. Other projects keep separate identities.")}</p>
        </section>}

        {workspaceView === "Vault" && <section className={showVaultProjects ? "vault-view" : "view-details"}>
          {!showVaultProjects ? <div className="vault-locked">
            <div ref={lockedSafeRef} className="vault-display" aria-hidden="true"><div className={`vault-mark ${vaultRevealing ? "is-open" : ""}`}><div className="vault-door"><span className="vault-wheel"><i /><i /></span><span className="vault-handle" /></div></div></div>
            {vaultError && <div className="error" role="alert">{t(vaultError)}</div>}
            <form className="vault-unlock" onSubmit={unlockVault}>
              <h3>{vaultStatus.exists ? t("Unlock your Vault") : t("Create your Vault")}</h3>
              {vaultPassphraseFields}
              <p>{vaultStatus.code_required ? t("Enter your Vault passphrase. You can change password protection in Settings after unlocking.") : vaultProtection === "passphrase" ? t("Keep this passphrase to reopen your encrypted Vault.") : vaultProtection === "system" ? t("Your computer will ask you to verify with Windows Hello or macOS sign-in. VEIL never receives your system password or biometric data.") : t("Protected by your signed-in account on this computer, with no separate Vault password.")}</p>
              <button className="primary" type="submit" disabled={vaultBusy}>{vaultRevealing ? t("Vault unlocked") : vaultBusy ? t("Opening Vault...") : vaultStatus.authentication_required || (!vaultStatus.exists && vaultProtection === "system") ? t("Verify with system sign-in") : vaultStatus.exists ? t("Unlock Vault") : t("Create Vault")}</button>
              {vaultRevealing && <span className="sr-only" role="status">{t("Vault unlocked. Opening projects.")}</span>}
            </form>
          </div> : <div className="vault-layout" ref={unlockedVaultRef}>
            <aside className="projects-panel" aria-label={t("Projects")}>
              <h2><Icon name="folder" />{t("Projects")}</h2>
              <p>{t("Keep identities and documents separate, with consistent mappings in each project.")}</p>
              <div className="vault-search"><Icon name="search" /><input type="search" aria-label={t("Search projects")} placeholder={t("Search projects…")} value={projectQuery} onChange={(event) => setProjectQuery(event.target.value)} /></div>
              <div className="project-list" aria-label={t("Choose a project")}>
                {projects.filter((project) => project.name.toLowerCase().includes(projectQuery.toLowerCase())).map((project) => <button type="button" key={project.id} className={`project-item ${project.id === projectId ? "selected" : ""}`} aria-current={project.id === projectId ? "true" : undefined} disabled={loading || vaultBusy || importing} onClick={() => selectProject(project.id)}>
                  <Icon name="folder" /><span><strong>{project.name}</strong><small>{t("History entries: {0} · Identities: {1}", project.documents, project.identities)}</small></span>{project.id === projectId && <Icon name="check" />}
                </button>)}
                {!projects.length && vaultContentsLoading && <p className="project-no-results" role="status">{t("Loading projects…")}</p>}
                {!projects.length && !vaultContentsLoading && vaultError && <button type="button" className="secondary-button" disabled={vaultBusy}
                  onClick={() => { setVaultError(""); void refreshVault(); }}>{t("Retry loading projects")}</button>}
                {!vaultContentsLoading && !vaultError && !projects.some((project) => project.name.toLowerCase().includes(projectQuery.toLowerCase())) && <p className="project-no-results">{t("No projects match your search.")}</p>}
              </div>
              <details className="project-create-disclosure" ref={projectCreateRef}>
                <summary><Icon name="plus" />{t("New project")}</summary>
                <form className="project-create" onSubmit={createProject}>
                  <input aria-label={t("New project name")} placeholder={t("New project name")} value={projectName} maxLength={80} onChange={(event) => setProjectName(event.target.value)} disabled={loading || vaultBusy} required />
                  <button className="primary" disabled={loading || vaultBusy || !projectName.trim()}>{t("Create project")}</button>
                </form>
              </details>
            </aside>
            <section className="vault-panel" aria-label={t("Vault for {0}", activeProjectName)}>
              <header className="vault-panel-header">
                <div className="vault-panel-title"><div className="vault-mark is-open" aria-hidden="true"><div className="vault-door"><span className="vault-wheel"><i /><i /></span><span className="vault-handle" /></div></div><h2 tabIndex={-1}>{t("Vault")}</h2></div>
                <div className="vault-project-controls">
                  <div className="vault-project-name">
                    <span className="vault-project-icon"><Icon name="folder" /></span>
                    <span><small>{t("Project")}</small><strong>{activeProjectName}</strong></span>
                  </div>
                  {projectId !== "default" && projects.some(project => project.id === projectId) && <>
                    <button type="button" className="secondary-button project-action" aria-label={t("Rename project")} disabled={loading || vaultBusy || importing}
                      onClick={openProjectRename}><Icon name="edit" />{t("Rename")}</button>
                    <button type="button" className="secondary-button project-action project-delete" aria-label={t("Delete project")} disabled={loading || vaultBusy || importing} onClick={() => {
                      setProjectDeleteError("");
                      if (projectDeleteNameRef.current) projectDeleteNameRef.current.value = "";
                      projectDeleteDialogRef.current?.showModal();
                    }}><Icon name="trash" />{t("Delete")}</button>
                  </>}
                </div>
                <button className="secondary-button vault-lock-button" disabled={vaultBusy} onClick={lockVault}><Icon name="vault" />{t("Lock Vault")}</button>
              </header>
              <div className="vault-tabs" role="tablist" aria-label={t("Project contents")} onKeyDown={(event) => {
                if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
                event.preventDefault();
                const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'));
                const index = tabs.indexOf(document.activeElement as HTMLButtonElement);
                const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
                tabs[next]?.focus(); tabs[next]?.click();
              }}>
                {([{ id: "identities", label: "Identities", icon: "users" }, { id: "history", label: "Document history", icon: "document" }, { id: "restore", label: "Restore from file", icon: "document" }, { id: "phrases", label: "Saved phrases", icon: "phrases" }] as const).map((tab) => <button type="button" key={tab.id} id={`vault-tab-${tab.id}`} role="tab" aria-selected={vaultTab === tab.id} aria-controls={`vault-panel-${tab.id}`} tabIndex={vaultTab === tab.id ? 0 : -1} onClick={() => { if (tab.id !== vaultTab && vaultTab === "restore") { void invalidateOutput(); setValidation(null); setRestorationPlan(null); } if (tab.id !== vaultTab) { setExpandedHistoryId(null); setHistoryBody(undefined); } setVaultTab(tab.id); setHistoryRestoration(null); setExportMessage(""); }}><Icon name={tab.icon} />{t(tab.label)}</button>)}
              </div>
              {vaultError && <div className="error" role="alert">{t(vaultError)}</div>}
              {vaultTab === "identities" && <div role="tabpanel" id="vault-panel-identities" aria-labelledby="vault-tab-identities" className="vault-tab-content">
                <h3>{t("Add identity")}</h3>
                <form className="identity-form" onSubmit={addIdentity}>
                  <label>{t("Name or identifying text")}<input ref={identityNameRef} placeholder="John Smith" required maxLength={1000} disabled={vaultBusy || loading} /></label>
                  <label>{t("Category")}<select value={identityCategory} onChange={(event) => setIdentityCategory(event.target.value)} disabled={vaultBusy || loading}>{documentCategories.map((category) => <option key={category.value} value={category.value}>{t(category.label)}</option>)}</select></label>
                  <button className="primary" type="submit" disabled={vaultBusy || loading}><Icon name="plus" />{t("Save identity")}</button>
                </form>
                <div className="vault-search"><Icon name="search" /><input type="search" aria-label={t("Search saved identities")} placeholder={t("Search by name or pseudonym…")} value={identityQuery} onChange={(event) => setIdentityQuery(event.target.value)} /></div>
                <div className="identity-table-wrap"><table className="identity-table">
                  <thead><tr><th scope="col">{t("Name or identifying text")}</th><th scope="col">{t("Category")}</th><th scope="col">{t("Pseudonym")}</th><th scope="col"><span className="sr-only">{t("Actions")}</span></th></tr></thead>
                  <tbody>{savedIdentities.filter((identity) => (identity.original + " " + identity.pseudonym).toLowerCase().includes(identityQuery.toLowerCase())).map((identity) => <tr key={identity.id}>
                    <td><strong>{identity.original}</strong></td><td>{t(documentCategories.find((category) => category.value === identity.entity_type)?.label ?? identity.entity_type)}</td><td><code>{identity.pseudonym}</code></td>
                    <td><div className="identity-actions"><button className="secondary-button" disabled={loading || vaultBusy || !text.trim()} onClick={() => applySavedIdentity(identity.id)}>{t("Find in document")}</button><button className="secondary-button mapping-delete icon-button" aria-label={t("Delete mapping for {0}", identity.original)} title={t("Delete mapping")} disabled={loading || vaultBusy} onClick={() => deleteMapping(identity)}><Icon name="trash" /></button></div></td>
                  </tr>)}</tbody>
                </table>
                {!savedIdentities.length && <div className="vault-empty"><Icon name="users" /><h3>{t("No identities saved yet")}</h3><p>{t("Add an identity above, or pseudonymize reviewed information to save it automatically.")}</p></div>}
                {savedIdentities.length > 0 && !savedIdentities.some((identity) => (identity.original + " " + identity.pseudonym).toLowerCase().includes(identityQuery.toLowerCase())) && <div className="vault-empty"><Icon name="search" /><h3>{t("No matching identities")}</h3><p>{t("Try another name or pseudonym.")}</p></div>}
                </div>
              </div>}
              {vaultTab === "history" && <div role="tabpanel" id="vault-panel-history" aria-labelledby="vault-tab-history" className="vault-tab-content">
                <div className="vault-heading"><h3>{t("Document history")}</h3>
                  <button className="secondary-button" disabled={vaultBusy || loading || !vaultRecords.length} onClick={clearVault}>{t("Clear history")}</button>
                </div>
                {exportMessage && <p role="status">{t(exportMessage)}</p>}
                <p>{t("{0} of {1} history slots used.", vaultRecords.length, 100)}</p>
                {vaultRecords.length > 0 && <label>{t("Search history by document number or reference")}
                  <input type="search" value={historyQuery} onChange={event => {
                    setHistoryQuery(event.currentTarget.value); setHistoryLimit(20);
                    setExpandedHistoryId(null); setHistoryBody(undefined); setHistoryRestoration(null);
                  }} />
                </label>}
                {vaultRecords.length === 0 ? <div className="vault-empty"><Icon name="document" /><h3>{t("No documents saved yet")}</h3>
                  <button className="secondary-button" onClick={() => setWorkspaceView("Pseudonymize")}>{t("Go to pseudonymization")}<Icon name="arrow" /></button>
                </div> : <div className="vault-record-list" key={projectId}>
                  {visibleHistory.slice(0, historyLimit).map(record => {
                    const number = record.position + 1;
                    const label = historyLabel(record);
                    const body = historyBody?.id === record.id && historyBody.project === projectId ? historyBody : undefined;
                    return <details className="vault-record" key={record.id} name="vault-history" onToggle={event => {
                      if (event.currentTarget.open) { setHistoryBody(undefined); setExpandedHistoryId(record.id); }
                      else {
                        setExpandedHistoryId(current => current === record.id ? null : current);
                        setHistoryRestoration(current => current?.id === record.id ? null : current);
                        setHistoryBody(current => current?.id === record.id ? undefined : current);
                      }
                    }}>
                      <summary><Icon name="document" /><strong>{label}</strong>
                        <span>{record.mode === "pseudonymize" ? t("Pseudonymized") : t("Anonymized")}</span>
                      </summary>
                      {expandedHistoryId === record.id && <div className="vault-record-content">
                        <div className="vault-record-preview" role="region" tabIndex={0}
                          aria-label={t("Processed text")} dir="auto">{body?.text ??
                            (body?.error ? <p role="alert">{t(body.error)}</p> : <p role="status">{t("Loading processed text…")}</p>)}</div>
                        <div className="vault-record-actions">
                          <button className="secondary-button" disabled={vaultBusy || loading} onClick={() => exportText(record, "txt", true)}>{t("Export TXT")}</button>
                          <button className="secondary-button" disabled={vaultBusy || loading} onClick={() => exportText(record, "pdf", true)}>{t("Export PDF")}</button>
                          <button className="secondary-button" disabled={vaultBusy || loading} onClick={() => exportText(record, "docx", true)}>{t("Export text-derived DOCX")}</button>
                          {record.mode === "pseudonymize" && <>
                            <button className="secondary-button" disabled={vaultBusy} onClick={() => setHistoryRestoration({ id: record.id, mode: "occurrences" })}>{t("View occurrences")}</button>
                            <button className="secondary-button" disabled={vaultBusy} onClick={() => setHistoryRestoration({ id: record.id, mode: "original" })}>{t("Restore original")}</button>
                          </>}
                          <button type="button" className="secondary-button mapping-delete" disabled={vaultBusy || loading}
                            aria-label={t("Delete document {0}", number)} onClick={() => void deleteHistoryDocument(record.id, label)}>
                            <Icon name="trash" />{t("Delete")}
                          </button>
                        </div>
                        {historyRestoration?.id === record.id && <HistoryRestoration key={historyRestoration.mode}
                          {...historyRestoration} projectId={projectId} close={() => setHistoryRestoration(null)} />}
                      </div>}
                    </details>;
                  })}
                  {!visibleHistory.length && <p role="status">{t("No matching history documents.")}</p>}
                  {visibleHistory.length > historyLimit && <button type="button" className="secondary-button"
                    onClick={() => setHistoryLimit(historyLimit + 20)}>{t("Show more")}</button>}
                </div>}
              </div>}
              {vaultTab === "restore" && <div role="tabpanel" id="vault-panel-restore" aria-labelledby="vault-tab-restore" className="vault-tab-content">
                <h3>{t("Restore from file")}</h3>
                <p>{t("Restoration uses history and mappings from {0}. Document-only aliases may require a matching history record.", activeProjectName)}</p>
                {restorationSearching && <p role="status">{t("Searching document history…")} <button type="button"
                  onClick={() => { void invalidateOutput(); setRestorationSearching(false); setExportMessage("Restoration search cancelled."); }}>
                  {t("Cancel search")}</button></p>}

                <div className="data-actions">
                  <button type="button" className="secondary-button" disabled={loading || vaultBusy}
                    onClick={() => void uploadDocument()}>{t(restoreInput && restoreInput === importedDocument ? "Replace file" : "Open file")}</button>
                  <button type="button" className="primary"
                    disabled={loading || vaultBusy || !restoreInput || restoreInput !== importedDocument || !text.trim()}
                    onClick={() => void inspectRestoration("mapping")}>{t("Preview project mappings")}</button>
                  <button type="button" className="secondary-button" disabled={loading || !restoreInput?.source_id}
                    onClick={() => void inspectRestoration("exact")}>{t("Find exact history matches")}</button>
                </div>
                {restoreInput && restoreInput === importedDocument && <p>{t("Imported format:")} {restoreInput.file_type.toUpperCase()}</p>}
                {importError && <p className="error" role="alert">{localizedImportError(importError)}</p>}
                {validation?.snapshot === reviewSnapshot && <p role={validation.success ? "status" : "alert"}>
                  {t(validation.message)}</p>}
                <p>{t("Exact restoration uses a matching history record to recover original wording as text. Current project mappings can restore a different spelling.")}</p>
                <p>{t("Project mappings cannot identify where a file came from. Compare each proposed original before applying it. Unrecognized brackets stay unchanged.")}</p>
                {activeRestoration?.mode === "exact" && !activeRestoration.historyId && (
                  activeRestoration.matches.length ? activeRestoration.matches.map(id =>
                    <button type="button" key={id} disabled={loading} onClick={() => void inspectRestoration("exact", id)}>
                      {t("Review {0}", vaultRecords.find(record => record.id === id) ? historyLabel(vaultRecords.find(record => record.id === id)!) : id.slice(0, 8))}
                    </button>) : <p role="status">{t("No exact history match. Use project mappings if available.")}</p>
                )}
                {activeRestoration && (activeRestoration.mode === "mapping" || activeRestoration.historyId) && <>
                  <p role="status">{t("{0} proposed occurrences. {1} unmatched generated tokens.", activeRestoration.occurrences.length, activeRestoration.unmatched)}</p>
                  <button type="button" disabled={loading} onClick={() => {
                    void invalidateOutput(); setRestoreSelected(new Set(activeRestoration.occurrences.map((_, index) => index)));
                  }}>{t("Select all")}</button>
                  <div style={{ maxHeight: "16rem", overflow: "auto" }}>
                    {activeRestoration.occurrences.slice(0, restoreLimit).map((item, index) => <div key={item.start}><label>
                      <input type="checkbox" disabled={loading} checked={restoreSelected.has(index)} onChange={event => {
                        void invalidateOutput();
                        const next = new Set(restoreSelected);
                        if (event.target.checked) next.add(index);
                        else next.delete(index);
                        setRestoreSelected(next);
                      }} /> <bdi>{item.text}</bdi> → <bdi>{item.replacement}</bdi> · {item.start + 1}
                    </label></div>)}
                  </div>
                  {restoreLimit < activeRestoration.occurrences.length && <button type="button" disabled={loading}
                    onClick={() => setRestoreLimit(restoreLimit + 100)}>{t("Show more")}</button>}
                  <button type="button" disabled={loading || !restoreSelected.size}
                    onClick={() => void restoreImportedDocument()}>{t("Preview selected restoration")}</button>
                </>}
                {currentPreview?.record.mode === "restore" && <>
                  <label>{t("Restored text")}<textarea readOnly rows={12} value={currentPreview.record.text} /></label>
                  <button type="button" className="secondary-button" disabled={loading}
                    onClick={() => { setExportMessage(""); exportDialogRef.current?.showModal(); }}>{t("Export restored copy")}</button>
                </>}
                {exportMessage && <p role="status">{t(exportMessage)}</p>}
              </div>}
              {vaultTab === "phrases" && <div role="tabpanel" id="vault-panel-phrases" aria-labelledby="vault-tab-phrases" className="vault-tab-content">
                <h3>{t("Saved phrases")}</h3><p>{t("Enter one identifying phrase per line to suggest it during detection in")} <strong>{activeProjectName}</strong>.</p>
                {phrasesEditor}
                {settingsMessage && <p role="status">{t(settingsMessage)}</p>}
              </div>}
            </section>
          </div>}

        </section>}
        {documentView && <div className="personal-document">
        <div className={`mode-indicator ${pseudonymizing ? "mode-indicator-pseudonym" : ""}`}>
          <Icon name={pseudonymizing ? "vault" : "shield"} />
          <div><p>{pseudonymizing
            ? t("Replace selected personal information and save a mapping in your Vault so you can restore the original text later.")
            : t("Replace selected personal information with placeholders.")}</p></div>
          {pseudonymizing && <div className="document-vault-control">
            {vaultStatus.unlocked ? <label>{t("Vault project")}<select value={projectId} disabled={loading || vaultBusy || importing}
              onChange={event => selectProject(event.target.value)}>
              {projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
            </select></label> : <button type="button" className="primary document-vault-unlock" disabled={vaultBusy}
              onClick={openVaultUnlock}><Icon name="vault" />{vaultBusy ? t("Unlocking Vault…") : vaultStatus.exists ? t("Unlock Vault") : t("Set up Vault")}</button>}
          </div>}
        </div>
        {pseudonymizing && vaultError && <div className="error document-vault-error" role="alert">{t(vaultError)}</div>}
        <section ref={dropRegionRef} aria-label={t("Document and detection settings")} className={`input-section ${dragging ? "drag-active" : ""}`} id="document">
          <div className="drop-instruction"><Icon name="upload" /><span>{dragging ? t("Drop your document here") : t("Drop a file here")}</span></div>
          <div className="input-methods" aria-label={t("Document input method")}>
            <button className={`input-method ${!importedDocument ? "selected" : ""}`} aria-pressed={!importedDocument} disabled={loading} onClick={() => {
              if (importedDocument && !window.confirm(t("Switch to pasted text? Original formatting export will be unavailable. Cancel to keep the imported file."))) return;
              void invalidateOutput(pseudonymizing);
              setImportedDocument(null);
              setImportError("");
              inputRef.current?.focus();
            }}><Icon name="document" />{t("Paste text")}</button>
            <button className={`input-method ${importedDocument ? "selected" : ""}`} aria-pressed={!!importedDocument} disabled={loading} onClick={() => void uploadDocument()}><Icon name="upload" />{importing ? t("Opening document…") : importedDocument ? t("Replace document") : t("Upload document")}</button>
            <span className="upload-help">{t("TXT, DOCX, PDF, CSV, XLSX, PPTX · Up to")} {importLimitMb} {t("MB")}</span>
            {developerMode && <button className="document-inference-link" type="button" disabled={loading || engineBusy}
              onClick={openInferenceSetup}>{t("Inference settings")}</button>}
          </div>
          {importedDocument && (
            <div className="file-summary">
              <div><strong>{importedDocument.file_name}</strong><span>{importedDocument.file_type.toUpperCase()}{importedDocument.pages !== null ? ` · ${importedDocument.pages} page(s)` : ""}</span></div>
              <button className="document-file-remove" type="button" disabled={loading} onClick={removeDocument}>{t("Remove file")}</button>
            </div>
          )}
          {pdfLayoutReason && <p className="document-warning" role="status">{t(pdfLayoutMessages[pdfLayoutReason] ?? pdfLayoutReason)}</p>}
          {importing && <p className="selection-hint" role="status">{t("Choose a document in the local file picker. Its text will be extracted on this device.")}</p>}
          {importError && <div className="error" role="alert">{localizedImportError(importError)}</div>}
          {importedDocument?.warnings.map((warning, index) => <div className="document-warning" role="status" key={index}>{t(warning)}</div>)}
          {documentInput}
          {correctionPanel}
          {!detecting && <EverydayDetectionSetup />}
          {detecting ? <DetectionStatus profile={developerMode ? activeProfile : undefined} /> :
            developerMode && activeProfile && <p className="detection-help">{engineReady ? t("Active profile") : t("Last checked profile")} · {activeProfile}</p>}
          {developerMode && engineReady && readiness.detail && <p className="detection-status" role="status">{t(readiness.detail)}</p>}
          {!detection.busy && !engineReady && statusRead.phase !== "detection" && <div role="status">
            <p>{t(developerMode ? statusRead.error || engineStatusText[statusRead.phase] : "Detection is temporarily unavailable.")} {t("Manual review is available.")}</p>
            {(statusRead.phase === "error" || statusRead.phase === "stale") && <button className="secondary-button"
              onClick={() => void engineStatus.refresh()}>{t("Retry engine status")}</button>}
          </div>}
          {manualError && !manualSelection && <p role="status">{t(manualError)}</p>}
          <div className="detect-toolbar">
            {documentLanguageControl}
            <details className="category-picker"><summary>{t("Data categories")}</summary>
              {categoryPicker()}
            </details>
            <button className="secondary-button" disabled={loading || analyzed || !text.trim() || textBytes > 500_000}
              onClick={() => {
                setAnalyzed(true);
                inputRef.current?.focus();
              }}>{t("Review manually")}</button>
            {pseudonymizing && vaultStatus.unlocked && <button className="secondary-button" type="button"
              disabled={loading || engineBusy || vaultBusy || !text.trim() || textBytes > 500_000 || !detectionEntities.length}
              onClick={() => void detectPII(true)}>{t("Find Vault matches only")}</button>}
            {pseudonymizing && vaultStatus.unlocked && <p className="detection-help">{t("Vault matching uses exact spelling and case in enabled categories. Review matches before processing.")}</p>}
            <button className="primary detect-button" onClick={() => void detectPII()} disabled={detectDisabled} aria-busy={detecting}>
              {detecting ? t("Detecting…") : t("Detect")}<Icon name="scope" />
            </button>

          </div>
          {detecting && <button className="secondary-button" disabled={cancellingDetection} onClick={cancelDetection}>
            {cancellingDetection ? t("Cancelling…") : t("Cancel detection")}
          </button>}
          {textBytes > 500_000 && <div className="error" role="alert">{t("Text exceeds 500,000 UTF-8 bytes. Split the document before detection.")}</div>}
          {detectionEntities.length === 0 && <div className="error" role="alert">{t("Select at least one sensitive data category.")}</div>}
          {error === "Detection cancelled." ? <p role="status">{t(error)}</p> :
            error && <div className="error" role="alert">{t("Detection failed:")} {t(error)}</div>}

        </section>

        <section className="results-panel" id="review" aria-labelledby="results-heading">
          {reviewList()}
          <button className="add-button" disabled={!analyzed || loading || editingId !== null} onClick={() => {
            setSelectionHint(true);
            inputRef.current?.focus();
          }}><Icon name="plus" />{t("Add missed information")}</button>
          {selectionHint && <p className="selection-hint" role="status">{t("Select the missed information in the document above, choose a category, then select Add information.")}</p>}
          {analyzed && manualSelection && !editingId && (
            <div className="manual-detection">
              <p>{t("Selected text:")} <strong>{manualSelection.text}</strong></p>
              <label>{t("Category")} <select value={manualCategory} disabled={loading} onChange={(event) => { setManualCategory(event.target.value); setManualError(""); }}>{documentCategories.map((category) => <option key={category.value} value={category.value}>{t(category.label)}</option>)}<option value="custom">{t("Custom category code")}</option></select></label>
              {manualCategory === "custom" && <label>{t("Custom code")} <input value={customManualCategory} maxLength={39} onChange={event => setCustomManualCategory(event.target.value)} /></label>}
              <button className="primary" onClick={addManualDetection} disabled={loading}>{t("Add information")}<Icon name="plus" /></button>
              {manualError && <div className="error" role="alert">{t(manualError)}</div>}
            </div>
          )}
          {analyzed && <div className="continue-actions">
            <div className="processing-options">
              <button className="primary continue-button" onClick={() => void validateAcceptedDetections(confirmedIdentityLinks.length === 0 && hasEligible)}
                disabled={processingDisabled} aria-describedby={includesPending ? "process-pending-note" : undefined}>{!importing && loading ? t("Processing…") : !hasEligible ? t("Preview unchanged text") : t(workspaceView)}</button>
              {includesPending && acceptedCount > 0 &&
                <button className="secondary-button" disabled={processingDisabled}
                  onClick={() => void validateAcceptedDetections(false)}>{t("Process accepted only")}</button>}
            </div>
            {includesPending && <p id="process-pending-note" className="helper-note">{t("The primary action includes eligible suggestions that are still pending.")}</p>}
          </div>}
          {validation?.snapshot === reviewSnapshot && <div className={validation.success ? "validation-success" : "error"} role={validation.success ? "status" : "alert"}>{t(validation.message)}</div>}
        </section>
          <div className="embedded-document" hidden={!currentPreview && !inspectOccurrence && !resultNeedsRefresh}>
          <DocumentWorkspace key={workspaceView} pseudonymizing={pseudonymizing} ref={documentWorkspace} text={text} items={currentPreview?.record.mode === "restore" ? [] : detections} output={currentPreview?.record}
            stale={resultNeedsRefresh || (!!processed && !currentPreview)} busy={loading}
            correcting={!!editingDetection} pending={unresolvedCount}
            categories={documentCategories} onDecision={updateReviewStatus} onCategory={updateDetectionCategory}
            onSavePseudonym={saveWorkspacePseudonym} onText={updateText}
            selection={manualSelection} selectionError={manualError}
            onSelection={setWorkspaceSelection} onAdd={addWorkspaceSelection}
            onHideSource={() => { cancelEdit(); setManualError(""); setReviewQuery(""); }}
            occurrenceActions={occurrenceActions} correction={null}
            toolbar={<>
              {currentPreview && <button type="button" className="secondary-button" disabled={loading}
                onClick={() => { setExportMessage(""); exportDialogRef.current?.showModal(); }}>{t("Export")}</button>}
            </>}
            sourceStatus={null}
            actionStatus={<>
              {!!exportMessage && <p className="document-action-status" role="status">{t(exportMessage)}</p>}
            </>}
            resultOnlyStatus={(error || importError || (workspaceNotice && !workspaceNotice.success)) &&
              <p className="document-action-status" role="alert">{t("The document action could not finish. Check Original for details.")}</p>}
            resultStatus={!!currentPreview?.record.verification && (currentPreview.record.verification.exact > 0
              || currentPreview.record.verification.token_matches > 0 || currentPreview.record.verification.variant_advisory
              || currentPreview.record.verification.limited) && <details className="document-result-warning">
              <summary>{t("Check for remaining sensitive information")}{currentPreview?.record.verification?.exact
                ? t(" · {0} known-value matches", currentPreview.record.verification.exact) : ""}</summary>
              {verificationDetails}
            </details>}
          />
          {hasOriginalPdf && importedDocument?.source_id && currentPreview && (
            <PdfResultPreview key={currentPreview.record.id}
              sourceId={importedDocument.source_id} recordId={currentPreview.record.id} />
          )}
          </div>
        </div>}
        </>}
        <div hidden={!showingSettings}>{settingsContent}</div>
      </main>
      {helpOpen && <main className="workspace">
        <section className="view-details help-view"><HelpPanel officeMode={workspaceView === "Office"} developerMode={developerMode} /></section>
      </main>}
      <dialog ref={projectRenameDialogRef} className="vault-prompt" aria-labelledby="project-rename-title" onCancel={(event) => { if (vaultBusy) event.preventDefault(); }}>
        <form onSubmit={renameProject}>
          <h2 id="project-rename-title">{t("Rename project")}</h2>
          <label>{t("Project name")}<input ref={projectRenameNameRef} maxLength={80} autoComplete="off" required disabled={vaultBusy} /></label>
          {projectRenameError && <p className="error" role="alert">{t(projectRenameError)}</p>}
          <div className="data-actions">
            <button type="button" className="secondary-button" disabled={vaultBusy} onClick={() => projectRenameDialogRef.current?.close()}>{t("Cancel")}</button>
            <button type="submit" className="primary" disabled={vaultBusy}>{t("Save name")}</button>
          </div>
        </form>
      </dialog>

      <dialog ref={projectDeleteDialogRef} className="vault-prompt" aria-labelledby="project-delete-title" aria-describedby="project-delete-description" onCancel={(event) => { if (vaultBusy) event.preventDefault(); }}>
        <form onSubmit={deleteProject}>
          <h2 id="project-delete-title">{t("Delete")} {activeProjectName}?</h2>
          <p id="project-delete-description">{t("This permanently removes this project's mappings, saved documents, originals, and detection phrases. You may permanently lose the ability to re-identify its exported pseudonymized documents.")}</p>
          <label>{t("Type")} <strong>{activeProjectName}</strong> {t("to confirm")}<input ref={projectDeleteNameRef} aria-label={t("Project name to confirm deletion")} autoComplete="off" required disabled={vaultBusy} /></label>
          {projectDeleteError && <p className="error" role="alert">{t(projectDeleteError)}</p>}
          <div className="data-actions"><button type="button" className="secondary-button" disabled={vaultBusy} onClick={() => projectDeleteDialogRef.current?.close()}>{t("Cancel")}</button><button className="danger-button" disabled={vaultBusy}>{t("Delete project")}</button></div>
        </form>
      </dialog>
      <dialog ref={exportDialogRef} className="vault-prompt" aria-labelledby="export-document-title"
        onCancel={() => setExportMessage(exportOutcomes.cancelled)}
        onClose={event => { event.currentTarget.querySelector("form")?.reset(); setExportChoice("txt"); }}>
        <form onSubmit={saveDocument}>
          <h2 id="export-document-title">{t("Export document")}</h2>
          <label className="export-format">{t("Format")}
            <select name="format" value={exportChoice} onChange={event => setExportChoice(event.target.value)}>
              <option value="txt">{t("Plain text (.txt)")}</option>
              <option value="pdf">{t("PDF from reviewed text (.pdf)")}</option>
              <option value="docx">{t("Word from reviewed text (.docx)")}</option>
              {hasOriginalPdf && <option value="original-pdf">{t("PDF with original layout (.pdf)")}</option>}
              {hasOriginalDocx && <option value="original-docx">{t("Word with original formatting (.docx)")}</option>}
              {canExportOriginalData && originalDataFormat && <option value={originalDataFormat}>{originalDataFormat.toUpperCase()} (.{originalDataFormat})</option>}
            </select>
          </label>
          {importedDocument?.file_type === "pdf" && (pdfEditUnsupported || pdfTooManyEdits) &&
            <p role="status">{t("The PDF layout exporter cannot place these replacements. Choose a fresh PDF or Word copy.")}</p>}
          {pdfLayoutReason && <p role="status">{t(pdfLayoutMessages[pdfLayoutReason] ?? pdfLayoutReason)}</p>}
          <p role="status">{t(exportScope[exportChoice])}</p>
          {currentPreview && <details><summary>{t("Processed text")}</summary>
            <textarea readOnly rows={5} dir="auto" aria-label={t("Processed text")} value={currentPreview.record.text} />
          </details>}
          <label><input type="checkbox" name="open-after-save" /> {t("Open the saved copy in my default app")}</label>
          <div className="vault-prompt-actions">
            <button type="button" className="secondary-button" onClick={() => { setExportMessage(exportOutcomes.cancelled); exportDialogRef.current?.close(); }}>{t("Cancel")}</button>
            <button type="submit" className="primary" disabled={loading || !currentPreview}>{t("Save")}</button>
          </div>
        </form>
      </dialog>
      <dialog ref={vaultPromptRef} className="vault-prompt" aria-labelledby="vault-prompt-title"
        onCancel={event => { if (vaultBusy) event.preventDefault(); }}
        onClose={event => { event.currentTarget.querySelector("form")?.reset(); setVaultError(""); }}>
        <form onSubmit={unlockVault}>
          <div className="vault-prompt-icon"><Icon name="vault" /></div>
          <h2 id="vault-prompt-title">{vaultStatus.exists ? t("Unlock Vault") : t("Create Vault")}</h2>
          {vaultPassphraseFields}
          {vaultError && <p className="error" role="alert">{t(vaultError)}</p>}
          <div className="vault-prompt-actions">
            <button type="button" className="secondary-button" disabled={vaultBusy} onClick={() => vaultPromptRef.current?.close()}>{t("Cancel")}</button>
            <button type="submit" className="primary" disabled={vaultBusy}>{vaultBusy ? t("Opening Vault…") : vaultStatus.exists ? t("Unlock Vault") : t("Create Vault")}</button>
          </div>
        </form>
      </dialog>
      <dialog ref={resetDialogRef} className="reset-dialog" aria-labelledby="reset-title" onCancel={event => { if (vaultBusy) event.preventDefault(); }}
        onClose={event => { event.currentTarget.querySelector("form")?.reset(); setResetError(""); }}>
        <form onSubmit={resetVault}>
          <h2 id="reset-title">{t("Reset entire Vault?")}</h2>
          <p className="reset-warning">{t(vaultStatus.unlocked
            ? "This clears identities, mappings, rules and document history from the active Vault. You may lose the ability to restore pseudonymized documents."
            : "This replaces the active Vault with an empty Vault. Previous encrypted files may remain on disk, but Veil will stop using them.")}</p>
          <p>{t("Exported files and backups are separate and will remain on your computer.")}</p>
          {!vaultStatus.unlocked && vaultStatus.account_supported && <p>{t("A locked Vault is replaced with an empty Vault protected by your current signed-in account.")}</p>}
          <label>{t("Type RESET VAULT to confirm")}<input ref={resetConfirmationRef} required pattern="RESET VAULT" autoComplete="off" /></label>
          {resetError && <p className="error" role="alert">{t(resetError)}</p>}
          <div className="data-actions"><button type="button" className="secondary-button" disabled={vaultBusy} onClick={() => { resetDialogRef.current?.close(); if (resetConfirmationRef.current) resetConfirmationRef.current.value = ""; setResetError(""); }}>{t("Cancel")}</button><button className="danger-button" disabled={vaultBusy}>{vaultBusy ? t("Resetting...") : t("Permanently reset Vault")}</button></div>
        </form>
      </dialog>
    </div>
    </EverydayDetectionContext.Provider>
  );
}

export default App;
