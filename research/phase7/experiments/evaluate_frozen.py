"""Extend a frozen semantic evaluation without refitting heads or reselecting configurations."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path

import numpy as np

from evaluation.phase7 import write_report
from evaluation.semantic_bench import official_tab
from evaluation.semantic_cohorts import load
from prepare import PROTOCOL, ROOT
from study import evaluate, summary
from veil_engine.local_only import offline


def read_head(path, expected=None):
    with path.open("rb") as stream:
        value = file_digest(stream, "sha256").hexdigest()
    if expected is not None and expected != value:
        raise ValueError(f"Frozen artifact changed: {path.name}")
    with np.load(path, allow_pickle=False) as head:
        return {key: head[key] for key in head.files}, value


def run(args):
    offline()
    protocol = json.loads(PROTOCOL.read_text())
    study = json.loads(args.study.read_text())
    if "frozen_final_configurations" not in study:
        raise ValueError("The development run has not frozen selected configurations")
    matrix = study["matrix"]
    models = {name: read_head(args.artifacts / f"{name}.npz", meta["artifact_sha256"])[0]
              for name, meta in study["training"].items()}
    previous = {}
    provenance = {}
    for name in ("tab", "spia"):
        history, path = (args.study.parent / f"previous-{name}-training.json",
                         args.artifacts / f"previous-{name}.npz")
        manifest = json.loads(history.read_text())
        model, actual = read_head(path, manifest["head_sha256"])
        previous[name] = model, manifest["selected_threshold"]
        provenance[name] = actual
    report = {"status": "evaluating", "seed": study["seed"], "models": study["training"],
              "baseline_commit": study["baseline_commit"], "sources": study["sources"],
              "matrix": matrix, "previous": provenance, "evaluation": {}, "datasets": {},
              "frozen_operating_points": study["frozen_operating_points"],
              "frozen_final_configurations": study["frozen_final_configurations"]}
    for cohort in args.cohorts:
        rows, checksum = load(args.assets, cohort, protocol["evaluation"][cohort])
        names = study["frozen_final_configurations"]
        if cohort in {"sitr", "redactionbench", "meddocan"}:
            names = [n for n in names if n not in {"opf", "v1+historical"}
                     and matrix["configurations"][n].get("specialist") != "opf"]
        configs = {name: matrix["configurations"][name] for name in names}
        result, masks = evaluate(args, rows, cohort, matrix, models, configs,
                                 study["frozen_operating_points"], previous)
        estimates = summary(result, cohort)
        if args.official_tab and cohort == "tab-test":
            chosen = {name: masks[name] for name, value in estimates.items() if value["status"] == "evaluated"}
            estimates["official_tab_small_spacy"] = official_tab(args.assets, chosen)
        report["evaluation"][cohort] = estimates
        report["datasets"][cohort] = {"documents": len(rows), "sha256": checksum}
        write_report(args.output, report)
        print(cohort, len(configs), flush=True)
    report["status"] = "evaluated"
    write_report(args.output, report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohorts", nargs="+")
    parser.add_argument("--study", type=Path, default=ROOT / "results/detection-study.json")
    parser.add_argument("--assets", type=Path, default=ROOT / "assets")
    parser.add_argument("--cache", type=Path, default=ROOT / "private-cache")
    parser.add_argument("--artifacts", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--output", type=Path, default=ROOT / "results/detection-frozen.json")
    parser.add_argument("--official-tab", action="store_true")
    run(parser.parse_args())
