import { useMemo, useEffect, useEffectEvent, useLayoutEffect, useRef, useState, type MouseEvent } from "react";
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
import { HelpPanel } from "./HelpPanel";
import { Icon } from "./Icon";
import { engineStatus, engineStatusText, useEngineStatus } from "./useEngineStatus";
import { SettingsPanel, SettingsTabs } from "./SettingsTabs";
import { rebaseDetections, type SourceEdit } from "./rebaseDetections";
import { applyReviewDecision, groupDetections, manualScalarSelection, matchKey, prepareProcessing } from "./reviewActions";
import { prepareCompletionClick } from "./completionSound";
import { DocumentMenu, DocumentWorkspace, type DocumentWorkspaceHandle } from "./DocumentWorkspace";
import type { Replacement } from "./documentProjection";

const settingsTabs = [
  { id: "detection", label: "Detection Categories" },
  { id: "phrases", label: "Saved phrases" },
  { id: "inference", label: "Inference" },
  { id: "documents", label: "Documents" },
  { id: "security", label: "Vault & Security" },
  { id: "data", label: "Data Management" },
] as const;

const inferenceTabs = [
  { id: "profiles", label: "Profiles" },
  { id: "models", label: "Model Library" },
] as const;

type VaultStatus = { exists: boolean; unlocked: boolean; account_supported: boolean; authentication_required: boolean; code_required: boolean; needs_migration: boolean };
type Project = { id: string; name: string; documents: number; identities: number };
type DetectionRule = { phrase: string; entity_type: string };
type SavedIdentity = { id: string; entity_type: string; original: string; pseudonym: string };
type Verification = { exact: number; token_matches: number; variant_advisory: boolean; limited: boolean; offsets_utf8: number[] };
type ProcessedRecord = { id: string; mode: string; text: string; count: number; verification?: Verification };
type ProcessedPreview = ProcessedRecord & { replacements: Replacement[] };
type Detection = {
  entity_type: string;
  text: string;
  start: number;
  end: number;
  confidence: number;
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
};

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

function CategoryPicker({ selected, custom, toggle, toggleGroup, setAll, disabled, showTotal }: {
  selected: string[];
  custom?: { value: string; label: string }[];
  toggle: (value: string) => void;
  toggleGroup: (values: string[]) => void;
  setAll: (enabled: boolean) => void;
  disabled: boolean;
  showTotal: boolean;
}) {
  const total = PRIVACY_CATEGORIES.length + (custom?.length ?? 0);
  function checkbox(category: { value: string; label: string }) {
    return <label key={category.value} className="privacy-category">
      <input type="checkbox" disabled={disabled} checked={selected.includes(category.value)}
        onChange={() => toggle(category.value)} />
      <span>{category.label}</span>
    </label>;
  }

  function count(codes: string[]) {
    return `${codes.filter(code => selected.includes(code)).length} of ${codes.length} selected`;
  }

  function controls(label: string, codes: string[]) {
    const all = codes.every(code => selected.includes(code));
    return <button type="button" className="secondary-button category-group-toggle" disabled={disabled}
      onClick={() => toggleGroup(codes)} aria-label={`${all ? "Clear" : "Select"} all ${label}`}>
      {all ? "Clear all" : "Select all"}
    </button>;
  }

  function groupRow(label: string, entries: { value: string; label: string }[]) {
    const codes = entries.map(item => item.value);
    return <details className="taxonomy-group" key={label}>
      <summary><strong>{label}</strong><span> · {count(codes)}</span></summary>
      {codes.length > 1 && <header>{controls(label, codes)}</header>}
      {label === "Indirect identifiers" && <p className="helper-note taxonomy-note">Distinctive details, such as a rare job title, that could identify someone.</p>}
      <div className="taxonomy-choices">{entries.map(checkbox)}</div>
    </details>;
  }

  return <div className="taxonomy-groups">
    <div className="category-actions">
      <span role="status" className={showTotal ? undefined : "sr-only"}>{selected.length} of {total} enabled</span>
      <button type="button" className="secondary-button" disabled={disabled || selected.length === total}
        onClick={() => setAll(true)}>Select all</button>
      <button type="button" className="secondary-button" disabled={disabled || selected.length === 0}
        onClick={() => setAll(false)}>Clear all</button>
    </div>
    {categoryGroups.map(group => groupRow(group, PRIVACY_CATEGORIES.filter(category => category.group === group)))}
    {!!custom?.length && groupRow("Custom categories", custom)}
  </div>;
}

function rangesOverlap(
  first: { start: number; end: number },
  second: { start: number; end: number }
) {
  return first.start < second.end && first.end > second.start;
}

