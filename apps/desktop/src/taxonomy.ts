import taxonomy from "../../../engines/python/veil_engine/entities.json" with { type: "json" };

export const privacyCategories = taxonomy.map(({ code, ...details }) => ({ ...details, value: code }));
export const categoryGroups = [...new Set(taxonomy.map(category => category.group))];
export const categoryLabels = new Map(taxonomy.map(category => [category.code, category.label]));
export const foldedCategories = new Set(taxonomy.filter(category => category.fold_identity || ["STREET_ADDRESS", "INDIRECT_IDENTIFIER"].includes(category.code)).map(category => category.code));
export const categoryStorage = "veil.detectionCategories.v3";
export const previousCategoryStorage = ["veil.detectionCategories.v2", "veil.detectionCategories"];

const builtinCodes = privacyCategories.map(category => category.value);
const customCode = /^CUSTOM_[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$/;

export type CategoryPreferences = {
  selected: string[];
  custom: Record<string, boolean>;
  includeNewCustom: boolean;
};

function parsePreference(value: string | null): unknown {
  try { return JSON.parse(value ?? "null"); }
  catch { return null; }
}

export function restoreCategoryPreferences(current: string | null, ...previous: (string | null)[]): CategoryPreferences {
  const saved = parsePreference(current);
  if (saved && typeof saved === "object" && "selected" in saved && Array.isArray(saved.selected)
    && "includeNewCustom" in saved && typeof saved.includeNewCustom === "boolean") {
    const selected = saved.selected;
    const entries = "custom" in saved && saved.custom && typeof saved.custom === "object"
      ? Object.entries(saved.custom) : [];
    return {
      selected: builtinCodes.filter(code => selected.includes(code)),
      custom: Object.fromEntries(entries.filter(([code, enabled]) => customCode.test(code) && typeof enabled === "boolean")),
      includeNewCustom: saved.includeNewCustom,
    };
  }

  // Earlier versions stored an exact list. Even the old default can represent
  // a deliberate choice, so new built-in codes stay off for migrated preferences.
  const legacy = previous.map(parsePreference).find(Array.isArray);
  return {
    selected: legacy ? builtinCodes.filter(code => legacy.includes(code)) : [...builtinCodes],
    custom: {},
    includeNewCustom: true,
  };
}

export function enabledCategories(preferences: CategoryPreferences, availableCustom: string[]): string[] {
  return [...preferences.selected, ...availableCustom.filter(code => preferences.custom[code] ?? preferences.includeNewCustom)];
}

export function setAllCategories(enabled: boolean): CategoryPreferences {
  return { selected: enabled ? [...builtinCodes] : [], custom: {}, includeNewCustom: enabled };
}

export function toggleCategorySelection(preferences: CategoryPreferences, values: string[]): CategoryPreferences {
  const enabled = !values.every(code => preferences.selected.includes(code)
    || customCode.test(code) && (preferences.custom[code] ?? preferences.includeNewCustom));
  const selected = new Set(preferences.selected);
  const custom = { ...preferences.custom };
  for (const code of values) {
    if (customCode.test(code)) {
      custom[code] = enabled;
    } else if (enabled) {
      selected.add(code);
    } else {
      selected.delete(code);
    }
  }
  return { ...preferences, selected: [...selected], custom };
}
