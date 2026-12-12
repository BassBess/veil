"""Analyze boundary and classification error on fixed predictions."""
import argparse
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path

import numpy as np

from evaluation.phase7 import write_report
from evaluation.semantic_cohorts import load
from learning import scores, select, structured, token_features
from prepare import ROOT
from study import category_projection, detector, representations


def diagnose(gold, candidates, outcomes, confusion):
    for a, b, label, policy in gold:
        policy_counts = outcomes.setdefault(policy, Counter())
        typed = 0
        nearest = []
        for c in candidates:
            intersect = min(c.end, b) - max(c.start, a)
            if intersect <= 0:
                continue
            exact = c.start == a and c.end == b
            typed += exact and c.category == label
            nearest.append((intersect / (max(c.end, b) - min(c.start, a)), exact, c.category == label, c))
        policy_counts["gold_mentions"] += 1
        if not nearest:
            policy_counts["missed_discovery"] += 1
            continue
        policy_counts["any_overlap_oracle_ceiling"] += 1
        policy_counts["same_category_overlap_boundary_oracle"] += any(item[2] for item in nearest)
        policy_counts["exact_boundary_category_oracle"] += any(item[1] for item in nearest)
        policy_counts["exact_typed"] += bool(typed)
        policy_counts["overlapping_multiple_predictions"] += len(nearest) > 1
        _, exact, typed_match, best = max(nearest, key=lambda item: item[:3])
        if not exact and typed_match:
            policy_counts["missing_start"] += best.start > a
            policy_counts["missing_end"] += best.end < b
            policy_counts["overextended_start"] += best.start < a
            policy_counts["overextended_end"] += best.end > b
        confusion[f"{label} -> {best.category or 'UNKNOWN'}"] += 1


def main(args):
    study = json.loads((ROOT / "results/detection-study.json").read_text())
    point = study["frozen_operating_points"]["bioes-context"]
    with np.load(args.artifacts / "bioes-context.npz", allow_pickle=False) as raw:
        head = {key: raw[key] for key in raw.files}
    result = {}
    for cohort, maximum in (("tab-test", 32), ("spia-test", 24), ("challenge", 16)):
        scores_by_mode = {name: {} for name in ("v1", "bioes-context", "v1+bioes-context")}
        confusion = {name: Counter() for name in scores_by_mode}
        documents, checksum = load(args.assets, cohort, maximum)
        failure = 0
        for row in documents:
            baseline, _, _, ok = detector(args.cache, "v1", row)
            failure += int(not ok)
            baseline = [replace(c, category=category_projection(c.category, cohort, False)) for c in baseline]
            offsets, features, _ = representations(args.cache, row)
            spans = structured(row["text"], offsets, scores(head, token_features(features, True)), point)
            spans = [replace(c, category=category_projection(c.category, cohort, True)) for c in spans]
            outputs = (baseline, spans, select(spans, baseline))
            for name, candidates in zip(scores_by_mode, outputs, strict=True):
                diagnose(row["gold"], candidates, scores_by_mode[name], confusion[name])
        result[cohort] = {"documents": len(documents), "sha256": checksum, "v1_missing": failure,
                          "by_policy": scores_by_mode, "category_confusion_best_overlap": confusion}
    write_report(args.output, {"status": "evaluated", "evidence": "Diagnostic oracle ceilings are never used by inference",
                               "seed": study["seed"], "operating_point": point, "results": result})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, default=ROOT / "assets")
    parser.add_argument("--cache", type=Path, default=ROOT / "private-cache")
    parser.add_argument("--artifacts", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--output", type=Path, default=ROOT / "results/boundary-oracles.json")
    main(parser.parse_args())
