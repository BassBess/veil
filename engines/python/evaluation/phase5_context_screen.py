"""Content-free marked-occurrence classification screen on fictional development cases."""
import argparse
from collections import Counter
import json
from pathlib import Path
from time import monotonic

from veil_engine.components import Capability
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions
from veil_engine.semantic_specs import ADAPTER
from veil_engine.service import offline

# These are development examples. The marked phrase occurs once per input;
# paired examples share the same sentence and move only the marked target.
CASES = {
    "en": [
        ("Taylor reviewed the drawings before flying to Taylor.", "Taylor", 0, "person"),
        ("Taylor reviewed the drawings before flying to Taylor.", "Taylor", 1, "location"),
        ("Juniper Systems shipped equipment for the workshop.", "Juniper Systems", 0, "organization"),
        ("A juniper grew near the workshop entrance.", "juniper", 0, "ordinary"),
        ("The entry was signed by Robin Bell.", "Robin Bell", 0, "person"),
        ("The note merely says Robin.", "Robin", 0, "unknown"),
    ],
    "fr": [
        ("Marine a terminé son rapport avant de partir pour Marine.", "Marine", 0, "person"),
        ("Marine a terminé son rapport avant de partir pour Marine.", "Marine", 1, "location"),
        ("Rivage Systèmes a envoyé les pièces au cabinet.", "Rivage Systèmes", 0, "organization"),
        ("Le rivage est resté désert après la tempête.", "rivage", 0, "ordinary"),
        ("La lettre était signée par Léa Aubin.", "Léa Aubin", 0, "person"),
        ("Le message contient simplement le mot Marine.", "Marine", 0, "unknown"),
    ],
    "es": [
        ("Victoria firmó el documento antes de viajar a Victoria.", "Victoria", 0, "person"),
        ("Victoria firmó el documento antes de viajar a Victoria.", "Victoria", 1, "location"),
        ("Horizonte Equipos envió la documentación.", "Horizonte Equipos", 0, "organization"),
        ("El horizonte se veía desde la ventana.", "horizonte", 0, "ordinary"),
        ("El informe fue firmado por Beatriz Rojas.", "Beatriz Rojas", 0, "person"),
        ("La nota solo dice Victoria.", "Victoria", 0, "unknown"),
    ],
    "ar": [
        ("وقّع سامر التقرير قبل أن يسافر إلى طرابلس.", "سامر", 0, "person"),
        ("وقّع سامر التقرير قبل أن يسافر إلى طرابلس.", "طرابلس", 0, "location"),
        ("أرسلت شركة النخيل النسخة الأخيرة.", "شركة النخيل", 0, "organization"),
        ("زُرعت شجرة نخيل قرب الباب.", "نخيل", 0, "ordinary"),
        ("وصلت رسالة من دانية عادل.", "دانية عادل", 0, "person"),
        ("وردت كلمة علي وحدها في المذكرة.", "علي", 0, "unknown"),
    ],
}
CHOICES = {
    "person": "The marked phrase refers to a named person.",
    "organization": "The marked phrase refers to a named company or organization.",
    "location": "The marked phrase names a geographic place.",
    "ordinary": "The marked phrase is ordinary text without a named referent.",
    "unknown": "The passage does not resolve how the marked phrase is used.",
}


def evaluate(model):
    reports = {}
    for prompting in ("inline_marks", "target_and_context"):
        per_language = {}
        for language, examples in CASES.items():
            pairs = Counter()
            high_errors = 0
            for text, target, occurrence, expected in examples:
                hits = [i for i in range(len(text)) if text.startswith(target, i)]
                start = hits[occurrence]
                end = start + len(target)
                marked = text[:start] + "[TARGET]" + target + "[/TARGET]" + text[end:]
                if prompting == "target_and_context":
                    marked = f"Classify the marked phrase «{target}» using its occurrence in this passage.\n{marked}"
                prediction = model.classify_text(marked,
                    {"referent": {"labels": CHOICES, "multi_label": False}}, include_confidence=True)
                guess = prediction.get("referent", {})
                actual = guess.get("label", "unknown")
                pairs[expected + " -> " + actual] += 1
                high_errors += actual != expected and guess.get("confidence", 0) >= .8
            per_language[language] = {"count": len(examples), "confusion": dict(pairs),
                                      "high_raw_score_wrong": high_errors}
        reports[prompting] = per_language
    return reports


def main(args):
    offline()
    store = Store(args.library)
    model = next(item for item in store.installed() if any(spec["adapter"] == ADAPTER for spec in item["adapters"]))
    started = monotonic()
    with ModelSessions() as sessions:
        loaded = sessions.load(store, model["id"])
        with loaded.research_adapters() as adapters:
            result = evaluate(adapters[Capability.DETECT].model)
    print(json.dumps({"model": model["id"], "elapsed_seconds": round(monotonic() - started, 3),
                      "scope": "fictional development; no fit or probability calibration", "variants": result}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("library", type=Path, help="disposable research library copy")
    main(parser.parse_args())