function App() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState("default");
  const [projectQuery, setProjectQuery] = useState("");
  const [vaultTab, setVaultTab] = useState<"identities" | "history" | "phrases">("identities");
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
  const vaultPromptRef = useRef<HTMLDialogElement>(null);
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
  const vaultPasswordRef = useRef<HTMLInputElement>(null);
  const vaultConfirmRef = useRef<HTMLInputElement>(null);
  const identityNameRef = useRef<HTMLInputElement>(null);
  const [processed, setProcessed] = useState<{
    record: ProcessedPreview; snapshot: string; mode: string; revision: number;
  } | null>(null);
  const [vaultRecords, setVaultRecords] = useState<ProcessedRecord[]>([]);
  const [latestProcessedId, setLatestProcessedId] = useState("");
  const [vaultError, setVaultError] = useState("");
  const [historyRestoration, setHistoryRestoration] = useState<{ id: string; mode: "occurrences" | "original" } | null>(null);
  const [exportMessage, setExportMessage] = useState("");


  const [workspaceView, updateWorkspaceView] = useState("Anonymize");
  const [helpOpen, setHelpOpen] = useState(false);
  const [officeInferenceOpen, setOfficeInferenceOpen] = useState(false);
  const personalView = useRef("Anonymize");
  const [officeNotice, setOfficeNotice] = useState("");
  useEffect(() => {
    // A WebView reload can happen while the native Office session is still active.
    let current = true;
    void invoke<{ mode: string }>("office_action", { action: { action: "status" } }).then(
      ({ mode }) => { if (current && mode !== "personal") updateWorkspaceView("Office"); },
      () => { /* Personal mode works independently of Office storage. */ },
    );
    return () => { current = false; };
  }, []);
  function setWorkspaceView(view: string) {
    if (view !== workspaceView) setHistoryRestoration(null);
    setHelpOpen(false);
    updateWorkspaceView(view);
  }
  const [settingsTab, setSettingsTab] = useState<(typeof settingsTabs)[number]["id"]>("detection");
  const [inferenceTab, setInferenceTab] = useState<(typeof inferenceTabs)[number]["id"]>("profiles");
  const [engineBusy, setEngineBusy] = useState(false);
  const [detecting, setDetecting] = useState(false);
  const [cancellingDetection, setCancellingDetection] = useState(false);
  const statusRead = useEngineStatus();
  const engineSnapshot = statusRead.snapshot;
  const activeProfile = engineSnapshot?.profiles.find(profile => profile.id === engineSnapshot.active_profile)?.name ?? "";
  const engineReady = statusRead.phase === "ready";
  const readiness = inferenceReadiness(engineSnapshot, documentLanguage);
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
  const [reviewNotice, setReviewNotice] = useState("");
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

  const identityContext = JSON.stringify([text, workspaceView, projectId, documentLanguage, activeProfile]);
  const currentIdentityReview = identityReview?.rows === detections
    && identityReview.context === identityContext ? identityReview : null;
  const confirmedIdentityLinks = currentIdentityReview?.confirmed ?? [];
  function snapshotFor(rows: ReviewedDetection[], links: string[]) {
    return JSON.stringify([identityContext, rows, links]);
  }
  const reviewSnapshot = snapshotFor(detections, confirmedIdentityLinks);
  const currentPreview = processed?.snapshot === reviewSnapshot && processed.mode === workspaceView ? processed : null;
  const unresolvedCount = detections.filter(item => item.status === "pending").length;
  const rejectedCount = detections.filter(item => item.status === "rejected").length;
  const acceptedCount = detections.filter(item => item.status === "accepted").length;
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
          invoke<ProcessedRecord[]>("list_vault_records", { projectId: scopeId }),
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
    setSavedIdentities([]); setVaultRecords([]); setSavedRules([]); setRulesDraft(null);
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

  async function unlockVault(event: React.FormEvent) {
    event.preventDefault();
    const password = vaultPasswordRef.current?.value ?? "";
    const confirmation = vaultConfirmRef.current?.value ?? "";
    const needsCode = vaultStatus.code_required || (!vaultStatus.exists && (vaultProtection === "passphrase" || !vaultStatus.account_supported));
    if (needsCode && !vaultStatus.exists && password !== confirmation) {
      setVaultError("The passphrases do not match.");
      return;
    }
    setVaultBusy(true);
    setVaultError("");
    try {
      await invoke("unlock_vault", { password: needsCode ? password : "", create: !vaultStatus.exists, useAccount: vaultStatus.exists ? !vaultStatus.code_required : vaultProtection !== "passphrase" && vaultStatus.account_supported, requireAuthentication: vaultProtection === "system" });
      if (vaultPasswordRef.current) vaultPasswordRef.current.value = "";
      if (vaultConfirmRef.current) vaultConfirmRef.current.value = "";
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
      if (vaultPasswordRef.current) vaultPasswordRef.current.value = "";
      if (vaultConfirmRef.current) vaultConfirmRef.current.value = "";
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
      setSavedIdentities([]);
      setVaultRecords([]);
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
    if (!window.confirm(`Delete the saved mapping for “${identity.original}” (${identity.pseudonym}) from this project? This may permanently prevent re-identification of exported documents using this mapping. Saved originals in document history can still be restored. Processing this identity again will create a new token.`)) return;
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
      const additions = found.filter((hit) => !detections.some((item) =>
        item.status !== "rejected" && rangesOverlap(hit, item)));
      setDetections((current) => [...current, ...additions.map((item) => ({
        ...item, status: "pending" as ReviewStatus, confidence: null,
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
      invalidateDetectionReview();
      setSettingsMessage("Custom phrases saved.");
    } catch (error) { setVaultError(String(error)); }
    finally { setVaultBusy(false); }
  }

  function clearWorkspace() {
    if (!window.confirm("Clear the current document, review decisions, and preview? Saved Vault data will be kept.")) return;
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
      await invoke("reset_vault", { confirmation });
      setProjectId("default");
      ++vaultLoadRef.current;
      setVaultRecords([]); setSavedIdentities([]); setSavedRules([]);
      setRulesDraft(null);
      if (identityNameRef.current) identityNameRef.current.value = "";
      setExportMessage("");
      setProcessed(null); setHistoryRestoration(null); setIdentityQuery("");
      setSettingsMessage("Vault reset. Saved identities, mappings, rules, and history were cleared.");
      await refreshVault("default");
      resetDialogRef.current?.close();
      if (resetConfirmationRef.current) resetConfirmationRef.current.value = "";
    } catch (error) { setResetError(String(error)); }
    finally { setVaultBusy(false); }
  }

  function acknowledgeOutput(record: ProcessedRecord) {
    const report = record.verification;
    if (!record.count) return window.confirm("No entities were selected. Save this unchanged text?");
    if (report && (report.exact || report.token_matches || report.variant_advisory || report.limited)) {
      return window.confirm("Review the known-value findings in the preview. Continue saving this output?");
    }
    return true;
  }

  async function exportText(record: ProcessedRecord, format = "txt", history = false) {
    if (loading || (!history && (currentPreview?.record.id !== record.id || !acknowledgeOutput(record)))) return;
    setLoading(true);
    setExportMessage("");
    const epoch = outputEpoch.current;
    try {
      const saved = await invoke<boolean>("export_processed_text", {
        recordId: record.id, format, historyProject: history ? projectId : null, acknowledgeResidual: true,
      });
      if (epoch === outputEpoch.current) setExportMessage(saved ? `${format.toUpperCase()} file saved.` : "");
    } catch (error) {
      if (epoch === outputEpoch.current) setExportMessage(String(error));
    } finally {
      setLoading(false);
    }
  }

  async function exportDocx() {
    if (!currentPreview || !importedDocument?.source_id || loading || !acknowledgeOutput(currentPreview.record)) return;
    setLoading(true);
    setExportMessage("");
    try {
      const saved = await invoke<boolean>("export_processed_docx", {
        sourceId: importedDocument.source_id, recordId: currentPreview.record.id, acknowledgeResidual: true,
      });
      setExportMessage(saved ? "Formatting-preserving Word document saved." : "");
    } catch (error) {
      setExportMessage(String(error));
    } finally {
      setLoading(false);
    }
  }

  async function clearVault() {
    if (!window.confirm("Clear document history for this project? Document restoration will no longer be available. Your saved identities and pseudonyms will be kept.")) return;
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



  const filteredDetections = useMemo(() => detections.filter(item =>
    (reviewFilter === "all" || item.status === reviewFilter)
    && (reviewCategory === "all" || item.entity_type === reviewCategory)
    && item.text.toLowerCase().includes(reviewQuery.trim().toLowerCase())
  ), [detections, reviewFilter, reviewCategory, reviewQuery]);
  const reviewGroups = useMemo(() => groupDetections(filteredDetections), [filteredDetections]);
  const visibleDetections = reviewGroups.map(group => group.find(item => item.id === activeOccurrences[matchKey(group[0])]) ?? group[0]);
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
    if (pseudonymizing) {
      if (editingId === null) documentWorkspace.current?.reveal(item.id);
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
    if (pseudonymizing) {
      documentWorkspace.current?.reveal(item.id, true);
      return;
    }
    const input = inputRef.current;
    if (input) {
      input.focus();
      // Convert code-point offsets back to the textarea's UTF-16 offsets.
      const chars = Array.from(text);
      input.setSelectionRange(chars.slice(0, item.start).join("").length, chars.slice(0, item.end).join("").length);
      input.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  function invalidateDetectionReview() {
    documentWorkspace.current?.resetContext();
    if (pseudonymizing && processed) void invalidateOutput(true);
    setDetections([]); setAnalyzed(false); setProcessed(null); setValidation(null);
    setSuppressed([]); setEditingId(null); setManualSelection(null);
    setError(""); setReviewError(""); setReviewNotice(""); setDocumentEdited(false);
    setReviewPage(0); setReviewCategory("all"); setManualCategory("PERSON");
    setIdentityReview(null);
  }

  function toggleCategoryGroup(values: string[]) {
    if (loading) return;
    invalidateDetectionReview();
    setCategoryPreferences(current => toggleCategorySelection(current, values));
  }

  function changeAllCategories(enabled: boolean) {
    if (loading) return;
    invalidateDetectionReview();
    setCategoryPreferences(setAllCategories(enabled));
  }

  function updateText(value: string, edit?: SourceEdit) {
    if (value === text) return;
    if (!pseudonymizing || processed) void invalidateOutput(pseudonymizing);
    if (importedDocument && !pseudonymizing) {
      setDetections([]);
      setAnalyzed(false);
      setDocumentEdited(false);
    } else {
      setDetections(current => rebaseDetections(text, value, current, { edit, requireIndividualReview: pseudonymizing }).map((item, index) => {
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
    setSuppressed([]);
    setEditingId(null);
    setSelectionHint(false);
    setError("");
    setValidation(null);
    setReviewError(""); setReviewNotice("");
    setManualError("");
    setManualSelection(null);
  }

  function replaceDocumentText(value: string) {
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
      const document = droppedPath ? await invoke<ParsedDocument>("parse_dropped_document", { path: droppedPath, maxFileMb: importLimitMb }) : await invoke<ParsedDocument | null>("parse_document", { maxFileMb: importLimitMb });
      // Cancellation and failures preserve the current text and review decisions.
      if (document) {
        replaceDocumentText(document.text);
        setImportedDocument(document);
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
        const stop = await getCurrentWebview().onDragDropEvent((event) => onNativeDrop(event.payload, scale));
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
    if (pseudonymizing) documentWorkspace.current?.reveal();
    else inputRef.current?.focus();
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
    setReviewNotice(
      String(result.changed) + " item(s) " + (status === "pending" ? "reset for review" : status) + "."
      + (result.added ? " Found " + result.added + " additional occurrence(s) for individual review." : "")
      + (result.skipped ? " " + result.skipped + " item(s) need correction or overlap another detection." : "")
    );
  }

  function updateReviewStatus(id: string, status: ReviewStatus) {
    applyDecision([id], status);
  }

  async function detectPII() {
    if (loading || engineBusy || !engineReady || !readiness.available || vaultBusy || !text.trim() || textBytes > 500_000 || detectionEntities.length === 0) {
      return;
    }

    const playCompletion = prepareCompletionClick();
    void invalidateOutput(pseudonymizing);
    const epoch = outputEpoch.current;
    engineStatus.invalidate("detection");
    setLoading(true);
    setDetecting(true);
    documentWorkspace.current?.resetContext();
    setCancellingDetection(false);
    setError("");
    setValidation(null);
    setReviewError(""); setReviewNotice("");
    setManualError("");
    setManualSelection(null);
    setDetections([]);
    setIdentityReview(null);
    setSuppressed([]);
    setAnalyzed(false);
    setReviewPage(0);
    setEditingId(null);
    setSelectionHint(false);

    try {
      const response = await invoke<DetectionResponse>("detect_with_rules", { projectId,
        sourceId: importedDocument?.source_id,
        text,
        entities: detectionEntities,
        options: {
          language: documentLanguage,
        },
      });

      if (epoch !== outputEpoch.current) return;
      setDetections(
        response.detections.map((item, index) => ({
          ...item,
          id: `detection-${index}`,
          status: "pending",
        }))
      );

      setSuppressed(response.suppressed ?? []);
      setAnalyzed(true);
      setDocumentEdited(false);
      if (pseudonymizing && response.detections.length) documentWorkspace.current?.review();
      playCompletion();
    } catch (err) {
      if (epoch === outputEpoch.current) setError(String(err));
      else if (String(err).includes("cancelled")) setError("Detection cancelled.");
    } finally {
      setLoading(false);
      setDetecting(false);
      setCancellingDetection(false);
      void engineStatus.refresh();
    }
  }


  function cancelDetection() {
    void invalidateOutput(pseudonymizing);
    setCancellingDetection(true);
    void invoke("cancel_detection").catch(error => { setError(String(error)); setCancellingDetection(false); });
  }

  function openInferenceSetup() {
    setInferenceTab("profiles");
    if (workspaceView === "Office") {
      setOfficeInferenceOpen(true);
      return;
    }
    setSettingsTab("inference");
    setWorkspaceView("Settings");
  }

  function inferenceSettings(visible: boolean) {
    return <>
      <SettingsTabs name="Inference" tabs={inferenceTabs} active={inferenceTab} onChange={setInferenceTab} nested />
      <EnginePanel view={inferenceTab === "models" ? "Model Library" : "Profiles"}
        visible={visible} busy={engineBusy || loading || !engineReady} onBusy={setEngineBusy}
        onProfileChanged={invalidateDetectionReview} onShowModels={() => setInferenceTab("models")} statusRead={statusRead} />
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
    if (Array.from(value).length > 64 || /[\p{Cc}\u2028\u2029]/u.test(value)) {
      return "Enter a pseudonym of up to 64 characters on one line.";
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
        return { ...item, pseudonym: previous.get(item.start) };
      }
      return item;
    });
    if (editingPreview && value) return processReview(rows, currentIdentityReview, currentPreview.revision);
    if (processed) void invalidateOutput(true);
    setDetections(rows);
    if (currentIdentityReview) setIdentityReview({ ...currentIdentityReview, rows });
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
      const snapshot = snapshotFor(rows, confirmed);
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
      setDetections(rows);
      if (linkReview) setIdentityReview({ ...linkReview, rows });
      setProcessed({ record: result, snapshot, mode: workspaceView, revision: reviewRevision });
      setResultNeedsRefresh(false);
      setExportMessage("");
      setValidation({
        snapshot,
        success: true,
        message: `${result.count} accepted item(s) processed.`
          + (previous.length > confirmed.length ? " Some identity links changed. Review links before processing again." : ""),
      });
      if (mode === "pseudonymize" && previousRevision === undefined) documentWorkspace.current?.showResult();
      playCompletion();
    } catch (err) {
      if (epoch !== outputEpoch.current) return;
      const message = `Processing failed: ${String(err)}`;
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
      vaultPromptRef.current?.showModal();
      return;
    }
    let rows = detections;
    try {
      const chosen = prepareProcessing(text, detections, includePending, true);
      const unresolved = detections.length - rejectedCount - chosen.length;
      const skipped = unresolved + suppressed.length;
      const summary = `${chosen.length} selected for replacement, ${unresolved} unresolved, ${rejectedCount} rejected, ${skipped} skipped (including excluded suggestions).`;
      if ((!chosen.length || skipped || rejectedCount) &&
          !window.confirm(summary + (chosen.length ? " Process the selected subset?" : " Keep all text unchanged?"))) return;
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

  const categoryPicker = (showTotal = false) => <CategoryPicker selected={detectionEntities} custom={customCategories} showTotal={showTotal}
    toggle={code => toggleCategoryGroup([code])} toggleGroup={toggleCategoryGroup}
    setAll={changeAllCategories} disabled={loading} />;
  const phrasesEditor = <form className="settings-form vault-phrases-form" onSubmit={saveRules}>
    <label>Identifying phrases<textarea aria-label="Custom identifying phrases"
      value={rulesDraft ?? savedRules.map(rule => rule.phrase).join("\n")}
      onChange={event => setRulesDraft(event.target.value)}
      placeholder="A distinctive job title or description" disabled={vaultBusy || loading} /></label>
    <button className="primary" disabled={vaultBusy || loading}>Save phrases</button>
  </form>;

  const documentInput = <div className="document-input" aria-busy={importing}>
    <span className="input-size" id="input-size">{textBytes.toLocaleString()} / 500,000 text bytes</span>
    <textarea
      ref={inputRef}
      aria-label="Document input"
      dir="auto"
      value={text}
      onChange={(event) => updateText(event.target.value)}
      disabled={loading}
      aria-describedby={editingDetection ? "input-size edit-instructions" : "input-size"}
      maxLength={500000}
      placeholder="Paste your text here…"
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
      {currentPreview.record.verification.exact} known-value matches in unchanged text.
      {currentPreview.record.verification.token_matches > 0 && " A generated token matches a reviewed value."}
      {currentPreview.record.verification.variant_advisory && " A case or whitespace variant may remain."}
      {currentPreview.record.verification.limited && " The known-value check reached its search limit."}
    </p>}
    {!!currentPreview.record.verification?.offsets_utf8.length && <details><summary>Known-value locations in the preview</summary>
      <p>UTF-8 byte offsets start at zero. {currentPreview.record.verification.offsets_utf8.join(", ")}</p></details>}
  </>;
  const fileExportActions = currentPreview && <>
    <button className="primary" disabled={loading} onClick={() => exportText(currentPreview.record)}><Icon name="document" />Export TXT</button>
    <button className="secondary-button" disabled={loading} onClick={() => exportText(currentPreview.record, "pdf")}><Icon name="document" />Export PDF</button>
    <button className="secondary-button" disabled={loading} onClick={() => exportText(currentPreview.record, "docx")}><Icon name="document" />Export text-derived DOCX</button>
    <p>PDF and text-derived DOCX use this preview in a fresh layout. Source formatting and hidden document structures are omitted.</p>
    {importedDocument?.file_type === "docx" && <>
      <button className="secondary-button" disabled={loading || !importedDocument.source_id || text !== importedDocument.text || !currentPreview.record.count} onClick={() => void exportDocx()}>Export formatting-preserving DOCX</button>
      <p>This Word option can retain original metadata, comments, tracked changes, images and embedded files. Choose text-derived DOCX to export the preview alone.</p>
    </>}
  </>;
  const exportControls = currentPreview && <section className="processed-output" aria-label="Export reviewed document">
    <h2>Anonymized text</h2>
    <p>Review the output before sharing. Rejected and undetected information remains in the text.</p>
    {currentPreview.record.mode === "anonymize" && <p className="helper-note">Export anonymized text before closing Veil. The Vault does not save it.</p>}
    <textarea readOnly dir="auto" aria-label="Processed text" value={currentPreview.record.text} />
    <p>Reviewed replacements verified for this source revision. Detector completeness is unknown.</p>
    {verificationDetails}
    {fileExportActions}
    {exportMessage && <p role="status">{exportMessage}</p>}
  </section>;

  const correctionPanel = editingDetection && <div className="edit-panel" aria-label="Correct detection">
              <div id="edit-instructions" role="status">
                <strong>Editing “{editingDetection.text}”</strong>
                <p>Select the corrected text in {pseudonymizing ? "Original" : "the document above"}, then save your correction.</p>
                <p>Replacement: <strong>{manualSelection?.text ?? "Select text above"}</strong></p>
              </div>
              <div className="edit-actions">
                <button className="secondary-button" onClick={cancelEdit} disabled={loading}>Cancel</button>
                <button className="primary" disabled={loading || !manualSelection} onClick={() => updateDetectionBoundary(editingDetection.id)}>Save correction</button>
              </div>
              {reviewError && <div className="error" role="alert">{reviewError}</div>}
            </div>;
  const identityControls = detections.filter(item => item.status === "accepted").length >= 2 && <div className="bulk-review">
              <button className="secondary-button" disabled={loading || editingId !== null}
                onClick={() => void reviewIdentityLinks()}>Find identity links</button>
              {currentIdentityReview && (currentIdentityReview.proposals.length === 0
                ? <p>No unambiguous aliases among accepted occurrences.</p>
                : <><p>Confirm aliases that should share a token. If identical names refer to different identities, choose separate tokens.</p>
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
                    <span>{proposal.separate ? "Use separate tokens for " : "Use one token for "}
                    {proposal.members.map((id, index) => <span key={id}>
                      {index > 0 && " · "}<bdi>{detections.find(item => item.id === id)?.text}</bdi>
                    </span>)}<small>{proposal.reasons.map(reason => linkReasons[reason]).filter(Boolean).join(" · ")}</small></span>
                  </label>)}</>)}
            </div>;
  function reviewList(selectedId?: string) {
    return <>
          {!pseudonymizing && <div className="panel-header">
            <div><h2 id="results-heading">Detected Information</h2><p>Review and refine the detected items before continuing.</p></div>
            <span className="result-count">{detections.filter((item) => item.status !== "pending").length} / {detections.length} reviewed</span>
          </div>}
          {documentEdited && <p className="selection-hint" role="status">Your review has been preserved. Items affected by text changes need review again. Newly added information is not automatically detected; select it to add it manually.</p>}
          {reviewError && !editingDetection && <div className="error" role="alert">{reviewError}</div>}
          <div className="review-toolbar">
            <input type="search" aria-label="Search detected information" placeholder="Search detected information" value={reviewQuery} onChange={(event) => { setReviewQuery(event.target.value); setReviewPage(0); }} />
            <select aria-label="Filter review status" value={reviewFilter} onChange={(event) => { setReviewFilter(event.target.value); setReviewPage(0); }}>
              <option value="all">All detections</option>
              <option value="pending">Pending review</option>
              <option value="accepted">Accepted</option>
              <option value="rejected">Rejected</option>
            </select>
            <select aria-label="Filter detection category" value={reviewCategory} onChange={event => { setReviewCategory(event.target.value); setReviewPage(0); }}>
              <option value="all">All categories</option>{documentCategories.map(category => <option key={category.value} value={category.value}>{category.label}</option>)}
            </select>
            <button className="secondary-button" disabled={!reviewQuery && reviewFilter === "all" && reviewCategory === "all"} onClick={() => { setReviewQuery(""); setReviewFilter("all"); setReviewCategory("all"); setReviewPage(0); }}>Clear filters</button>
          </div>
          {detections.length > 0 && <div className="bulk-review">
            <div className="bulk-review-actions">
              <button className="secondary-button" disabled={loading || editingId !== null || !filteredDetections.some(item => !item.requires_review && item.status === "pending")} onClick={() => applyDecision(filteredDetections.filter(item => !item.requires_review && item.status === "pending").map(item => item.id), "accepted")}>Accept pending ({filteredDetections.filter(item => !item.requires_review && item.status === "pending").length})</button>
              <button className="secondary-button" disabled={loading || editingId !== null || !filteredDetections.length} onClick={() => applyDecision(filteredDetections.map(item => item.id), "rejected", false)}>Reject all ({filteredDetections.length})</button>
              <span>Applies across all filtered pages. Items marked for individual confirmation need a separate decision.</span>
            </div>

          </div>}
          {suppressed.length > 0 && <details className="suppressed-results"><summary>{suppressed.length} suggestions excluded during detection</summary><p>Excluded suggestions will stay unchanged. Select text in the document to add an item manually if needed.</p><ul>{suppressed.map((item, index) => <li key={index}><bdi>{item.text}</bdi> · {documentCategories.find(category => category.value === item.entity_type)?.label} · {item.reason}</li>)}</ul></details>}
          {reviewNotice && <p className="review-notice" role="status">{reviewNotice}</p>}
          {detections.length > 0 && filteredDetections.length === 0 && <p role="status" className="selection-hint">No detections match these filters.</p>}
          {detections.length === 0 ? (
            <div className="empty-results">{analyzed ? "No sensitive information detected in the enabled categories. Select text above to add missed information." : "Your detected information will appear here. Add your text and select Detect to get started."}</div>
          ) : (
            <div className="detection-list">
              {visibleDetections.slice(visibleReviewPage * 50, (visibleReviewPage + 1) * 50).map(item =>
                selectedId ? reviewGroups.find(group => group.includes(item))?.find(hit => hit.id === selectedId) ?? item : item
              ).map((item) => (
                <div className={`detection-item ${item.status} ${editingId === item.id ? "editing" : ""}`} key={item.id} data-current={selectedId === item.id}>

                  <div className="entity-text"><button className="detected-text-link" disabled={loading || (!pseudonymizing && !!item.needsCorrection)} onClick={() => revealDetection(item)} title="Show in document" aria-current={selectedId === item.id || undefined}><strong><bdi>{item.text}</bdi></strong></button>{(() => {
                    const group = reviewGroups.find(group => matchKey(group[0]) === matchKey(item))!;
                    return group.length > 1 && <button className="repeat-count occurrence-button" disabled={loading || editingId !== null} onClick={() => nextOccurrence(item)} title="Show next occurrence in document">{group.length} matches · {group.findIndex(hit => hit.id === item.id) + 1}/{group.length} ↗</button>;
                  })()}<span className="review-status">{item.needsCorrection && item.status !== "rejected" ? "Text removed — edit or reject" : item.status === "pending" ? item.requires_review ? "Confirm individually" : "Pending review" : item.status === "rejected" ? "Rejected" : "Accepted"}</span></div>
                  {pseudonymizing ? <span className="review-category-label">
                    {documentCategories.find(category => category.value === item.entity_type)?.label ?? item.entity_type}
                  </span> : <><select aria-label={`Category for ${item.text}`} value={item.entity_type} disabled={loading || editingId !== null} onChange={(event) => updateDetectionCategory(item.id, event.target.value)}>
                    {documentCategories.map((category) => <option key={category.value} value={category.value}>{category.label}</option>)}
                  </select>
                  <span className="confidence">{item.confidence === null ? (item.requires_review ? "Suggestion" : "Manual") : item.confidence === 0.5 && item.provenance?.some(id => id === "veil-fast-preview" || id === "veil-accurate-preview" || id === "veil-tracer-79") ? "Model suggestion" : `Score ${item.confidence.toFixed(2)}`}</span>
                  <div className="row-actions">
                    {item.suggested_entity_type === "EMPLOYEE_ID" && item.status === "pending" &&
                      <button className="secondary-button" disabled={loading || editingId !== null || item.needsCorrection}
                        onClick={() => updateDetectionCategory(item.id, "EMPLOYEE_ID", true)}>Use employee ID category</button>}
                    <button className="secondary-button edit-button" aria-label={`Edit ${item.text}`} disabled={loading || editingId !== null} onClick={() => startEdit(item)}><Icon name="edit" />Edit</button>
                    <button className={`review-button accept-button ${item.status === "accepted" ? "selected" : ""}`} aria-pressed={item.status === "accepted"} aria-label={`Accept ${item.text}`} disabled={loading || editingId !== null} onClick={() => updateReviewStatus(item.id, "accepted")}>Accept</button>
                    <button className={`review-button reject-button ${item.status === "rejected" ? "selected" : ""}`} aria-pressed={item.status === "rejected"} aria-label={`Reject ${item.text}`} disabled={loading || editingId !== null} onClick={() => updateReviewStatus(item.id, "rejected")}>Reject</button>
                    {item.status === "accepted" && <button className="reset-button" disabled={loading || editingId !== null} onClick={() => applyDecision([item.id], "accepted", true)}>Find repeated text</button>}
                    {item.status !== "pending" && <button className="reset-button" disabled={loading || editingId !== null} onClick={() => updateReviewStatus(item.id, "pending")} aria-label={`Reset review for ${item.text}`}>Reset</button>}
                  </div></>}
                </div>
              ))}
            </div>
          )}
          {reviewGroups.length > 50 && <div className="review-pagination" aria-label="Detection pages">
            <button className="secondary-button" disabled={loading || visibleReviewPage === 0} onClick={() => setReviewPage(visibleReviewPage - 1)}>Previous</button>
            <span>Page {visibleReviewPage + 1} of {reviewPageCount} - {reviewGroups.length} matching groups</span>
            <button className="secondary-button" disabled={loading || visibleReviewPage + 1 >= reviewPageCount} onClick={() => setReviewPage(visibleReviewPage + 1)}>Next</button>
          </div>}
      {pseudonymizing && identityControls}
    </>;
  }

  const detectDisabled = loading || engineBusy || !engineReady || !readiness.available || vaultBusy
    || !text.trim() || textBytes > 500_000 || detectionEntities.length === 0;
  const processingDisabled = loading || !analyzed || editingId !== null || !text.trim() || textBytes > 500_000;
  const hasEligible = detections.some(item => item.status === "accepted"
    || (item.status === "pending" && !item.requires_review && !item.needsCorrection));
  const documentLanguageControl = <label className="document-language">Document language
    <select aria-label="Document language" disabled={loading} value={documentLanguage}
      onChange={event => { setDocumentLanguage(event.target.value); invalidateDetectionReview(); }}>
      <option value="en">English</option><option value="fr">Français</option><option value="es">Español</option><option value="ar">العربية</option>
    </select>
  </label>;
  const workspaceNotice = validation?.snapshot === reviewSnapshot ? validation : undefined;

  function occurrenceActions(id: string) {
    const item = detections.find(row => row.id === id);
    if (!item) return null;
    return <div className="document-context-actions">
      {item.suggested_entity_type === "EMPLOYEE_ID" && item.status === "pending" && <button className="secondary-button"
        disabled={loading || item.needsCorrection} onClick={() => updateDetectionCategory(id, "EMPLOYEE_ID", true)}>Use employee ID category</button>}
      <button type="button" className="secondary-button" disabled={loading} onClick={() => startEdit(item)}>Correct range</button>
      {item.status === "accepted" && <button type="button" className="secondary-button" disabled={loading}
        onClick={() => applyDecision([id], "accepted", true)}>Find repeated text</button>}
    </div>;
  }

  return (
    <div className="app" aria-busy={loading}>
      <header className="sidebar">
        <div className="brand">
          <div className={`vault-mark vault-reactive ${workspaceView === "Vault" && vaultStatus.unlocked ? "is-open" : ""}`} aria-hidden="true">
            <div className="vault-door"><span className="vault-wheel"><i /><i /></span><span className="vault-handle" /></div>
          </div>
          <span>VEIL</span>
        </div>
        <nav aria-label="Main navigation">
          {workspaceView !== "Office" && ([{ name: "Anonymize", icon: "home" }, { name: "Pseudonymize", icon: "database" },
            { name: "Vault", icon: "vault" }, { name: "Settings", icon: "settings" }] as const).map(({ name, icon }) => (
            <button key={name} type="button" value={name} className={`nav-item ${!helpOpen && workspaceView === name ? "active" : ""}`}
              aria-current={!helpOpen && workspaceView === name ? "page" : undefined} onClick={navigatePersonal}>
              <Icon name={icon} />{name}
            </button>
          ))}
          <button type="button" className={`nav-item ${!helpOpen && workspaceView === "Office" ? "active" : ""}`}
            aria-current={!helpOpen && workspaceView === "Office" ? "page" : undefined}
            onClick={() => {
              setHelpOpen(false);
              if (workspaceView === "Office") return;
              personalView.current = workspaceView;
              setOfficeNotice("");
              void invalidateOutput();
              setWorkspaceView("Office");
            }}>
            <Icon name="users" />Office
          </button>
          <button type="button" className={`nav-item ${helpOpen ? "active" : ""}`}
            aria-current={helpOpen ? "page" : undefined} onClick={() => setHelpOpen(true)}>
            <Icon name="help" />Help
          </button>
        </nav>
        <span className={`app-mode-badge ${workspaceView === "Office" ? "app-mode-office" : "app-mode-personal"}`}
          aria-label={`Current mode: ${workspaceView === "Office" ? "Office" : "Personal"}`}>
          <span aria-hidden="true" />{workspaceView === "Office" ? "Office" : "Personal"}
        </span>
        <div className="sidebar-wave" aria-hidden="true" />
      </header>

      <main hidden={helpOpen} className={`workspace ${workspaceView === "Vault" && showVaultProjects ? "vault-workspace" : ""} ${pseudonymizing ? "pseudonym-workspace" : ""}`}>
        {workspaceView === "Office" ? <>
          <header className="intro"><h1>Veil Office</h1><p>Host or join an Office on your local network.</p></header>
          <div hidden={officeInferenceOpen}>
            <OfficePanel entities={categoryPreferences.selected} onInferenceSetup={openInferenceSetup} onPersonal={(notice) => {
              setOfficeNotice(notice ?? "");
              setWorkspaceView(personalView.current);
            }} />
          </div>
          {officeInferenceOpen && <section className="view-details settings-view" aria-label="Office inference setup">
            <div className="office-heading">
              <h2>Inference setup</h2>
              <button className="secondary-button" type="button" onClick={() => setOfficeInferenceOpen(false)}>Back to Office</button>
            </div>
            {inferenceSettings(true)}
          </section>}
        </> : <>
        <header className="intro" hidden={pseudonymizing || (workspaceView === "Vault" && showVaultProjects)}>
          <h1>{workspaceView}</h1>
          <p>{workspaceView === "Vault" ? "Your saved people, pseudonyms, and processed documents." : workspaceView === "Settings" ? "Configure detection, inference, and local data." : "Inspect your documents and review sensitive information before sharing."}</p>
        </header>
        {officeNotice && <p className="error" role="status">{officeNotice}</p>}

        {vaultStatus.unlocked && workspaceView === "Settings" && (settingsTab === "detection" || settingsTab === "phrases" || settingsTab === "data") && <section className="project-toolbar" aria-label="Project">
          <label>Project<select value={projectId} disabled={loading || vaultBusy || importing} onChange={(event) => selectProject(event.target.value)}>
            {projects.map((project) => <option key={project.id} value={project.id}>{project.name} · {project.documents} documents · {project.identities} identities</option>)}
          </select></label>
          <p className="helper-note">Mappings and documents are shared within this project. Other projects keep separate identities.</p>
        </section>}

        {workspaceView === "Vault" && <section className={showVaultProjects ? "vault-view" : "view-details"}>
          {!showVaultProjects ? <div className="vault-locked">
            <div ref={lockedSafeRef} className="vault-display" aria-hidden="true"><div className={`vault-mark ${vaultRevealing ? "is-open" : ""}`}><div className="vault-door"><span className="vault-wheel"><i /><i /></span><span className="vault-handle" /></div></div></div>
            <h2>Your Vault</h2><p>Your projects, identities, and documents, encrypted on this device.</p>
            {vaultError && <div className="error" role="alert">{vaultError}</div>}
            <form className="vault-unlock" onSubmit={unlockVault}>
              <h3>{vaultStatus.exists ? "Unlock your Vault" : "Create your Vault"}</h3>
              {(vaultStatus.code_required || (!vaultStatus.exists && (vaultProtection === "passphrase" || !vaultStatus.account_supported))) && <>
                <label>Passphrase<input ref={vaultPasswordRef} type="password" autoComplete={vaultStatus.exists ? "current-password" : "new-password"} required minLength={vaultStatus.exists ? 1 : 12} maxLength={1024} disabled={vaultBusy} /></label>
                {!vaultStatus.exists && <label>Confirm passphrase<input ref={vaultConfirmRef} type="password" autoComplete="new-password" required minLength={12} maxLength={1024} disabled={vaultBusy} /></label>}
              </>}
              <p>{vaultStatus.code_required ? "Enter your Vault passphrase. You can change password protection in Settings after unlocking." : vaultProtection === "passphrase" ? "Keep this passphrase to reopen your encrypted Vault." : vaultProtection === "system" ? "Your computer will ask you to verify with Windows Hello or macOS sign-in. VEIL never receives your system password or biometric data." : "Protected by your signed-in account on this computer, with no separate Vault password."}</p>
              <button className="primary" type="submit" disabled={vaultBusy}>{vaultRevealing ? "Vault unlocked" : vaultBusy ? "Opening Vault..." : vaultStatus.authentication_required || (!vaultStatus.exists && vaultProtection === "system") ? "Verify with system sign-in" : vaultStatus.exists ? "Unlock Vault" : "Create Vault"}</button>
              {vaultRevealing && <span className="sr-only" role="status">Vault unlocked. Opening projects.</span>}
            </form>
          </div> : <div className="vault-layout" ref={unlockedVaultRef}>
            <aside className="projects-panel" aria-label="Projects">
              <h2><Icon name="folder" />Projects</h2>
              <p>Keep identities and documents separate, with consistent mappings in each project.</p>
              <div className="vault-search"><Icon name="search" /><input type="search" aria-label="Search projects" placeholder="Search projects…" value={projectQuery} onChange={(event) => setProjectQuery(event.target.value)} /></div>
              <div className="project-list" aria-label="Choose a project">
                {projects.filter((project) => project.name.toLowerCase().includes(projectQuery.toLowerCase())).map((project) => <button type="button" key={project.id} className={`project-item ${project.id === projectId ? "selected" : ""}`} aria-current={project.id === projectId ? "true" : undefined} disabled={loading || vaultBusy || importing} onClick={() => selectProject(project.id)}>
                  <Icon name="folder" /><span><strong>{project.name}</strong><small>{project.documents} documents · {project.identities} identities</small></span>{project.id === projectId && <Icon name="check" />}
                </button>)}
                {!projects.length && vaultContentsLoading && <p className="project-no-results" role="status">Loading projects…</p>}
                {!projects.length && !vaultContentsLoading && vaultError && <button type="button" className="secondary-button" disabled={vaultBusy}
                  onClick={() => { setVaultError(""); void refreshVault(); }}>Retry loading projects</button>}
                {!vaultContentsLoading && !vaultError && !projects.some((project) => project.name.toLowerCase().includes(projectQuery.toLowerCase())) && <p className="project-no-results">No projects match your search.</p>}
              </div>
              <details className="project-create-disclosure" ref={projectCreateRef}>
                <summary><Icon name="plus" />New project</summary>
                <form className="project-create" onSubmit={createProject}>
                  <input aria-label="New project name" placeholder="New project name" value={projectName} maxLength={80} onChange={(event) => setProjectName(event.target.value)} disabled={loading || vaultBusy} required />
                  <button className="primary" disabled={loading || vaultBusy || !projectName.trim()}>Create project</button>
                </form>
              </details>
            </aside>
            <section className="vault-panel" aria-label={`Vault for ${activeProjectName}`}>
              <header className="vault-panel-header">
                <div className="vault-panel-title"><div className="vault-mark is-open" aria-hidden="true"><div className="vault-door"><span className="vault-wheel"><i /><i /></span><span className="vault-handle" /></div></div><h2 tabIndex={-1}>Vault</h2></div>
                <div className="vault-project-controls">
                  <span className="vault-project-name">Project · {activeProjectName}</span>
                  {projectId !== "default" && projects.some(project => project.id === projectId) && <>
                    <button type="button" className="project-rename-link" aria-label="Rename project" disabled={loading || vaultBusy || importing} onClick={openProjectRename}>Rename</button>
                    <button type="button" className="project-delete-link" aria-label="Delete project" disabled={loading || vaultBusy || importing} onClick={() => {
                      setProjectDeleteError("");
                      if (projectDeleteNameRef.current) projectDeleteNameRef.current.value = "";
                      projectDeleteDialogRef.current?.showModal();
                    }}>Delete</button>
                  </>}
                </div>
                <button className="secondary-button vault-lock-button" disabled={vaultBusy} onClick={lockVault}><Icon name="vault" />Lock Vault</button>
              </header>
              <div className="vault-tabs" role="tablist" aria-label="Project contents" onKeyDown={(event) => {
                if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
                event.preventDefault();
                const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'));
                const index = tabs.indexOf(document.activeElement as HTMLButtonElement);
                const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
                tabs[next]?.focus(); tabs[next]?.click();
              }}>
                {([{ id: "identities", label: "Identities", icon: "users" }, { id: "history", label: "Document history", icon: "document" }, { id: "phrases", label: "Saved phrases", icon: "phrases" }] as const).map((tab) => <button type="button" key={tab.id} id={`vault-tab-${tab.id}`} role="tab" aria-selected={vaultTab === tab.id} aria-controls={`vault-panel-${tab.id}`} tabIndex={vaultTab === tab.id ? 0 : -1} onClick={() => { setVaultTab(tab.id); setHistoryRestoration(null); setExportMessage(""); }}><Icon name={tab.icon} />{tab.label}</button>)}
              </div>
              {vaultError && <div className="error" role="alert">{vaultError}</div>}
              {vaultTab === "identities" && <div role="tabpanel" id="vault-panel-identities" aria-labelledby="vault-tab-identities" className="vault-tab-content">
                <h3>Add identity</h3>
                <form className="identity-form" onSubmit={addIdentity}>
                  <label>Name or identifying text<input ref={identityNameRef} placeholder="John Smith" required maxLength={1000} disabled={vaultBusy || loading} /></label>
                  <label>Category<select value={identityCategory} onChange={(event) => setIdentityCategory(event.target.value)} disabled={vaultBusy || loading}>{documentCategories.map((category) => <option key={category.value} value={category.value}>{category.label}</option>)}</select></label>
                  <button className="primary" type="submit" disabled={vaultBusy || loading}><Icon name="plus" />Save identity</button>
                </form>
                <div className="vault-search"><Icon name="search" /><input type="search" aria-label="Search saved identities" placeholder="Search by name or pseudonym…" value={identityQuery} onChange={(event) => setIdentityQuery(event.target.value)} /></div>
                <div className="identity-table-wrap"><table className="identity-table">
                  <thead><tr><th scope="col">Name or identifying text</th><th scope="col">Category</th><th scope="col">Pseudonym</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
                  <tbody>{savedIdentities.filter((identity) => (identity.original + " " + identity.pseudonym).toLowerCase().includes(identityQuery.toLowerCase())).map((identity) => <tr key={identity.id}>
                    <td><strong>{identity.original}</strong></td><td>{documentCategories.find((category) => category.value === identity.entity_type)?.label ?? identity.entity_type}</td><td><code>{identity.pseudonym}</code></td>
                    <td><div className="identity-actions"><button className="secondary-button" disabled={loading || vaultBusy || !text.trim()} onClick={() => applySavedIdentity(identity.id)}>Find in document</button><button className="secondary-button mapping-delete icon-button" aria-label={`Delete mapping for ${identity.original}`} title="Delete mapping" disabled={loading || vaultBusy} onClick={() => deleteMapping(identity)}><Icon name="trash" /></button></div></td>
                  </tr>)}</tbody>
                </table>
                {!savedIdentities.length && <div className="vault-empty"><Icon name="users" /><h3>No identities saved yet</h3><p>Add an identity above, or pseudonymize reviewed information to save it automatically.</p></div>}
                {savedIdentities.length > 0 && !savedIdentities.some((identity) => (identity.original + " " + identity.pseudonym).toLowerCase().includes(identityQuery.toLowerCase())) && <div className="vault-empty"><Icon name="search" /><h3>No matching identities</h3><p>Try another name or pseudonym.</p></div>}
                </div>
              </div>}
              {vaultTab === "history" && <div role="tabpanel" id="vault-panel-history" aria-labelledby="vault-tab-history" className="vault-tab-content">
                <div className="vault-heading"><div><h3>Document history</h3><p>Processed documents in {activeProjectName}.</p></div><button className="secondary-button" disabled={vaultBusy || loading || !vaultRecords.length} onClick={clearVault}>Clear history</button></div>
              <p>Clearing document history keeps your saved people and pseudonyms.</p>
              {vaultRecords.length === 0 ? <div className="vault-empty"><Icon name="document" /><h3>No documents saved yet</h3><p>Pseudonymize a document in this project to see it here.</p><button className="secondary-button" onClick={() => setWorkspaceView("Pseudonymize")}>Go to pseudonymization<Icon name="arrow" /></button></div> : vaultRecords.map((record, index) => <div className="vault-record" key={record.id}>
                <strong>Document {vaultRecords.length - index}</strong>
                <span>{record.mode === "pseudonymize" ? "Pseudonymized" : "Anonymized"} · {record.count} replacements</span>
                <button className="secondary-button" disabled={vaultBusy} onClick={() => exportText(record, "txt", true)}><Icon name="document" />Export TXT</button>
                <button className="secondary-button" disabled={vaultBusy || loading} onClick={() => exportText(record, "pdf", true)}>Export PDF</button>
                <button className="secondary-button" disabled={vaultBusy || loading} onClick={() => exportText(record, "docx", true)}>Export text-derived DOCX</button>
                {record.mode === "pseudonymize" && <>
                  <button className="secondary-button" disabled={vaultBusy} onClick={() => setHistoryRestoration({ id: record.id, mode: "occurrences" })}>View occurrences</button>
                  <button className="secondary-button" disabled={vaultBusy} onClick={() => setHistoryRestoration({ id: record.id, mode: "original" })}>Restore original</button>
                </>}
              </div>)}
              {historyRestoration && vaultRecords.some(record => record.id === historyRestoration.id) &&
                <HistoryRestoration key={JSON.stringify([projectId, historyRestoration])} {...historyRestoration}
                  projectId={projectId} close={() => setHistoryRestoration(null)} />}
              {exportMessage && <p role="status">{exportMessage}</p>}
              </div>}
              {vaultTab === "phrases" && <div role="tabpanel" id="vault-panel-phrases" aria-labelledby="vault-tab-phrases" className="vault-tab-content">
                <h3>Saved phrases</h3><p>Enter one identifying phrase per line to suggest it during detection in <strong>{activeProjectName}</strong>.</p>
                {phrasesEditor}
                {settingsMessage && <p role="status">{settingsMessage}</p>}
              </div>}
            </section>
          </div>}

        </section>}
        <section className="view-details settings-view" hidden={workspaceView !== "Settings"}>
          <SettingsTabs name="Settings" tabs={settingsTabs} active={settingsTab} onChange={setSettingsTab} />
          <SettingsPanel id="detection" visible={settingsTab === "detection"}>
            <h2>Detection categories</h2>
            <p className="helper-note">Detection uses the categories you select. Indirect identifiers include distinctive descriptions, such as a rare job title.</p>
            {categoryPicker(true)}
            <a className="settings-text-link" href="#settings-panel-phrases" onClick={event => {
              event.preventDefault();
              setSettingsTab("phrases");
              document.getElementById("settings-tab-phrases")?.focus();
            }}>Manage saved phrases</a>
          </SettingsPanel>
          <SettingsPanel id="phrases" visible={settingsTab === "phrases"}>
            <h2>Saved phrases</h2>
            {vaultStatus.unlocked ? <>
              <p>Enter one phrase per line for <strong>{activeProjectName}</strong>. Enable Indirect identifiers to use them during detection.</p>
              {phrasesEditor}
            </> : <button className="secondary-button" onClick={() => { setVaultTab("phrases"); setWorkspaceView("Vault"); }}>Open Vault to manage phrases</button>}
          </SettingsPanel>
          <SettingsPanel id="inference" visible={settingsTab === "inference"}>
            {inferenceSettings(workspaceView === "Settings" && settingsTab === "inference")}
          </SettingsPanel>
          <SettingsPanel id="documents" visible={settingsTab === "documents"}>
            <h2>Document import</h2>
            <div className="settings-form">
              <label>Maximum file size <select aria-label="Maximum document file size" value={importLimitMb} disabled={loading || importing} onChange={event => setImportLimitMb(Number(event.target.value))}>
                <option value={20}>20 MB</option><option value={50}>50 MB</option><option value={100}>100 MB</option>
              </select></label>
              <p>Local files only. Extracted text can contain up to 500,000 UTF-8 bytes. Large text is detected in overlapping chunks; PDF page and archive-expansion limits still apply. Oversized text is rejected without truncation.</p>
            </div>
          </SettingsPanel>
          <SettingsPanel id="security" visible={settingsTab === "security"}>
            <h2>Vault sign-in</h2>
            <form className="settings-form" onSubmit={changeProtection}>
              <label><input type="radio" name="vault-protection" value="system" checked={vaultProtection === "system"} disabled={!vaultStatus.account_supported || vaultBusy || (vaultStatus.exists && !vaultStatus.unlocked)} onChange={() => setVaultProtection("system")} />Windows Hello / macOS sign-in</label>
              <p>Verify with Windows Hello (PIN, fingerprint or face), or Touch ID / your Mac login password. Verification stays on your computer and is required each time you unlock the Vault.</p>
              <label><input type="radio" name="vault-protection" value="account" checked={vaultProtection === "account"} disabled={!vaultStatus.account_supported || vaultBusy || (vaultStatus.exists && !vaultStatus.unlocked)} onChange={() => setVaultProtection("account")} />No extra Vault password</label>
              <p>Opens automatically through your signed-in Windows or macOS account. Saved data remains encrypted on this computer.</p>
              <label><input type="radio" name="vault-protection" value="passphrase" checked={vaultProtection === "passphrase"} disabled={vaultBusy || (vaultStatus.exists && !vaultStatus.unlocked)} onChange={() => setVaultProtection("passphrase")} />Separate Vault passphrase</label>
              {vaultProtection === "passphrase" && vaultStatus.unlocked && <>
                <label>New passphrase<input type="password" ref={protectionPasswordRef} autoComplete="new-password" required minLength={12} maxLength={1024} /></label>
                <label>Confirm passphrase<input type="password" ref={protectionConfirmRef} autoComplete="new-password" required minLength={12} maxLength={1024} /></label>
              </>}
              {vaultStatus.exists && !vaultStatus.unlocked && <p>Unlock the Vault before changing its password setting.</p>}
              {!vaultStatus.exists && <p>Your choice will be used when you create the Vault.</p>}
              {vaultStatus.unlocked && <button className="primary" disabled={vaultBusy || loading}>Apply Vault setting</button>}
            </form>
            <h3>Vault integrity and recovery</h3>
            <button className="secondary-button" disabled={!vaultStatus.unlocked || vaultBusy || loading}
              onClick={() => void checkVaultIntegrity()}>Verify Vault integrity</button>
            <p>Close every Veil window before backing up the encrypted Vault. Keep the bootstrap file and its matching encrypted generation together. Keep any legacy recovery copy. See the Veil recovery guide for restoring into an isolated data folder.</p>
          </SettingsPanel>
          <SettingsPanel id="data" visible={settingsTab === "data"}>
            <h2>Data management</h2>
            <div className="settings-form data-management">
              <h3>Clear data</h3>
              <p>Clear the current workspace, clear history for the selected project, or reset the entire Vault. Each action asks for confirmation.</p>
            <div className="data-actions">
              <button className="secondary-button" disabled={loading} onClick={clearWorkspace}>Clear workspace</button>
              <button className="secondary-button" disabled={!vaultStatus.unlocked || vaultBusy || loading} onClick={clearVault}>Clear document history</button>
              <button className="danger-button" disabled={vaultBusy || loading} onClick={() => resetDialogRef.current?.showModal()}>Reset entire Vault</button>
            </div>
            </div>
          </SettingsPanel>
          {settingsTab !== "inference" && vaultError && <div className="error" role="alert">{vaultError}</div>}
          {settingsTab !== "inference" && settingsMessage && <p role="status">{settingsMessage}</p>}
        </section>
        {pseudonymizing && <section ref={dropRegionRef} className="personal-document" id="document" data-dragging={dragging}>
          <DocumentWorkspace ref={documentWorkspace} text={text} items={detections} output={currentPreview?.record}
            stale={resultNeedsRefresh || (!!processed && !currentPreview)} busy={loading}
            correcting={!!editingDetection} pending={unresolvedCount}
            categories={documentCategories} onDecision={updateReviewStatus} onCategory={updateDetectionCategory}
            onSavePseudonym={saveWorkspacePseudonym} onText={updateText}
            selection={manualSelection} selectionError={manualError}
            onSelection={setWorkspaceSelection} onAdd={addWorkspaceSelection}
            onHideSource={() => { cancelEdit(); setManualError(""); setReviewQuery(""); }}
            reviewList={reviewList} occurrenceActions={occurrenceActions} correction={correctionPanel}
            toolbar={<>
              <button type="button" className="secondary-button" disabled={loading} onClick={() => void uploadDocument()}>
                <Icon name="folder" />{importing ? "Opening…" : "Open"}
              </button>
              <button type="button" className={acceptedCount ? "secondary-button" : "primary"}
                onClick={detectPII} disabled={detectDisabled}><Icon name="search" />{detecting ? "Detecting…" : "Detect"}</button>
              <button type="button" className={acceptedCount ? "primary" : "secondary-button"} disabled={processingDisabled || !acceptedCount}
                onClick={() => void validateAcceptedDetections()}>
                {acceptedCount ? "Pseudonymize accepted" : "Pseudonymize"}
              </button>
              {currentPreview && !loading ? <DocumentMenu label="Export">{fileExportActions}</DocumentMenu>
                : <button type="button" className="secondary-button" disabled>Export</button>}
              <DocumentMenu label="Options">
                <button type="button" className="secondary-button" disabled={loading || analyzed || !text.trim() || textBytes > 500_000}
                  onClick={() => { setAnalyzed(true); documentWorkspace.current?.reveal(); }}>Review manually</button>
                <button type="button" className="secondary-button" disabled={processingDisabled || !!confirmedIdentityLinks.length || !hasEligible}
                  onClick={() => void validateAcceptedDetections(true)}>Pseudonymize eligible detections</button>
                {analyzed && !acceptedCount && <button type="button" className="secondary-button" disabled={processingDisabled}
                  onClick={() => void validateAcceptedDetections()}>Preview unchanged text</button>}
                {documentLanguageControl}
                <details className="document-option-categories"><summary>Data categories · {detectionEntities.length} selected</summary>{categoryPicker()}</details>
                {vaultStatus.unlocked && <label>Vault project<select value={projectId} disabled={loading || vaultBusy}
                  onChange={event => selectProject(event.target.value)}>
                  {projects.map(project => <option key={project.id} value={project.id}>{project.name}</option>)}
                </select></label>}
                <button type="button" className="secondary-button" disabled={loading || engineBusy} onClick={openInferenceSetup}>Inference settings</button>
                <small>In Original, Ctrl or Command + Enter reviews the highlight at the caret or adds selected text for protection.</small>
                <small>TXT, DOCX, PDF, CSV, XLSX · Up to {importLimitMb} MB</small>
              </DocumentMenu>
              {detecting && <button type="button" className="secondary-button" disabled={cancellingDetection}
                onClick={cancelDetection}>{cancellingDetection ? "Cancelling…" : "Cancel detection"}</button>}
            </>}
            sourceStatus={<>
              {(dragging || importedDocument || importError || error || textBytes > 500_000) && <div className="document-source-status">
                {dragging && <span role="status">Drop your document here</span>}
                {importedDocument && <div><bdi>{importedDocument.file_name}</bdi>
                  <button type="button" className="document-file-remove" disabled={loading} onClick={removeDocument}>Remove file</button>
                </div>}
                {importedDocument?.warnings.map((warning, index) => <p role="status" key={index}>{warning}</p>)}
                {importError && <p role="alert">{importError}</p>}
                {error && <p role="alert">Detection failed. {error}</p>}
                {textBytes > 500_000 && <p role="alert">Text exceeds 500,000 UTF-8 bytes. Split the document before detection.</p>}
              </div>}
              {workspaceNotice && <p className="document-action-status" role={workspaceNotice.success ? "status" : "alert"}>{workspaceNotice.message}</p>}
            </>}
            actionStatus={<>
              {!vaultStatus.unlocked && <p className="document-action-status">Unlock your Vault to pseudonymize.
                <button type="button" className="detected-text-link" onClick={() => setWorkspaceView("Vault")}>Open Vault</button>
              </p>}
              {(!engineReady || !readiness.available) && !detecting && <p className="document-action-status" role="status">
                {engineReady ? readiness.detail : engineStatusText[statusRead.phase]}
              </p>}
              {!!exportMessage && <p className="document-action-status" role="status">{["TXT file saved.", "PDF file saved.", "DOCX file saved.", "Formatting-preserving Word document saved."].includes(exportMessage)
                ? exportMessage : "Export failed. Try saving again."}</p>}
            </>}
            resultOnlyStatus={(error || importError || (workspaceNotice && !workspaceNotice.success)) &&
              <p className="document-action-status" role="alert">The document action could not finish. Check Original for details.</p>}
            resultStatus={<details className="document-result-warning">
              <summary>Check for remaining sensitive information{currentPreview?.record.verification?.exact
                ? ` · ${currentPreview.record.verification.exact} known-value matches` : ""}</summary>
              <p>Rejected and undetected information can remain in the result. Review the output before sharing.</p>
              {verificationDetails}
            </details>}
          />
        </section>}
        {workspaceView === "Anonymize" && <div>
        <div className="mode-indicator" role="status"><Icon name="home" /><div><p>Replace selected personal information with placeholders.</p></div></div>
        <section ref={dropRegionRef} aria-label="Document and detection settings" className={`input-section ${dragging ? "drag-active" : ""}`} id="document">
          <div className="drop-instruction"><Icon name="upload" /><span>{dragging ? "Drop your document here" : "Drop a file here"}</span></div>
          <div className="input-methods" aria-label="Document input method">
            <button className={`input-method ${!importedDocument ? "selected" : ""}`} aria-pressed={!importedDocument} disabled={loading} onClick={() => {
              setImportedDocument(null);
              setImportError("");
              inputRef.current?.focus();
            }}><Icon name="document" />Paste text</button>
            <button className={`input-method ${importedDocument ? "selected" : ""}`} aria-pressed={!!importedDocument} disabled={loading} onClick={() => void uploadDocument()}><Icon name="upload" />{importing ? "Opening document…" : importedDocument ? "Replace document" : "Upload document"}</button>
            <span className="upload-help">TXT, DOCX, PDF, CSV, XLSX · Up to {importLimitMb} MB</span>
            <button className="document-inference-link" type="button" disabled={loading || engineBusy} onClick={openInferenceSetup}>Inference settings</button>
          </div>
          {importedDocument && (
            <div className="file-summary">
              <div><strong>{importedDocument.file_name}</strong><span>{importedDocument.file_type.toUpperCase()}{importedDocument.pages !== null ? ` · ${importedDocument.pages} page(s)` : ""}</span></div>
              <button className="document-file-remove" type="button" disabled={loading} onClick={removeDocument}>Remove file</button>
            </div>
          )}
          {importing && <p className="selection-hint" role="status">Choose a document in the local file picker. Its text will be extracted on this device.</p>}
          {importError && <div className="error" role="alert">{importError}</div>}
          {importedDocument?.warnings.map((warning, index) => <div className="document-warning" role="status" key={index}>{warning}</div>)}
          {documentInput}
          {correctionPanel}
          <p className="detection-help">Detection runs locally on the selected categories. Review the suggestions before applying them.</p>
          {activeProfile && <p className="detection-help">{engineReady ? "Active profile" : "Last checked profile"} · {activeProfile}</p>}
          {engineReady && readiness.detail && <p className="detection-status" role="status">{readiness.detail}</p>}
          {!engineReady && statusRead.phase !== "detection" && <div role="status">
            <p>{statusRead.error || engineStatusText[statusRead.phase]} Manual review is available.</p>
            {(statusRead.phase === "error" || statusRead.phase === "stale") && <button className="secondary-button"
              onClick={() => void engineStatus.refresh()}>Retry engine status</button>}
          </div>}
          {manualError && !manualSelection && <p role="status">{manualError}</p>}
          <div className="detect-toolbar">
            {documentLanguageControl}
            <details className="category-picker"><summary>Data categories · {detectionEntities.length} selected</summary>
              {categoryPicker()}
            </details>
            <button className="secondary-button" disabled={loading || analyzed || !text.trim() || textBytes > 500_000}
              onClick={() => { setAnalyzed(true); inputRef.current?.focus(); }}>Review manually</button>
            <button className="primary detect-button" onClick={detectPII} disabled={loading || engineBusy || !engineReady || !readiness.available || vaultBusy || !text.trim() || textBytes > 500_000 || detectionEntities.length === 0}>
              {detecting ? "Detecting…" : "Detect"}<Icon name="arrow" />
            </button>
          </div>
          {detecting && <button className="secondary-button" disabled={cancellingDetection} onClick={cancelDetection}>
            {cancellingDetection ? "Cancelling…" : "Cancel detection"}
          </button>}
          {textBytes > 500_000 && <div className="error" role="alert">Text exceeds 500,000 UTF-8 bytes. Split the document before detection.</div>}
          {detectionEntities.length === 0 && <div className="error" role="alert">Select at least one sensitive data category.</div>}
          {error && <div className="error" role="alert">Detection failed: {error}</div>}
        </section>

        <section className="results-panel" id="review" aria-labelledby="results-heading">
          {reviewList()}
          <button className="add-button" disabled={!analyzed || loading || editingId !== null} onClick={() => {
            setSelectionHint(true);
            inputRef.current?.focus();
          }}><Icon name="plus" />Add missed information</button>
          {selectionHint && <p className="selection-hint" role="status">Select the missed information in the document above, choose a category, then select Add information.</p>}
          {analyzed && manualSelection && !editingId && (
            <div className="manual-detection">
              <p>Selected text: <strong>{manualSelection.text}</strong></p>
              <label>Category <select value={manualCategory} disabled={loading} onChange={(event) => { setManualCategory(event.target.value); setManualError(""); }}>{documentCategories.map((category) => <option key={category.value} value={category.value}>{category.label}</option>)}<option value="custom">Custom category code</option></select></label>
              {manualCategory === "custom" && <label>Custom code <input value={customManualCategory} maxLength={39} onChange={event => setCustomManualCategory(event.target.value)} /></label>}
              <button className="primary" onClick={addManualDetection} disabled={loading}>Add information<Icon name="plus" /></button>
              {manualError && <div className="error" role="alert">{manualError}</div>}
            </div>
          )}
          <div className="continue-actions">
            {identityControls}
            {analyzed && <p role="status">{acceptedCount} accepted · {unresolvedCount} unresolved · {rejectedCount} rejected · {suppressed.length} excluded during detection. Unresolved and excluded suggestions skipped by processing stay unchanged.</p>}
            {analyzed && detections.some(item => item.status === "pending" && (item.needsCorrection || item.requires_review)) &&
              <p>Quick protection leaves suggestions that require individual review unchanged.</p>}
            {currentIdentityReview?.proposals.some(proposal => !confirmedIdentityLinks.includes(proposal.id)) &&
              <p>Confirm any suggested identity links you want applied before processing accepted occurrences.</p>}
            <div className="processing-options">
              <button className="secondary-button" title="Process only accepted detections; pending and rejected items remain unchanged" onClick={() => void validateAcceptedDetections(false)} disabled={loading || !analyzed || editingId !== null || !text.trim()}>
                {!acceptedCount ? "Preview unchanged text" : "Anonymize accepted"}<Icon name="arrow" />
              </button>
              <button className="primary continue-button" title={confirmedIdentityLinks.length ? "Process accepted items to use confirmed identity links" : "Process accepted and eligible pending detections"} onClick={() => void validateAcceptedDetections(true)} disabled={loading || !analyzed || editingId !== null || !!confirmedIdentityLinks.length || !detections.some(item => item.status === "accepted" || (item.status === "pending" && !item.requires_review && !item.needsCorrection))}>
                {!importing && loading && analyzed ? "Processing..." : "Anonymize eligible detections"}<Icon name="arrow" />
              </button>
            </div>
          </div>
          {validation?.snapshot === reviewSnapshot && <div className={validation.success ? "validation-success" : "error"} role={validation.success ? "status" : "alert"}>{validation.message}</div>}
        </section>
          {exportControls}
        </div>}
        </>}
      </main>
      {helpOpen && <main className="workspace">
        <section className="view-details help-view"><HelpPanel officeMode={workspaceView === "Office"} /></section>
      </main>}
      <dialog ref={projectRenameDialogRef} className="vault-prompt" aria-labelledby="project-rename-title" onCancel={(event) => { if (vaultBusy) event.preventDefault(); }}>
        <form onSubmit={renameProject}>
          <h2 id="project-rename-title">Rename project</h2>
          <label>Project name<input ref={projectRenameNameRef} maxLength={80} autoComplete="off" required disabled={vaultBusy} /></label>
          {projectRenameError && <p className="error" role="alert">{projectRenameError}</p>}
          <div className="data-actions">
            <button type="button" className="secondary-button" disabled={vaultBusy} onClick={() => projectRenameDialogRef.current?.close()}>Cancel</button>
            <button type="submit" className="primary" disabled={vaultBusy}>Save name</button>
          </div>
        </form>
      </dialog>

      <dialog ref={projectDeleteDialogRef} className="vault-prompt" aria-labelledby="project-delete-title" aria-describedby="project-delete-description" onCancel={(event) => { if (vaultBusy) event.preventDefault(); }}>
        <form onSubmit={deleteProject}>
          <h2 id="project-delete-title">Delete {activeProjectName}?</h2>
          <p id="project-delete-description">This permanently removes this project's mappings, saved documents, originals, and detection phrases. You may permanently lose the ability to re-identify its exported pseudonymized documents.</p>
          <label>Type <strong>{activeProjectName}</strong> to confirm<input ref={projectDeleteNameRef} aria-label="Project name to confirm deletion" autoComplete="off" required disabled={vaultBusy} /></label>
          {projectDeleteError && <p className="error" role="alert">{projectDeleteError}</p>}
          <div className="data-actions"><button type="button" className="secondary-button" disabled={vaultBusy} onClick={() => projectDeleteDialogRef.current?.close()}>Cancel</button><button className="danger-button" disabled={vaultBusy}>Delete project</button></div>
        </form>
      </dialog>
      <dialog ref={vaultPromptRef} className="vault-prompt" aria-labelledby="vault-prompt-title" aria-describedby="vault-prompt-description">
        <div className="vault-prompt-icon"><Icon name="vault" /></div>
        <h2 id="vault-prompt-title">{vaultStatus.exists ? "Unlock your Vault" : "Create your Vault"}</h2>
        <p id="vault-prompt-description">Pseudonymization needs your Vault to securely save identities and restore the original text later. Your current review will be kept.</p>
        <div className="vault-prompt-actions">
          <button className="secondary-button" autoFocus onClick={() => vaultPromptRef.current?.close()}>Not now</button>
          <button className="primary" onClick={() => {
            vaultPromptRef.current?.close();
            setWorkspaceView("Vault");
            setVaultError("");
            void refreshVault();
          }}>Open Vault<Icon name="arrow" /></button>
        </div>
      </dialog>
      <dialog ref={resetDialogRef} className="reset-dialog" aria-labelledby="reset-title" onCancel={() => { setResetError(""); }}>
        <form onSubmit={resetVault}>
          <h2 id="reset-title">Reset entire Vault?</h2>
          <p className="reset-warning">This permanently removes all saved people, identity mappings, custom rules, and document history. Pseudonymized documents may no longer be restorable through this Vault.</p>
          <p>Exported files and backups are separate and will remain on your computer.</p>
          {!vaultStatus.unlocked && vaultStatus.account_supported && <p>A locked Vault is replaced with an empty Vault protected by your current signed-in account.</p>}
          <label>Type RESET VAULT to confirm<input ref={resetConfirmationRef} required pattern="RESET VAULT" autoComplete="off" /></label>
          {resetError && <p className="error" role="alert">{resetError}</p>}
          <div className="data-actions"><button type="button" className="secondary-button" disabled={vaultBusy} onClick={() => { resetDialogRef.current?.close(); if (resetConfirmationRef.current) resetConfirmationRef.current.value = ""; setResetError(""); }}>Cancel</button><button className="danger-button" disabled={vaultBusy}>{vaultBusy ? "Resetting..." : "Permanently reset Vault"}</button></div>
        </form>
      </dialog>
    </div>
  );
}

export default App;
