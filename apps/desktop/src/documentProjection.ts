import type { ReviewItem } from "./reviewActions.ts";

export type Replacement = Pick<ReviewItem, "start" | "end" | "text"> & { replacement: string };
export type DocumentOccurrence = ReviewItem & { pseudonym?: string };
export type TextSelection = Pick<ReviewItem, "start" | "end" | "text">;

type Highlight = { id: string; start: number; end: number };
type Piece = { text: string; id?: string; start?: number };

function pieces(text: string, highlights: Highlight[]): Piece[] {
  const result: Piece[] = [];
  let cursor = 0;
  for (const { id, start, end } of highlights) {
    if (start > cursor) result.push({ text: text.slice(cursor, start) });
    result.push({ id, start, text: text.slice(start, end) });
    cursor = end;
  }
  if (cursor < text.length) result.push({ text: text.slice(cursor) });
  return result;
}

export function documentProjection(source: string, items: DocumentOccurrence[], output?: {
  text: string; replacements: Replacement[]; bracketed_pseudonyms?: boolean;
}) {
  const assigned = new Map<string, string>();
  const groups = new Map<string, string[]>();
  if (!items.length) {
    return { original: pieces(source, []), result: pieces(output?.text ?? "", []), assigned, groups };
  }
  // Detection and Vault positions count Unicode scalars. DOM ranges use UTF-16.
  const offsets = [0];
  let units = 0;
  for (const char of source) {
    units += char.length;
    offsets.push(units);
  }
  const active: Highlight[] = [];
  const rejected: Highlight[] = [];
  const byStart = new Map<number, DocumentOccurrence>();
  for (const item of [...items].sort((a, b) => a.start - b.start)) {
    const start = offsets[item.start];
    const end = offsets[item.end];
    if (item.needsCorrection || start === undefined || end === undefined || end <= start
        || source.slice(start, end) !== item.text) continue;
    const highlight = { id: item.id, start, end };
    if (item.status === "rejected") rejected.push(highlight);
    else {
      if (start >= (active.at(-1)?.end ?? 0)) active.push(highlight);
      if (item.status === "accepted") byStart.set(item.start, item);
    }
  }
  let nextActive = 0;
  const visibleRejected: Highlight[] = [];
  for (const item of rejected) {
    while (active[nextActive]?.end <= item.start) nextActive++;
    if ((active[nextActive]?.start ?? Infinity) >= item.end
        && (visibleRejected.at(-1)?.end ?? 0) <= item.start) visibleRejected.push(item);
  }
  const original = pieces(source, [...active, ...visibleRejected].sort((a, b) => a.start - b.start));

  if (!output) return { original, result: [], assigned, groups };

  let sourceEnd = 0, outputEnd = 0;
  const replacements: Highlight[] = [];
  for (const replacement of output.replacements) {
    const sourceStart = offsets[replacement.start];
    const item = byStart.get(replacement.start);
    const start = outputEnd + sourceStart - sourceEnd;
    outputEnd = start + replacement.replacement.length;
    sourceEnd = offsets[replacement.end];
    if (!item || item.end !== replacement.end || item.text !== replacement.text
        || output.text.slice(start, outputEnd) !== replacement.replacement) continue;
    replacements.push({ id: item.id, start, end: outputEnd });
    const displayed = replacement.replacement;
    const token = output.bracketed_pseudonyms && displayed.startsWith("[") && displayed.endsWith("]")
      ? displayed.slice(1, -1) : displayed;
    assigned.set(item.id, token);
    const group = groups.get(token);
    if (group) group.push(item.id);
    else groups.set(token, [item.id]);
  }
  return { original, result: pieces(output.text, replacements), assigned, groups };
}
