import { foldedCategories } from "./taxonomy.ts";

export type ReviewItem = {
  id: string; entity_type: string; text: string; start: number; end: number;
  status: "pending" | "accepted" | "rejected"; confidence: number | null;
  needsCorrection?: boolean; requires_review?: boolean;
};
type Decision = ReviewItem["status"];
const MAX_REPEAT_SUGGESTIONS = 200;
export function groupDetections<T extends ReviewItem>(items: T[]): T[][] {
  const groups = new Map<string, T[]>();
  for (const item of items) {
    const key = matchKey(item);
    const group = groups.get(key);
    if (group) group.push(item); else groups.set(key, [item]);
  }
  return [...groups.values()];
}

export function matchKey(item: Pick<ReviewItem, "entity_type" | "text" | "requires_review">): string {
  const value = foldedCategories.has(item.entity_type)
    ? item.text.trim().replace(/\s+/gu, " ").toLowerCase() : item.text.trim();
  return JSON.stringify([item.entity_type, value, !!item.requires_review]);
}
function currentRange(chars: string[], item: ReviewItem): boolean {
  return !item.needsCorrection && Number.isInteger(item.start) && Number.isInteger(item.end)
    && item.start >= 0 && item.start < item.end && item.end <= chars.length
    && chars.slice(item.start, item.end).join("") === item.text;
}
function lowerBound(starts: number[], value: number): number {
  let left = 0, right = starts.length;
  while (left < right) {
    const middle = (left + right) >>> 1;
    if (starts[middle] < value) left = middle + 1; else right = middle;
  }
  return left;
}
function conflictIds(items: ReviewItem[]): Set<string> {
  const conflicts = new Set<string>();
  let previous: ReviewItem | undefined;
  for (const item of [...items].sort((a, b) => a.start - b.start)) {
    if (previous && previous.end > item.start) {
      conflicts.add(previous.id); conflicts.add(item.id);
    }
    if (!previous || item.end > previous.end) previous = item;
  }
  return conflicts;
}

// Review changes only the requested occurrences. Discovery adds pending suggestions.
export function applyReviewDecision(
  source: string, items: ReviewItem[], ids: string[], status: Decision,
  addMissing = false, excluded: Pick<ReviewItem, "start" | "end">[] = [],
): { items: ReviewItem[]; changed: number; added: number; skipped: number; truncated: boolean } {
  const selected = new Set(ids);
  let changed = 0, skipped = 0, added = 0;
  let truncated = false;
  // Rejection and reset never authorize a replacement, even for stale ranges.
  if (status !== "accepted") {
    const next = items.map(item => {
      if (!selected.has(item.id) || item.status === status) return item;
      changed++;
      return { ...item, status };
    });
    return { items: next, changed, added, skipped, truncated };
  }

  const chars = Array.from(source);
  const invalid = new Set<string>();
  const active = items.filter(item => {
    const targeted = selected.has(item.id);
    if (item.status === "rejected" && !targeted) return false;
    const valid = currentRange(chars, item);
    if (!valid && targeted) invalid.add(item.id);
    return valid;
  });
  const conflicts = conflictIds(active);
  const next = items.map(item => {
    if (!selected.has(item.id)) return item;
    if (invalid.has(item.id) || conflicts.has(item.id)) {
      skipped++;
      return item;
    }
    if (item.status === status) return item;
    changed++;
    return { ...item, status };
  });
  if (!addMissing) return { items: next, changed, added, skipped, truncated };

  // Index original ranges, including explicit rejections, so inferred mentions
  // cannot overwrite another category or a per-occurrence exception.
  const occupied = [...items, ...excluded].filter(item => item.end > item.start).sort((a, b) => a.start - b.start);
  const starts = occupied.map(item => item.start);
  let furthest = -1;
  const maxEnds = occupied.map(item => (furthest = Math.max(furthest, item.end)));
  const additions: ReviewItem[] = [];
  const additionStarts: number[] = [];
  const offsets = new Map<number, number>();
  let units = 0, points = 0;
  offsets.set(0, 0);
  for (const char of source) { units += char.length; points++; offsets.set(units, points); }
  const seen = new Set<string>();
  discovery: for (const target of items) {
    if (!selected.has(target.id)) continue;
    const key = matchKey(target);
    if (seen.has(key) || invalid.has(target.id) || conflicts.has(target.id)) continue;
    seen.add(key);
    const escape = (value: string) => value.replace(/[.*+?^$()|[\]{}\\]/g, "\\$&");
    const folded = foldedCategories.has(target.entity_type);
    const pattern = folded ? target.text.trim().split(/\s+/u).map(escape).join("\\s+") : escape(target.text.trim());
    if (!pattern || pattern.length > 2048) continue;
    const expression = new RegExp(pattern, folded ? "giu" : "gu");
    const word = (char: string | undefined) => !!char && /[\p{L}\p{N}\p{M}_]/u.test(char);
    for (const match of source.matchAll(expression)) {
      const start = offsets.get(match.index), end = offsets.get(match.index + match[0].length);
      if (start === undefined || end === undefined) continue;
      if ((word(chars[start]) && word(chars[start - 1])) || (word(chars[end - 1]) && word(chars[end]))) continue;
      const last = lowerBound(starts, end) - 1;
      if (last >= 0 && maxEnds[last] > start) continue;
      const position = lowerBound(additionStarts, start);
      if ((position > 0 && additions[position - 1].end > start)
        || (position < additions.length && additions[position].start < end)) continue;
      if (added === MAX_REPEAT_SUGGESTIONS) { truncated = true; break discovery; }
      const item: ReviewItem = {
        id: crypto.randomUUID(), entity_type: target.entity_type,
        text: match[0], start, end, status: "pending", confidence: null, requires_review: true,
      };
      additions.splice(position, 0, item); additionStarts.splice(position, 0, start);
      added++;
    }
  }
  return { items: [...next, ...additions].sort((a, b) => a.start - b.start), changed, added, skipped, truncated };
}

