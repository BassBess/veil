"""Score separately executable model and shared-core controls on the same rows."""
import argparse
from dataclasses import replace
from pathlib import Path

from evaluation.phase7 import write_report
from evaluation.semantic_bench import summarize
from evaluation.semantic_cohorts import load
from learning import merge_candidates
from prepare import ROOT
from study import category_projection, detector, metrics


def run(args):
    results, sources = {}, {}
    schedule = (("redactionbench", 32),) if args.redactionbench else (("challenge", 16), ("spia-test", 24))
    for cohort, count in schedule:
        rows, sources[cohort] = load(args.assets, cohort, count)
        methods = {
            "core": ("core",), "horizon+core": ("horizon",), "nym+core": ("nym",),
            "v1": ("v1",), "v1+explicit-roles": ("v1-roles",),
            "yalen+core": ("yalen", "core"), "opf+core": ("opf", "core"),
        }
        if args.redactionbench:
            methods = {method: (method,) for method in ("v1", "core", "presidio", "yalen")}
        runs = {method: [] for method in methods}
        for row in rows:
            cached = {}
            for key in {k for keys in methods.values() for k in keys}:
                spans, elapsed, memory, present = detector(args.cache, key, row)
                cached[key] = (
                    [replace(c, category=category_projection(c.category, cohort, False)) for c in spans],
                    elapsed, memory, present)
            for method, keys in methods.items():
                evidence = [cached[k] for k in keys]
                spans = merge_candidates(*(row[0] for row in evidence))
                result = metrics(row, spans, cohort, sum(r[1] for r in evidence),
                                 max(r[2] for r in evidence), all(r[3] for r in evidence))
                runs[method].append(result)
        results[cohort] = {method: summarize(values) for method, values in runs.items()}
    write_report(args.output, {"status": "evaluated", "datasets": sources, "research_additions": "display union",
                               "evaluation": results})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, default=ROOT / "assets")
    parser.add_argument("--cache", type=Path, default=ROOT / "private-cache")
    parser.add_argument("--output", type=Path, default=ROOT / "results/reference-controls.json")
    parser.add_argument("--redactionbench", action="store_true")
    run(parser.parse_args())
