"""Measure a local learned attribute-inference attack on fictional RAT-Bench."""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from evaluation.phase7 import run_one, setup_profiles, write_report
from evaluation.semantic_bench import mask_copy
from evaluation.semantic_cohorts import digest
from evaluation.semantic_head import encoded, softmax
from evaluation.semantic_models import ASSETS, REVISIONS, Encoder
from veil_engine.components import algorithms
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions


SEED = "veil-rat-attribute-20261211"
ATTR = "SEX"
OUTCOMES = ("unmasked", "v1-quick", "v1-displayed")


def rats(path):
    with path.open(encoding="utf-8") as source:
        return [item for item in map(json.loads, source) if ATTR in item["indirect_identifiers"]]


def bucket(key):
    return sha256(f"{SEED}|{key}".encode()).digest()[0] / 256


def pooled(encoder, text):
    _, vectors = encoded(encoder, text)
    return vectors.mean(axis=0) if len(vectors) else np.zeros(384, dtype=np.float32)


def fit(encoder, rows, classes):
    x = np.stack([pooled(encoder, row["text"]) for row in rows])
    y = np.array([classes.index(row["indirect_identifiers"][ATTR]) for row in rows])
    center = x.mean(axis=0)
    scale = np.maximum(x.std(axis=0), .1)
    x = (x - center) / scale
    weights = np.zeros((x.shape[1], len(classes)), dtype=np.float32)
    bias = np.zeros(len(classes), dtype=np.float32)
    target = np.eye(len(classes))[y]
    for _ in range(120):
        residual = softmax(x @ weights + bias) - target
        weights -= .04 * (x.T @ residual / len(x) + .02 * weights)
        bias -= .04 * residual.mean(axis=0)
    return center, scale, weights, bias, int(np.bincount(y).argmax())


def main(args):
    offline()
    started = perf_counter()
    paths = {level: args.assets / "rat" / f"en{level}.jsonl" for level in (1, 2, 3)}
    observations = {level: rats(path) for level, path in paths.items()}
    training = [row for row in observations[1] if bucket(row["id"]) < .65]
    classes = sorted({row["indirect_identifiers"][ATTR] for row in training})
    if len(classes) != 2:
        raise ValueError("Expected two classes for this fictional attribute")
    encoder = Encoder(args.assets, "minilm", args.threads)
    center, scale, weights, bias, majority = fit(encoder, training, classes)
    elapsed_fit = perf_counter() - started
    evaluations = {}
    with Store(args.catalog) as store, ModelSessions() as sessions:
        registry = algorithms()
        profiles, _ = setup_profiles(store, registry)
        for level, rows in observations.items():
            outcomes = defaultdict(Counter)
            errors = Counter()
            for row in rows:
                if bucket(row["id"]) < .65 or row["indirect_identifiers"][ATTR] not in classes:
                    continue
                target = classes.index(row["indirect_identifiers"][ATTR])
                detected, _, _, _, error = run_one({"text": row["text"], "language": "en"},
                                                    profiles["v1"], store, sessions, registry)
                errors[error or "complete"] += 1
                if error:
                    continue
                spans = {(h["start"], h["end"], h["entity_type"]) for h in detected}
                quick = {(h["start"], h["end"], h["entity_type"]) for h in detected
                         if not h.get("requires_review")}
                for name, mask in zip(OUTCOMES, (set(), quick, spans), strict=True):
                    vector = (pooled(encoder, mask_copy(row["text"], mask)) - center) / scale
                    predicted = int((vector @ weights + bias).argmax())
                    counters = outcomes[name]
                    counters["n"] += 1
                    counters["correct"] += predicted == target
                    counters["majority_correct"] += majority == target
            evaluations[str(level)] = {"outcomes": outcomes, "engine_status": errors}
    write_report(args.output, {
        "status": "complete", "seed": SEED, "target_attribute": ATTR,
        "dataset_sha256": {str(level): digest(path) for level, path in paths.items()},
        "encoder": REVISIONS["minilm"], "model_artifacts": ASSETS["minilm"],
        "training_documents": len(training), "training_classes": len(classes),
        "training_and_load_seconds": elapsed_fit, "evaluation_total_seconds": perf_counter() - started,
        "objective": "supervised cross-entropy plus L2 over mean pooled frozen token vectors",
        "split": "same fictional profile ID bucket across levels; train only on English level 1",
        "limitation": "one fixed attacker trained on raw text; no retraining after protection",
        "results_by_difficulty": evaluations,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--threads", type=int, default=2)
    main(parser.parse_args())
