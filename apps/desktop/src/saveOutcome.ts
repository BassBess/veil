export type SaveOutcome = "cancelled" | "saved" | "saved_open_failed" | "saved_sync_failed";
export const exportOutcomes: Record<SaveOutcome, string> = {
  cancelled: "Export cancelled.",
  saved: "File saved.",
  saved_open_failed: "File saved. Veil could not open it automatically.",
  saved_sync_failed: "File saved, but Veil could not sync the destination folder.",
};

