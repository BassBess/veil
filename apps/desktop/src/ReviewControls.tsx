import { useState, type ReactNode } from "react";
import { t } from "./i18n";
import { Icon } from "./Icon";
import { categoryGroups, privacyCategories as PRIVACY_CATEGORIES } from "./taxonomy";
import { matchKey, type ReviewItem } from "./reviewActions";

export function CategoryPicker({ selected, custom, toggle, toggleGroup, setAll, disabled }: {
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

type Decision = ReviewItem["status"];
export function ReviewList<T extends ReviewItem & { suggested_entity_type?: string }>({
  detections, unresolvedCount, documentEdited, reviewError, editingId, loading, reviewQuery, setReviewQuery,
  setReviewPage, reviewFilter, setReviewFilter, reviewCategory, setReviewCategory, documentCategories,
  filteredDetections, identityControls, suppressed, reviewNotice, analyzed, reviewGroups, visibleReviewPage,
  reviewPageCount, activeOccurrences, revealDetection, updateReviewStatus, updateDetectionCategory, startEdit,
  nextOccurrence, applyDecision, extra, headingId = "results-heading",
}: {
  detections: T[]; unresolvedCount: number; documentEdited?: boolean; reviewError?: string; editingId: string | null;
  loading: boolean; reviewQuery: string; setReviewQuery: (value: string) => void; setReviewPage: (page: number) => void;
  reviewFilter: string; setReviewFilter: (value: string) => void; reviewCategory: string; setReviewCategory: (value: string) => void;
  documentCategories: {value: string; label: string}[]; filteredDetections: T[]; identityControls?: ReactNode;
  suppressed: {text: string; entity_type: string; reason: string}[];
  reviewNotice: string | {status: Decision; changed: number; added: number; skipped: number; truncated: boolean};
  analyzed: boolean; reviewGroups: T[][]; visibleReviewPage: number; reviewPageCount: number;
  activeOccurrences: Record<string, string>; revealDetection: (row: T) => void;
  updateReviewStatus: (id: string, status: Decision) => void;
  updateDetectionCategory: (id: string, value: string, suggested?: boolean) => void;
  startEdit: (row: T) => void; nextOccurrence: (row: T) => void;
  applyDecision: (ids: string[], status: Decision, repeats?: boolean) => void;
  extra?: (item: T, group: T[]) => ReactNode; headingId?: string;
}) {
  const individual = detections.filter(item => item.status === "pending" && item.requires_review).length;
  const bulkAcceptIds = detections.filter(item =>
    item.status === "pending" && !item.requires_review && !item.needsCorrection
  ).map(item => item.id);

    return <>
          <div className="panel-header">
            <h2 id={headingId}>{t("Review detections")}</h2>
            <span className="result-count">{detections.length - unresolvedCount} / {detections.length} {t("reviewed")}</span>
          </div>
          {documentEdited && <p className="selection-hint" role="status">{t("Review the affected detections after editing.")}</p>}
          {reviewError && !editingId && <div className="error" role="alert">{t(reviewError)}</div>}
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
          {individual > 0 && <p role="status" className="selection-hint">
            {t("{0} pending suggestions need individual review. They stay unchanged until accepted.", individual)}
          </p>}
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
                  {extra?.(item, group)}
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

export function DetectionToolbar({ documentLanguage, setDocumentLanguage, loading, categories, analyzed,
  manualDisabled, reviewManually, detectDisabled, detecting, detect, children }: {
  documentLanguage: string; setDocumentLanguage: (value: string) => void; loading: boolean; categories: ReactNode;
  analyzed: boolean; manualDisabled: boolean; reviewManually: () => void; detectDisabled: boolean;
  detecting: boolean; detect: () => void; children?: ReactNode;
}) {
  const documentLanguageControl = <label className="document-language">{t("Document language")}
    <select aria-label={t("Document language")} disabled={loading} value={documentLanguage}
      onChange={event => { setDocumentLanguage(event.target.value); }}>
      <option value="en">{t("English")}</option><option value="fr">Français</option><option value="es">{t("Español")}</option><option value="ar">{t("العربية")}</option>
    </select>
  </label>;
  return <div className="detect-toolbar">
            {documentLanguageControl}
            <details className="category-picker"><summary>{t("Data categories")}</summary>
              {categories}
            </details>
            <button className="secondary-button" disabled={loading || analyzed || manualDisabled}
              onClick={reviewManually}>{t("Review manually")}</button>
            {children}
            <button className="primary detect-button" onClick={detect} disabled={detectDisabled} aria-busy={detecting}>
              {detecting ? t("Detecting…") : t("Detect")}<Icon name="scope" />
            </button>

          </div>;
}
