import type { EngineStatus } from "./EnginePanel";

export type InferenceReadiness = { available: boolean; detail: string; offerSetup: boolean };

export function inferenceReadiness(status: EngineStatus | null, language: string): InferenceReadiness {
  if (!status) return { available: false, detail: "", offerSetup: false };
  const profile = status.profiles.find((entry) => entry.id === status.active_profile);
  const legacyAvailable = status.runtime_capabilities?.legacy?.languages[language] === true;
  if (!profile) {
    return legacyAvailable
      ? { available: true, detail: "Existing language detection is available. No inference profile is active.", offerSetup: true }
      : { available: false, detail: "Automatic detection needs the local models and an active profile for this language. Manual review is available.", offerSetup: true };
  }
  if (!profile.languages.includes(language)) {
    return { available: false, detail: "The active profile does not support this document language. Choose another language or profile.", offerSetup: true };
  }
  const tracer = profile.steps.some(step => step.component === "veil-tracer-79");
  if (tracer && status.tracer_pack?.runtime_ready !== true) {
    return { available: false, detail: "The optional Tracer runtime is missing. Open Profiles for setup or select Veil Default v1.", offerSetup: true };
  }
  if (tracer && !status.tracer_pack?.ready) {
    return { available: false, detail: "Verify or download the shared Tracer package in Profiles, or select Veil Default v1.", offerSetup: true };
  }
  const selectedModels = profile.steps.filter((step) => step.component.startsWith("model:"));
  if (selectedModels.some((step) => !status.models.some((model) =>
    model.id === step.component.slice(6) && model.execution_status === "compatible"))) {
    return { available: false, detail: "A model required by the active profile is unavailable. Check its status in Inference. Manual review is available.", offerSetup: true };
  }
  const usesLanguageData = profile.legacy_nlp || profile.steps.some((step) => step.component === "local-traditional-ner");
  if (usesLanguageData && !legacyAvailable) {
    return { available: false, detail: "This profile needs language data that is missing on this computer. Choose another profile or review manually.", offerSetup: true };
  }
  if (tracer) {
    return { available: true, detail: "", offerSetup: false };
  }
  if (selectedModels.length) {
    return { available: true, detail: "", offerSetup: false };
  }
  return { available: true, detail: "This profile uses local recognizers without an installed library model.", offerSetup: true };
}
