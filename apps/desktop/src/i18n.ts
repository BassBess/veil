import french from "./fr.json" with { type: "json" };

export type Language = "en" | "fr";
const key = "veil.interfaceLanguage";
const messages: Record<string, string> = french;

function initialLanguage(): Language {
  try {
    const saved = localStorage.getItem(key);
    if (saved === "fr" || saved === "en") return saved;
  } catch { /* Storage may be disabled. */ }
  return globalThis.navigator?.language?.split("-")[0] === "fr" ? "fr" : "en";
}

export let language = initialLanguage();

export function changeLanguage(next: Language) {
  language = next;
  try { localStorage.setItem(key, next); } catch { /* Keep this session's choice. */ }
}

// Only translate interface strings. Interpolated document values are always literal.
export function t(source: string, ...values: unknown[]): string {
  const text = language === "fr" && Object.hasOwn(messages, source) ? messages[source] : source;
  return values.length ? text.replace(/\{(\d+)\}/g, (_, index) => String(values[Number(index)])) : text;
}
