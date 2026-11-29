#!/usr/bin/env python3
"""Produce content-free Phase 4 profile scores and paired protection differences."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
from zipfile import ZipFile, ZIP_DEFLATED
import json

from phase4_replay import cohort, read_rows
from phase4_probes import fixture_rows
from phase5_probes import fixture_rows as phase5_rows
from realworld import Aggregate, digest, native_tab, write_json
from realworld_metrics import MAPPING_HASH, VERSION, score
from veil_engine.structured import FIELD, normalize


def index_run(path):
    with (path / "plan.json").open() as stream:
        plan = json.load(stream)
    records = read_rows(path / "results.jsonl")
    observed = {r["id"]: r for r in records}
    if len(set(plan)) != len(plan) or len(records) != len(observed) or not observed.keys() <= set(plan):
        raise ValueError("Run has duplicate predictions or unplanned IDs")
    return plan, observed


def model_summary(cohort_rows, keys, observed):
    groups, completed = defaultdict(Aggregate), defaultdict(Aggregate)
    lengths = Counter()
    adjudication, skips, failures = Counter(), Counter(), Counter()
    first = None
    for key in keys:
        row = cohort_rows[key]
        record = observed.get(key, {"status": "missing", "spans": []})
        if key in observed and first is None:
            first = {"ms": record["ms"], "model_calls": record["calls"]}
        failure = None if record["status"] == "complete" else record["status"]
        if failure is not None:
            failures[failure] += 1
        adjudication.update(record.get("adjudication", {}))
        skips.update(f"{component}:{reason}" for component, reason in record.get("skips", {}).items())
        prediction = record["spans"]
        metrics = score(row, prediction)
        quick = [span for span in prediction if not span.get("requires_review")]
        metrics["scores"]["quick_character"] = score(row, quick)["scores"]["character"] if len(
            quick) != len(prediction) else metrics["scores"]["character"]
        metrics["review"] = {"individual_confirmation_required": len(prediction) - len(quick)}
        entry = {"error": failure, "metrics": metrics, "cluster": row["cluster"],
                 "resources": {"ms": record.get("ms"), "peak_rss_kib": record.get("peak_rss_kib"),
                               "calls": record.get("calls")}}
        if "trace" in record:
            entry["metrics"]["trace"] = record["trace"]
        role, suite, lang = row["role"], row["suite"], row["lang"]
        bucket = "short" if len(row["text"]) < 500 else "medium" if len(row["text"]) < 5000 else "long"
        cue = "structured_field_cue" if FIELD.search(normalize(row["text"])) else "no_structured_field_cue"
        lengths[bucket] += 1
        for group in (role, f"{role}/{lang}", f"{role}/{suite}/{lang}", f"{role}/length/{bucket}",
                      f"{role}/cue/{cue}"):
            groups[group].add(entry)
            if failure is None:
                completed[group].add(entry)
    return {"planned": len(keys), "recorded": len(observed), "length_counts": dict(lengths),
            "adjudication": adjudication, "skips": skips, "failures": failures,
            "first_processed": first, "groups": {k: g.result() for k, g in groups.items()},
            "completed_only": {k: completed[k].result() for k, group in groups.items()
                               if k in completed and any(status != "completed" for status in group.failures)}}


def direct_code_delta(cohort_rows, left, right):
    counts = Counter()
    shapes = Counter()
    for ident in left.keys() & right.keys():
        row = cohort_rows[ident]
        if row["suite"] != "tab" or any(side[ident]["status"] != "complete" for side in (left, right)):
            continue
        counts["paired_documents"] += 1
        for gold in row["gold"]:
            if gold["identifier"] != "DIRECT" or gold["type"] != "CODE":
                continue
            start, end = gold["start"], gold["end"]
            positions = set(range(start, end))

            def masked(records):
                return {i for span in records[ident]["spans"]
                        for i in range(max(start, span["start"]), min(end, span["end"]))}

            was, now = masked(left), masked(right)
            digits = {i for i in positions if row["text"][i].isdecimal()}
            counts.update({"mentions": 1, "left_full": positions == was, "right_full": positions == now,
                           "left_missed_digits": len(digits - was), "right_missed_digits": len(digits - now),
                           "newly_exposed_digits": len((digits & was) - now),
                           "newly_covered_digits": len((digits & now) - was)})
            if positions != now:
                value = row["text"][start:end]
                shape = ("contains_slash" if "/" in value else "contains_hyphen" if "-" in value
                         else "digits_and_spaces" if all(c.isdecimal() or c.isspace() for c in value)
                         else "other")
                shapes[shape] += 1
    return {**counts, "incomplete_shapes": shapes}


def run(args):
    start = monotonic()
    source = {r["id"]: r for r in [*cohort(args.phase4, args.study), *fixture_rows(), *phase5_rows()]}
    results = {path.name: index_run(path) for path in args.runs}
    report = {
        "schema": "veil-phase4-aggregate-v1", "scoring": VERSION, "mapping_sha256": MAPPING_HASH,
        "phase4_sha256": digest(args.phase4), "study_sha256": digest(args.study),
        "runs": {}, "paired": {},
    }
    for path in args.runs:
        keys, records = results[path.name]
        data = model_summary(source, keys, records)
        data["plan_sha256"] = digest(path / "plan.json")
        data["recipe"] = json.loads((path / "recipe.json").read_text()) if (path / "recipe.json").exists() else (
            json.loads((path / "manifest.json").read_text())["settings"]["profile"])
        report["runs"][path.name] = data
    if args.baseline:
        baseline_plan, before = results[args.baseline]
        for name, (plan, after) in results.items():
            if name == args.baseline:
                continue
            shared = sorted(set(baseline_plan) & set(plan))
            completed = [key for key in shared if all(records.get(key, {}).get("status") == "complete"
                                                      for records in (before, after))]
            report["paired"][name] = {
                "planned": len(shared), "completed_on_both": len(completed),
                "direct_codes": direct_code_delta(source, before, after),
                "left_matched": model_summary(source, shared, {k: before[k] for k in shared if k in before}),
                "right_matched": model_summary(source, shared, {k: after[k] for k in shared if k in after}),
            }
            if len(completed) != len(shared):
                report["paired"][name]["completed_pairs"] = {
                    "left": model_summary(source, completed, {k: before[k] for k in completed}),
                    "right": model_summary(source, completed, {k: after[k] for k in completed}),
                }
    if args.tab_evaluator:
        predictions = {
            name: {ident: [(s["start"], s["end"]) for s in rec["spans"]]
                   for ident, rec in observed.items() if source[ident]["suite"] == "tab"}
            for name, (_, observed) in results.items()
        }
        report["official_tab"] = native_tab(
            SimpleNamespace(tab_evaluator=args.tab_evaluator, study=args.study.parent, tab_weights=args.tab_weights),
            results, predictions=predictions)
    write_json(args.output, report)
    if args.zip:
        with ZipFile(args.zip, "w", compression=ZIP_DEFLATED) as archive:
            archive.write(args.output, "phase4-aggregate.json")
    print(len(results), "runs", round(monotonic() - start, 2), "seconds")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("phase4", "study", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--runs", type=Path, nargs="+", required=True)
    parser.add_argument("--baseline")
    parser.add_argument("--zip", type=Path)
    parser.add_argument("--tab-evaluator", type=Path)
    parser.add_argument("--tab-weights", type=Path)
    run(parser.parse_args())
