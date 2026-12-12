"""Matched CPU comparisons with aggregate-only checkpoints and results."""

import argparse
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from math import ceil
from pathlib import Path
import platform
from statistics import median
import subprocess
from time import perf_counter, process_time

import numpy as np

from evaluation.phase7 import package_versions, setup_profiles, write_report
from evaluation.phase7_candidates import memory
from evaluation.realworld_metrics import char_counts, counts, prf, union
from evaluation.semantic_cohorts import SEED, SCHEDULE, TAB_PREDICTION_TYPES, digest, load
from evaluation.semantic_head import extract, probabilities
from evaluation.semantic_models import ASSETS, REVISIONS, Encoder, privacy_filter, specialist
from veil_engine import pipeline
from veil_engine.components import EngineError, algorithms
from veil_engine.controller import memory_bytes
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions, OnnxRuntime


BASE = ("core", "v1", "v1-roles", "horizon", "nym")
ADDITIONS = {"opf": ("core", "v1", "horizon", "nym"),
             "yalen": ("core", "v1", "horizon", "nym"),
             "head": ("core", "v1", "v1-roles")}


def project(types):
    return {(a, b, TAB_PREDICTION_TYPES.get(label, label)) for a, b, label in types}


def measure(row, predicted, quick, cohort):
    gold = {(a, b, label) for a, b, label, _ in row["gold"]}
    if any(not 0 <= a < b <= len(row["text"]) for a, b, _ in predicted | quick):
        raise ValueError("Model returned an invalid source offset")
    masked = union(predicted)
    gold_union = union(gold)
    char = char_counts(gold_union, masked)
    metrics = {
        "character": char,
        "exact": counts({(a, b) for a, b, _ in gold}, {(a, b) for a, b, _ in predicted}),
        "quick_character": char_counts(gold_union, union(quick)),
    }
    if cohort.startswith("tab-"):
        metrics["typed_exact"] = counts(gold, project(predicted))
        individual = [char_counts(union(labels), masked) for labels in row["annotators"]]
        metrics["tab_annotator_character"] = [sum(items) for items in zip(*individual)]
    if cohort.startswith("spia-"):
        metrics["typed_exact"] = counts(gold, project(predicted))
    if cohort == "challenge":
        metrics["typed_exact"] = counts(gold, predicted)
    for label in sorted({policy for *_, policy in row["gold"]}):
        chars = char_counts(union((a, b) for a, b, _, policy in row["gold"] if policy == label), masked)
        metrics[f"coverage:{label}"] = [chars[0], 0, chars[2]]
    return {"metrics": metrics, "complete_positive": bool(gold) and char[2] == 0,
            "negative": not gold, "negative_masked": not gold and bool(masked),
            "review_suggestions": len(predicted - quick)}


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        for metric, value in row["metrics"].items():
            groups[metric].append(value)
    warm = sorted(row["ms"] for row in rows[1:])
    result = {key: prf([sum(values) for values in zip(*group)]) for key, group in groups.items()}
    result.update(documents=len(rows), errors=dict(Counter(row["error"] for row in rows if row["error"])),
                  complete_positive=sum(row["complete_positive"] for row in rows),
                  negative_documents=sum(row["negative"] for row in rows),
                  negative_masked=sum(row["negative_masked"] for row in rows),
                  review_suggestions=sum(row["review_suggestions"] for row in rows),
                  first_ms=rows[0]["ms"], warm_median_ms=median(warm) if warm else None,
                  warm_p95_ms=warm[ceil(.95 * len(warm)) - 1] if warm else None,
                  cpu_seconds=sum(row["cpu"] for row in rows),
                  sampled_process_bytes=max((row["memory"] or 0 for row in rows), default=0))
    return result


def paired_delta(base, other):
    if len(base) != len(other) or not base:
        return None
    rng = np.random.default_rng(711)
    x = np.asarray([row["metrics"]["character"] for row in base])
    y = np.asarray([row["metrics"]["character"] for row in other])
    draws = rng.integers(len(x), size=(1000, len(x)))
    a, b = x[draws].sum(axis=1), y[draws].sum(axis=1)

    def f1(values):
        double = values[:, 0] * 2
        return np.divide(double, double + values[:, 1] + values[:, 2],
                         out=np.zeros(len(values)), where=values.sum(axis=1) > 0)

    return np.quantile(f1(b) - f1(a), [.025, .975]).tolist()


def serializable_results(results):
    summary = {name: summarize(rows) for name, rows in results.items()}
    if "v1" in results:
        for name, rows in results.items():
            if name != "v1":
                summary[name]["paired_document_bootstrap_f1_delta_vs_v1_95pct"] = paired_delta(results["v1"], rows)
    return summary