export function prepareProcessing<T extends ReviewItem>(source: string, items: T[], includePending: boolean, allowPartial = false): T[] {
  const chars = Array.from(source);
  const selected = items.filter(item => item.status === "accepted"
    || (includePending && item.status === "pending" && !item.requires_review && (!item.needsCorrection || !allowPartial)));
  if (!selected.length && !allowPartial) throw new Error("No detections are available for this action.");
  if (selected.some(item => !currentRange(chars, item))) {
    throw new Error("Some detections need correction. Edit or reject those items before processing.");
  }
  if (conflictIds(selected).size) {
    throw new Error("Some selected detections overlap. Correct or reject the conflicting items.");
  }
  return selected.map(item => ({ ...item, status: "accepted" }));
}


const graphemes = new Intl.Segmenter(undefined, { granularity: "grapheme" });

export function manualScalarSelection(value: string, start: number, end: number) {
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || start >= end || end > value.length) return null;
  const segments = graphemes.segment(value);
  if (segments.containing(start)?.index !== start ||
    (end < value.length && segments.containing(end)?.index !== end)) return null;
  return { text: value.slice(start, end), start: Array.from(value.slice(0, start)).length,
    end: Array.from(value.slice(0, end)).length };
}

// Retain decisions only for exact matches, including category and source range.
export function reconcileScan<T extends ReviewItem, U extends Omit<ReviewItem, "id" | "status">>(
  existing: T[], scan: U[], preserve: (previous: T | undefined) => Partial<T>,
) {
  const key = (item: Pick<ReviewItem, "start" | "end" | "entity_type" | "text">) =>
    JSON.stringify([item.start, item.end, item.entity_type, item.text]);
  const prior = new Map(existing.filter(item => !item.needsCorrection).map(item => [key(item), item]));
  const items = scan.map(item => {
    const identity = key(item);
    const previous = prior.get(identity);
    prior.delete(identity);
    return {
      ...item, ...preserve(previous),
      id: previous?.id ?? crypto.randomUUID(),
      status: previous?.status ?? "pending" as const,
      requires_review: item.requires_review || previous?.requires_review,
    };
  });
  return { items, removesWork: [...prior.values()].some(item => item.status !== "pending" || item.confidence === null) };
}
