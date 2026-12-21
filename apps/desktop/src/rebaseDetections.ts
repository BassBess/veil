type ReviewableRange = {
  start: number;
  end: number;
  text: string;
  status: "pending" | "accepted" | "rejected";
  confidence: number | null;
  needsCorrection?: boolean;
  requires_review?: boolean;
};

export type SourceEdit = { start: number; end: number; type: string; previous?: string };
export function captureSourceEdit(input: HTMLTextAreaElement, event: InputEvent): SourceEdit {
  return { start: input.selectionStart, end: input.selectionEnd,
    type: event.isComposing ? "composition" : event.inputType, previous: input.value };
}
const wordCharacter = (character: string | undefined) => !!character && /[\p{L}\p{N}\p{M}_]/u.test(character);

// Native edit positions distinguish identical text on either side of an edit.
function editedRange(previous: string, next: string, edit: SourceEdit) {
  if (!/^(insert|delete)/.test(edit.type) || (edit.previous !== undefined && edit.previous !== previous)) return;
  let { start, end } = edit;
  const lengthChange = next.length - previous.length;
  if (start === end && lengthChange < 0 && edit.type.startsWith("delete")) {
    if (edit.type.endsWith("Backward")) start += lengthChange;
    if (edit.type.endsWith("Forward")) end -= lengthChange;
  }
  const nextEnd = end + lengthChange;
  if (start < 0 || end > previous.length || nextEnd < start
    || previous.slice(0, start) !== next.slice(0, start)
    || previous.slice(end) !== next.slice(nextEnd)) return;
  return [Array.from(previous.slice(0, start)).length, Array.from(previous.slice(0, end)).length,
    Array.from(next.slice(0, nextEnd)).length] as const;
}

// Treat the changed middle as a replacement, using Python-compatible code points.
// Unchanged prefixes/suffixes retain review decisions; ambiguous ranges need review.
export function rebaseDetections<T extends ReviewableRange>(
  previousText: string,
  nextText: string,
  detections: T[],
  options?: { edit?: SourceEdit; requireIndividualReview?: boolean },
): T[] {
  if (previousText === nextText || !detections.length) return detections;
  const before = Array.from(previousText);
  const after = Array.from(nextText);
  let start = 0;
  let oldEnd = before.length;
  let newEnd = after.length;
  const exact = options?.edit && editedRange(previousText, nextText, options.edit);
  let ambiguous = false;
  if (exact) {
    [start, oldEnd, newEnd] = exact;
  } else {
    while (start < before.length && start < after.length && before[start] === after[start]) start++;
    while (oldEnd > start && newEnd > start && before[oldEnd - 1] === after[newEnd - 1]) {
      oldEnd--;
      newEnd--;
    }
    // A second valid alignment can assign the same surviving spelling to
    // a different old occurrence. Clear decisions in the entire ambiguous region.
    let suffix = 0;
    while (suffix < before.length && suffix < after.length
      && before[before.length - 1 - suffix] === after[after.length - 1 - suffix]) suffix++;
    const earliest = Math.min(before.length, after.length) - suffix;
    if (earliest < start) {
      start = earliest;
      ambiguous = true;
    }
  }
  const delta = newEnd - oldEnd;
  const touched = { status: "pending" as const, confidence: null,
    ...(options?.requireIndividualReview && { requires_review: true }) };
  // An edit beside a range can also join it to a different word.
  const joinsPrevious = options?.requireIndividualReview
    && wordCharacter(before[start - 1]) && !wordCharacter(before[start]) && wordCharacter(after[start]);
  const joinsNext = options?.requireIndividualReview
    && wordCharacter(before[oldEnd]) && !wordCharacter(before[oldEnd - 1]) && wordCharacter(after[newEnd - 1]);
  return detections.map((item) => {
    if (item.end <= start && !item.needsCorrection) {
      return joinsPrevious && item.end === start ? { ...item, ...touched } : item;
    }
    if (item.start >= oldEnd && !item.needsCorrection) {
      return {
        ...item, ...(joinsNext && item.start === oldEnd && touched),
        start: item.start + delta, end: item.end + delta,
      };
    }
    if (ambiguous) {
      return { ...item, ...touched, start, end: start, needsCorrection: true };
    }
    // Detached items remain visible until explicitly corrected or rejected.
    if (item.needsCorrection) {
      const anchor = Math.min(item.start <= start ? item.start : item.start >= oldEnd ? item.start + delta : start, after.length);
      return { ...item, start: anchor, end: anchor };
    }
    const nextStart = item.start < start ? item.start : start;
    const nextEnd = item.end > oldEnd ? item.end + delta : newEnd;
    const selectedText = after.slice(nextStart, nextEnd).join("");
    return {
      ...item,
      start: nextStart,
      end: nextEnd,
      text: selectedText.trim() ? selectedText : item.text,
      ...touched,
      needsCorrection: !selectedText.trim(),
    };
  });
}

// Preserve exclusions on unrelated edits. Never reuse an exclusion on changed text.
export function rebaseExclusions<T extends Pick<ReviewableRange, "start" | "end" | "text">>(
  before: string, after: string, rows: T[], edit?: SourceEdit,
): T[] {
  if (!rows.length || before === after) return rows;
  const ranges = rows.map(({ start, end, text }) => ({
    start, end, text, status: "accepted" as const, confidence: null,
  }));
  return rebaseDetections<ReviewableRange>(before, after, ranges, { edit, requireIndividualReview: true })
    .flatMap(({ start, end, status }, index) => status === "accepted" ? [{ ...rows[index], start, end }] : []);
}
