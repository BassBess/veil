"""Fit compact numeric artifacts on Veil's first-party synthetic development split."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory

import numpy as np


def digest(value):
    return sha256(value.encode()).hexdigest()


def split_examples(dev_path, excluded_paths):
    excluded_ids, excluded_texts = set(), set()
    for path in excluded_paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            excluded_ids.add(row["id"])
            excluded_texts.add(digest(row["text"]))
    for line in dev_path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["split"] != "dev" or row["suite"] in {"mixed", "long"}:
            continue
        if row["id"] in excluded_ids or digest(row["text"]) in excluded_texts:
            raise ValueError("Development and evaluation documents overlap")
        fold = int(digest(row["id"])[:8], 16) % 10
        yield row, fold


def probability(x, weights, intercept):
    return 1 / (1 + np.exp(-np.clip(x @ weights + intercept, -40, 40)))


def fit(examples, regularization=.003):
    x, y = arrays(examples)
    if len(y) < 20 or min(sum(y), len(y) - sum(y)) < 5:
        raise ValueError("Development set has insufficient positive and negative support")
    weights = np.zeros(x.shape[1])
    intercept = 0.
    for _ in range(1200):
        error = probability(x, weights, intercept) - y
        weights -= .6 * ((x.T @ error) / len(y) + regularization * weights)
        intercept -= .6 * error.mean()
    return weights, intercept


def arrays(examples):
    x, y = zip(*examples, strict=True)
    return np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)


def calibrate(examples, weights, intercept):
    x, y = arrays(examples)
    scores = probability(x, weights, intercept)
    options = []
    for threshold in (.50, .60, .65, .70, .75, .80, .85, .90):
        selected = scores >= threshold
        tp = int(sum(y[selected]))
        precision = tp / max(1, sum(selected))
        recall = tp / max(1, sum(y))
        options.append({"threshold": threshold, "precision": precision, "recall": recall, "tp": tp})
    eligible = [row for row in options if row["precision"] >= .90]
    if not eligible:
        raise ValueError("No context model threshold reached the development precision floor")
    best = max(eligible, key=lambda row: (row["recall"], row["precision"], row["threshold"]))
    return best["threshold"], options


def collect_context(request, gold):
    from veil_engine.contextual import ContextualCandidates, features
    from veil_engine.reconciliation import compatible_parent

    for region in ContextualCandidates().generate(request):
        start, end, code = region["start"], region["end"], region["hint"]
        accepted = any(item["start"] == start and item["end"] == end
                       and item["type"] in {code, compatible_parent(code)} for item in gold)
        yield features(request.text, region), int(accepted)


def collect_fusion(request, gold, additions):
    from veil_engine.learned_fusion import fusion_examples
    from veil_engine.pipeline import SharedCore
    from veil_engine.reconciliation import compatible_parent, respect_anchors

    core = SharedCore(False)
    baseline = core.detect(request)
    candidates = [*baseline, *respect_anchors(additions, *core.guard)]
    for item, features in fusion_examples(candidates):
        if features is None:
            continue
        code = item["entity_type"]
        expected = {code, compatible_parent(code)}
        target = any(item["start"] == span["start"] and item["end"] == span["end"] and span["type"] in expected
                     for span in gold)
        yield features, int(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development", type=Path, required=True)
    parser.add_argument("--exclude", type=Path, nargs="+", required=True)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--kind", choices=("contextual", "fusion"), default="contextual")
    args = parser.parse_args()
    os.umask(0o077)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from veil_engine.catalog import SUPPORTED_ENTITIES
    from veil_engine.components import OffsetVerifier, Request
    from veil_engine.contextual import FEATURES as CONTEXT_FEATURES
    from veil_engine.learned_fusion import FEATURES as FUSION_FEATURES
    from veil_engine.model_store import Store
    from veil_engine.pipeline import ModelComponent
    from veil_engine.runtime import ModelSessions
    from veil_engine.service import offline

    offline()
    development = list(split_examples(args.development, args.exclude))
    with TemporaryDirectory(prefix="veil-train-") as sandbox:
        root = Path(sandbox)
        with sqlite3.connect((args.library.resolve() / "engine.sqlite3").as_uri() + "?mode=ro", uri=True) as live:
            with sqlite3.connect(root / "engine.sqlite3") as target:
                live.backup(target)
        shutil.copytree(args.library / "models", root / "models")
        store, sessions = Store(root), ModelSessions()
        ids = [model["id"] for model in store.installed() if "horizon" in model["name"].lower()
               or "nym" in model["name"].lower() and any("int8/" in key for key in model["files"])]
        if len(ids) != 2:
            raise ValueError("Expected Horizon Small and Nym Small INT8")
        detectors = [ModelComponent(store, sessions, identifier) for identifier in ids]
        subsets = {"train": [], "calibration": []}
        documents = {"train": 0, "calibration": 0}
        for row, fold in development:
            if (fold < 5) != (args.kind == "contextual"):
                continue
            request = Request(row["text"], row["lang"], SUPPORTED_ENTITIES, [], lambda: None,
                              lambda operation, *values: operation(*values))
            observations = tuple(span for detector in detectors for span in detector.detect(request))
            OffsetVerifier().verify(request, observations)
            request = Request(request.text, request.language, request.entities, request.rules,
                              request.checkpoint, request.infer, observations)
            subset = "calibration" if fold in {4, 9} else "train"
            samples = (collect_context(request, row["gold"]) if args.kind == "contextual" else
                       collect_fusion(request, row["gold"], observations))
            subsets[subset].extend(samples)
            documents[subset] += 1
        weights, intercept = fit(subsets["train"])
        if args.kind == "contextual":
            threshold, options = calibrate(subsets["calibration"], weights, intercept)
        else:
            x, y = arrays(subsets["calibration"])
            threshold, options = .5, {"brier": float(np.mean((probability(x, weights, intercept) - y) ** 2)),
                                      "baseline_brier": float(np.mean((y.mean() - y) ** 2))}
        names = CONTEXT_FEATURES if args.kind == "contextual" else FUSION_FEATURES
        artifact = {"schema": 1, "kind": args.kind, "features": names, "weights": weights.tolist(),
                    "intercept": intercept, "threshold": threshold}
        data = json.dumps(artifact, sort_keys=True, separators=(",", ":")).encode() + b"\n"
        with args.output.open("xb") as stream:
            stream.write(data)
        print(json.dumps({"development_hash": sha256(args.development.read_bytes()).hexdigest(),
                          "artifact_hash": sha256(data).hexdigest(), "bytes": len(data),
                          "documents": documents, "calibration": options, "selected_threshold": threshold,
                          "samples": {k: {"positive": sum(y for _, y in v), "total": len(v)}
                                      for k, v in subsets.items()}}, indent=2))


if __name__ == "__main__":
    main()