def sliced_results(results, key):
    subsets = defaultdict(dict)
    for name, rows in results.items():
        for value in sorted({row[key] for row in rows}):
            subsets[value][name] = [row for row in rows if row[key] == value]
    return {value: serializable_results(runs) for value, runs in subsets.items()}


def apply_research_model(name, model, head, threshold, text):
    if name == "head":
        offsets, distribution = probabilities(model, head, text)
        return extract(text, offsets, distribution, threshold)
    if name == "opf":
        return privacy_filter(model, text)
    return specialist(model, text)


def mask_copy(text, spans):
    chars = list(text)
    for start, end in union(spans):
        chars[start:end] = [char if char in "\r\n" else " " for char in chars[start:end]]
    return "".join(chars)


def official_tab(assets, masks):
    source = assets / "tab-pinned" / "evaluation.py"
    if digest(source) != "4a58863d647cfc3845056b3d63db9348a6adc1384de6ed28e7fd9df224f533ca":
        raise ValueError("TAB official scorer checksum differs from the pinned repository")
    spec = spec_from_file_location("tab_publisher_evaluation", source)
    publisher = module_from_spec(spec)
    spec.loader.exec_module(publisher)
    with redirect_stdout(StringIO()):
        gold = publisher.GoldCorpus(str(source.with_name("echr_test.json")), spacy_model="en_core_web_sm")
        return {key: publisher.evaluate(gold, [publisher.MaskedDocument(doc, spans) for doc, spans in entries],
                                        rounding=6) for key, entries in masks.items() if entries}


