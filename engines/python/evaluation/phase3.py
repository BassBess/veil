"""Compare local Veil revisions on fixed cohorts without touching installed data."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
from statistics import median, quantiles
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from compare import heldout, prf, score

MODES = {"legacy": (), "rules": (), "horizon": ("horizon",), "nym": ("nym",),
         "combined": ("horizon", "nym")}
MAPA_TYPES = {"PERSON": "PERSON", "ORGANISATION": "ORGANIZATION", "ADDRESS": "STREET_ADDRESS",
              "DATE": "DATE_TIME", "AMOUNT": "AMOUNT"}


def mapa_sentences(path):
    """Reconstruct token-spaced MAPA text with the source BIO policy and offsets."""
    cohorts = defaultdict(list)
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        language = row["language"]
        if language not in {"en", "fr", "es"}:
            continue
        identifier = f'mapa-{row["file_name"]}-{row["sentence_number"]}'
        gold = []
        cursor = 0
        active = None
        for token, tag in zip(row["tokens"], row["coarse_grained"], strict=True):
            end = cursor + len(token)
            boundary, _, raw = tag.partition("-")
            if boundary == "O":
                active = None
            elif active and boundary == "I" and active["type"] == MAPA_TYPES[raw]:
                active["end"] = end
            else:
                active = {"start": cursor, "end": end, "type": MAPA_TYPES[raw]}
                gold.append(active)
            cursor = end + 1
        cohorts[language, bool(gold)].append({"id": identifier, "lang": language, "gold": gold,
                                               "text": " ".join(row["tokens"])})
    for (_, positive), rows in sorted(cohorts.items()):
        yield from sorted(rows, key=lambda row: sha256(row["id"].encode()).digest())[:24 if positive else 8]


def spans(items, field):
    return {(item["start"], item["end"], item[field]) for item in items}


def chars(bounds):
    return {i for start, end, *_ in bounds for i in range(start, end)}


class Results:
    def __init__(self):
        self.metrics = defaultdict(lambda: [0, 0, 0])
        self.categories = defaultdict(lambda: [0, 0, 0])
        self.counts = Counter()
        self.latency = []
        self.samples = []
        self.model_calls = 0

    def record(self, gold, predictions, error):
        truth = spans(gold, "type")
        found = spans(predictions, "entity_type")
        exact_truth = {(a, b) for a, b, _ in truth}
        exact_found = {(a, b) for a, b, _ in found}
        expected, detected = chars(truth), chars(found)
        for name, a, b in (("exact", exact_truth, exact_found), ("strict", truth, found),
                           ("character", expected, detected)):
            self.add(self.metrics[name], score(a, b))
        expected_types = defaultdict(set)
        detected_types = defaultdict(set)
        for a, b, code in truth:
            expected_types[code].add((a, b))
        for a, b, code in found:
            detected_types[code].add((a, b))
        for code in expected_types.keys() | detected_types.keys():
            self.add(self.categories[code], score(expected_types[code], detected_types[code]))
        self.counts.update(documents=1, sensitive_documents=bool(expected),
                           fully_protected=bool(expected and not error and expected <= detected),
                           failed=bool(error), timed_out=bool(error and ("budget" in error.lower() and
                                          "latency" in error.lower() or "timed out" in error.lower())),
                           incorrect_categories=len(exact_truth & exact_found) - len(truth & found))
        for start, end, _ in truth:
            covered = sum(i in detected for i in range(start, end))
            self.counts["partial"] += 0 < covered < end - start
            self.counts["fragmented"] += sum(a < end and start < b for a, b in exact_found) > 1

    @staticmethod
    def add(target, triple):
        for i, count in enumerate(triple):
            target[i] += count

    def timing(self, elapsed, metrics):
        self.latency.append(elapsed)
        self.samples.extend(item["memory_bytes"] for item in metrics if item["memory_bytes"] is not None)
        self.model_calls += sum(item["model_calls"] for item in metrics)

    def report(self):
        return {**{name: prf(triple) for name, triple in self.metrics.items()},
                "categories_strict": {code: prf(triple) for code, triple in sorted(self.categories.items())},
                "counts": dict(self.counts), "timing_observations": len(self.latency),
                "median_ms": median(self.latency) if self.latency else None,
                "p95_ms": quantiles(self.latency, n=20, method="inclusive")[-1] if len(self.latency) >= 20 else None,
                "sampled_rss_mib": max(self.samples, default=0) / 1024**2,
                "model_calls": self.model_calls}


def evaluate(engine, rows, repeats, details, error_type):
    results = defaultdict(Results)
    for repeat in range(repeats):
        for row in rows:
            error = None
            started = perf_counter()
            try:
                found = engine.dispatch({"action": "detect", "language": row["lang"],
                                         "text": row["text"]})["detections"]
            except error_type as exc:
                found, error = [], str(exc)
            elapsed = (perf_counter() - started) * 1000
            metrics = engine.last_run["metrics"] if engine.last_run else []
            for group in ("all", row["lang"]):
                if not repeat:
                    results[group].record(row["gold"], found, error)
                results[group].timing(elapsed, metrics)
            if details is not None:
                # Keep predictions and offsets for local investigation. Omit document text.
                print(json.dumps({"id": row["id"], "lang": row["lang"], "repeat": repeat,
                                  "gold": row["gold"], "detections": [
                                      {k: v for k, v in span.items() if k != "text"} for span in found],
                                  "error": error, "elapsed_ms": elapsed, "components": metrics},
                                 ensure_ascii=False), file=details)
    return {group: stats.report() for group, stats in results.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Directory containing veil_engine")
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--diagnostic", type=Path, required=True, help="Directory containing the four fixed JSONL files")
    parser.add_argument("--heldout", type=Path, nargs="*", default=[])
    parser.add_argument("--mapa-test", type=Path, help="Optional local MAPA test.jsonl for independent legal text")
    parser.add_argument("--mode", choices=MODES, required=True)
    parser.add_argument("--fusion", default="exact-span")
    parser.add_argument("--generator")
    parser.add_argument("--classifier")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--details", type=Path, required=True, help="New private JSONL results file")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    os.umask(0o077)
    sys.path.insert(0, str(args.source.resolve()))
    from veil_engine.components import EngineError
    from veil_engine.model_store import Store
    from veil_engine.service import Engine, offline

    started = perf_counter()
    offline()
    diagnostic = list(heldout([args.diagnostic / f"{lang}.jsonl" for lang in ("en", "fr", "es", "ar")], 1))
    if len(diagnostic) != 4 or any(len(row["gold"]) != 40 for row in diagnostic):
        parser.error("Expected four monolingual documents with 40 gold spans each")
    with TemporaryDirectory(prefix="veil-phase3-") as sandbox, args.details.open("x", encoding="utf-8") as details:
        root = Path(sandbox)
        with sqlite3.connect((args.library.resolve() / "engine.sqlite3").as_uri() + "?mode=ro", uri=True) as live:
            with sqlite3.connect(root / "engine.sqlite3") as target:
                live.backup(target)
        shutil.copytree(args.library / "models", root / "models")
        setup_ms = (perf_counter() - started) * 1000
        started = perf_counter()
        engine = Engine(Store(root))
        engine.profiles.activate(None)
        if args.mode != "legacy":
            models = {key: model["id"] for model in engine.store.installed() for key in ("horizon", "nym")
                      if key in model["name"].lower() and
                      (key != "nym" or any("int8/" in path for path in model["files"]))}
            steps = [("model:" + models[key], "span_detection") for key in MODES[args.mode]]
            if args.generator:
                steps.append((args.generator, "candidate_generation"))
            if args.classifier:
                steps.append((args.classifier, "contextual_classification"))
            steps += [(args.fusion, "detection_fusion"), ("veil-ranking", "entity_ranking")]
            profile = engine.profiles.save({"schema": 1, "name": "Phase 3 evaluation", "policy": "static",
                                            "budget": {}, "legacy_nlp": False, "languages": ["en", "fr", "es", "ar"],
                                            "steps": [{"component": component, "capability": capability}
                                                      for component, capability in steps]})
            engine.profiles.activate(profile["id"])
        activation_ms = (perf_counter() - started) * 1000

        # Time the first detection separately. Include its accuracy in the fixed cohort,
        # and run sufficient additional observations for warm p95.
        cold = evaluate(engine, diagnostic[:1], 1, None, EngineError)["all"]
        result = {"mode": args.mode, "fusion": args.fusion, "generator": args.generator,
                  "classifier": args.classifier, "catalog_copy_ms": setup_ms,
                  "activation_ms": activation_ms, "first_detection_ms": cold["median_ms"]}
        result["diagnostic"] = evaluate(engine, diagnostic, args.repeats, details, EngineError)
        for path in args.heldout:
            result[path.stem] = evaluate(engine, list(heldout([path], 12)), 1, details, EngineError)
        if args.mapa_test:
            result["mapa_test"] = evaluate(engine, list(mapa_sentences(args.mapa_test)), 1, details, EngineError)
        print(json.dumps(result))


if __name__ == "__main__":
    main()