def run(args):
    offline()
    requested = args.models.split(",") if args.models else []
    base = args.profiles.split(",") if args.profiles else []
    if set(base) - set(BASE) or set(requested) - ADDITIONS.keys():
        raise ValueError("Unknown benchmark profile or model")
    report = {
        "schema": 1, "cohort": args.cohort, "sampling_seed": SEED, "threads": args.threads,
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "sources": {filename: digest(Path(__file__).with_name(filename)) for filename in
                    ("semantic_bench.py", "semantic_cohorts.py", "semantic_models.py", "semantic_head.py")},
        "veil_pipeline_sha256": digest(Path(pipeline.__file__)),
        "environment": platform.platform(), "packages": package_versions(),
        "trace_enabled": False,
        "profiles": base, "new_models": {key: REVISIONS["minilm" if key == "head" else key] for key in requested},
        "model_assets": {key: ASSETS["minilm" if key == "head" else key] for key in requested},
        "metric_policy": "character union and exact spans, separate cohort policies; new model suggestions are review only",
        "status": "running",
    }
    rows, report["dataset_sha256"] = load(args.assets, args.cohort, None if args.max_characters else args.count)
    if args.max_characters:
        rows = [row for row in rows if len(row["text"]) <= args.max_characters][:args.count]
        report["maximum_source_characters"] = args.max_characters
    report["scheduled_documents"] = len(rows)
    models = {name: Encoder(args.assets, "minilm" if name == "head" else name, args.threads,
                            legacy_tokenizer=args.legacy_tokenizer)
              for name in requested}
    report["model_verify_and_load_ms"] = {key: model.cold_ms for key, model in models.items()}
    report["residual"] = args.residual
    report["memory"] = args.memory
    head = None
    if "head" in models:
        with np.load(args.head, allow_pickle=False) as artifact:
            head = dict(artifact)
        report["head_sha256"] = digest(args.head)
        report["head_threshold"] = args.threshold
    results = defaultdict(list)
    official_masks = defaultdict(list)
    with Store(args.catalog) as store, ModelSessions(runtime=OnnxRuntime(intra_op_threads=args.threads)) as sessions:
        registry = algorithms()
        profiles, installed = setup_profiles(store, registry)
        if set(base) - profiles.keys():
            raise ValueError("Requested profiles need the verified pinned Veil catalog")
        report["veil_models"] = [{k: model[k] for k in ("id", "name", "version", "files")} for model in installed]
        report["profile_configs"] = {name: profiles[name] for name in base}
        for index, row in enumerate(rows):
            predictions = {}
            timings = {}
            v1_hits = []
            for name in base + requested:
                start, cpu_start = perf_counter(), process_time()
                error = None
                if name in base:
                    try:
                        hits = pipeline.run_detection(row["text"], None, row["language"], profile=profiles[name],
                                                      store=store, sessions=sessions, registry=registry)["detections"]
                    except EngineError as exc:
                        hits, error = [], exc.code
                    spans = {(h["start"], h["end"], h["entity_type"]) for h in hits}
                    quick = {(h["start"], h["end"], h["entity_type"]) for h in hits if not h.get("requires_review")}
                    if any(row["text"][h["start"]:h["end"]] != h["text"] for h in hits):
                        raise ValueError("Veil returned a span that differs from the source")
                    if name == "v1":
                        v1_hits = hits
                else:
                    spans = apply_research_model(name, models[name], head, args.threshold, row["text"])
                    quick = set()
                timings[name] = ((perf_counter() - start) * 1000, process_time() - cpu_start, memory_bytes(), error)
                predictions[name] = (spans, quick)
            for name in requested:
                for primary in ADDITIONS[name]:
                    if primary not in predictions:
                        continue
                    key = f"{primary}+{name}"
                    spans, quick = predictions[primary]
                    predictions[key] = (spans | predictions[name][0], quick)
                    a, b = timings[primary], timings[name]
                    timings[key] = (a[0] + b[0], a[1] + b[1], max(a[2] or 0, b[2] or 0), a[3] or b[3])
            if len(requested) > 1:
                for primary in ("core", "v1"):
                    if primary not in predictions:
                        continue
                    parts = [primary, *requested]
                    key = "+".join(parts)
                    proposed = set().union(*(predictions[part][0] for part in parts))
                    predictions[key] = (proposed, predictions[primary][1])
                    timings[key] = (sum(timings[part][0] for part in parts),
                                    sum(timings[part][1] for part in parts),
                                    max(timings[part][2] or 0 for part in parts), timings[primary][3])
            if args.memory and "v1" in predictions:
                start, cpu_start = perf_counter(), process_time()
                discovered = memory(row["text"], row["language"], v1_hits, surnames=True)
                new = {(item["start"], item["end"], item["entity_type"]) for item in discovered}
                spans, quick = predictions["v1"]
                predictions["v1+mention-memory"] = (spans | new, quick)
                elapsed, cpu, ram, error = timings["v1"]
                timings["v1+mention-memory"] = (elapsed + (perf_counter() - start) * 1000,
                                                cpu + process_time() - cpu_start, ram, error)
            if args.residual and args.residual in models and "v1" in predictions:
                start, cpu_start = perf_counter(), process_time()
                spans, quick = predictions["v1"]
                masked = mask_copy(row["text"], quick)
                raw = apply_research_model(args.residual, models[args.residual], head, args.threshold, masked)
                extra = {hit for hit in raw if all(hit[1] <= a or hit[0] >= b for a, b in union(quick))}
                key = f"v1+residual-{args.residual}"
                predictions[key] = (spans | extra, quick)
                elapsed, cpu, ram, error = timings["v1"]
                timings[key] = (elapsed + (perf_counter() - start) * 1000,
                                cpu + process_time() - cpu_start, max(ram or 0, memory_bytes() or 0), error)
            for name, (spans, quick) in predictions.items():
                scored = measure(row, spans, quick, args.cohort)
                length = len(row["text"])
                scored["language"] = row["language"]
                scored["length_bin"] = ("le-2048" if length <= 2048 else
                                        "2049-8192" if length <= 8192 else "gt-8192")
                scored.update(zip(("ms", "cpu", "memory", "error"), timings[name], strict=True))
                results[name].append(scored)
                if args.official_tab:
                    official_masks[name].append((row["official_id"], union(spans)))
            if (index + 1) % 8 == 0:
                print(f"{args.cohort}: {index + 1}/{len(rows)}", flush=True)
                report["runs"] = serializable_results(results)
                write_report(args.output, report)
    report["status"] = "complete"
    report["runs"] = serializable_results(results)
    report["length_slices"] = sliced_results(results, "length_bin")
    if len({row["language"] for row in rows}) > 1:
        report["language_slices"] = sliced_results(results, "language")
    write_report(args.output, report)
    if args.official_tab:
        try:
            report["official_tab"] = official_tab(args.assets, official_masks)
            report["official_tab_nlp"] = "en_core_web_sm (publisher default is en_core_web_md)"
        except ImportError as error:
            report["official_tab_blocked"] = error.name
        write_report(args.output, report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--cohort", choices=SCHEDULE.keys(), required=True)
    parser.add_argument("--count", type=int)
    parser.add_argument("--max-characters", type=int)
    parser.add_argument("--profiles", default="core,v1,v1-roles")
    parser.add_argument("--models", default="")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--head", type=Path)
    parser.add_argument("--legacy-tokenizer", action="store_true")
    parser.add_argument("--threshold", type=float, default=.8)
    parser.add_argument("--memory", action="store_true")
    parser.add_argument("--official-tab", action="store_true")
    parser.add_argument("--residual", choices=ADDITIONS.keys())
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.official_tab and args.cohort != "tab-test":
        parser.error("--official-tab requires --cohort tab-test")
    run(args)
