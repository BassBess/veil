"""Exploratory detector fusion and preference ranking over frozen evidence."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from evaluation.phase7 import write_report
from evaluation.semantic_bench import summarize
from evaluation.semantic_cohorts import load
from learning import TYPES, joint_scores, merge_candidates, select, structured
from prepare import ROOT
from study import category_projection, detector, metrics, representations
from veil_engine.local_only import offline


class Example:
    def __init__(self, args, row, cohort, head, bias):
        self.row = row
        offsets, x, self.encoder_ms = representations(args.cache, row)
        logits, _ = joint_scores(head, x)
        self.semantic = structured(row["text"], offsets, logits, bias)
        self.times = {}
        self.streams = {}
        self.missing = set()
        for name in ("v1", "opf", "yalen"):
            hits, elapsed, _, present = detector(args.cache, name, row)
            self.streams[name] = [replace(c, category=category_projection(c.category, cohort, False))
                                  for c in hits]
            self.times[name] = elapsed
            if not present:
                self.missing.add(name)
        self.semantic = [replace(c, category=category_projection(c.category, cohort, True))
                         for c in self.semantic]
        self.streams["semantic"] = self.semantic
        self.base = self.streams["v1"]
        self.pool = merge_candidates(self.semantic, self.streams["opf"], self.streams["yalen"])
        self.eligible = [c for c in self.pool if not any(overlap(c, b) for b in self.base)]
        gold = {(a, b, k) for a, b, k, _ in row["gold"]}
        self.labels = np.asarray([(c.start, c.end, c.category) in gold for c in self.eligible], dtype=int)
        self.features = np.asarray([self.features_for(c) for c in self.eligible], dtype=np.float32).reshape(-1, 26)

    def features_for(self, candidate):
        a, b = candidate.start, candidate.end
        value = self.row["text"][a:b]
        features = [candidate.confidence, np.log1p(b - a), len(value.split()),
                    sum(c.isdigit() for c in value) / max(1, len(value))]
        for name, stream in self.streams.items():
            related = [c for c in stream if overlap(candidate, c)]
            features.extend((bool(related), any(c.category == candidate.category for c in related),
                             any(c.start == a and c.end == b for c in related)))
        features.extend(candidate.category == concept for concept in TYPES)
        features.extend((candidate.category is None, self.row["language"] == "en"))
        return features


def overlap(a, b):
    return a.start < b.end and b.start < a.end


def paired_preferences(data):
    deltas = []
    for ex in data:
        labels = ex.labels
        positive = np.flatnonzero(labels)
        negative = np.flatnonzero(1 - labels)
        for p in positive:
            rivals = sorted(negative, key=lambda n: (not overlap(ex.eligible[p], ex.eligible[n]),
                                                    abs(ex.eligible[p].start - ex.eligible[n].start)))[:5]
            for n in rivals:
                difference = ex.features[p] - ex.features[n]
                deltas.append(difference)
    if not deltas:
        raise ValueError("No training preferences")
    matrix = np.stack(deltas)
    return np.concatenate((matrix, -matrix)), np.repeat([1, 0], len(deltas))


def scores_for(example, name, model, threshold):
    if name == "v1":
        return example.base
    if name == "union":
        return merge_candidates(example.base, example.pool)
    if name == "structured-route":
        choices = [c for c in example.eligible if c.provenance == "bioes" or c.category in {"CODE", "DATE_TIME"}]
    elif name == "exact-agreement":
        choices = [c for c in example.eligible if sum(any(
            a.start == c.start and a.end == c.end and a.category == c.category for a in stream)
            for stream in example.streams.values()) >= 2]
    else:
        chances = model.predict_proba(example.features)[:, 1] if len(example.features) else []
        choices = [replace(c, confidence=float(p)) for c, p in zip(example.eligible, chances, strict=True)
                   if p >= threshold]
    return select(choices, example.base)


def evaluate(data, cohort, name, model, threshold):
    results = []
    for example in data:
        start = perf_counter()
        hits = scores_for(example, name, model, threshold)
        overhead = 0 if name == "v1" else example.encoder_ms + example.times["opf"] + example.times["yalen"]
        elapsed = example.times["v1"] + overhead + (perf_counter() - start) * 1000
        complete = not example.missing if name != "v1" else "v1" not in example.missing
        results.append(metrics(example.row, hits, cohort, elapsed, 0, complete))
    return summarize(results)


def main(args):
    from sklearn.linear_model import LogisticRegression

    offline()
    prior = json.loads((ROOT / "results/detection-study.json").read_text())
    bias = prior["frozen_operating_points"]["joint"]
    with np.load(args.artifacts / "joint.npz", allow_pickle=False) as state:
        head = {k: state[k] for k in state.files}
    cohorts = {"tab-dev": 18, "spia-dev": 24, "tab-test": 32, "spia-test": 24, "challenge": 16}
    data, sources = {}, {}
    for cohort, count in cohorts.items():
        rows, sources[cohort] = load(args.assets, cohort, count)
        data[cohort] = [Example(args, row, cohort, head, bias) for row in rows]
    development = [x for key in ("tab-dev", "spia-dev") for x in data[key][::2] if not x.missing]
    calibrating = {key: data[key][1::2] for key in ("tab-dev", "spia-dev")}
    x = np.concatenate([item.features for item in development])
    y = np.concatenate([item.labels for item in development])
    p, q = paired_preferences(development)
    models = {"learned": LogisticRegression(C=.7, class_weight="balanced", max_iter=500).fit(x, y),
              "preference": LogisticRegression(C=.7, fit_intercept=False, max_iter=500).fit(p, q)}
    thresholds = {}
    calibrated = {}
    for name, model in models.items():
        feedback = {}
        for t in (.30, .50, .65, .80, .90):
            tested = {key: evaluate(examples, key, name, model, t) for key, examples in calibrating.items()}
            score = sum((v["character"]["f1"] or 0) + (v["typed_exact"]["f1"] or 0)
                        for v in tested.values())
            feedback[t] = {"objective": score, "results": tested}
        thresholds[name] = max(feedback, key=lambda t: (feedback[t]["objective"], t))
        calibrated[name] = feedback
        np.savez(args.artifacts / f"fusion-{name}.npz", weights=model.coef_, bias=model.intercept_,
                 threshold=thresholds[name])
    results = {cohort: {name: evaluate(data[cohort], cohort, name, models.get(name), thresholds.get(name, 0.))
                        for name in ("v1", "union", "structured-route", "exact-agreement", *models)}
               for cohort in ("tab-test", "spia-test", "challenge")}
    write_report(args.output, {"status": "evaluated", "scope": "exploratory replay of exposed cohorts",
                               "seed": prior["seed"], "datasets": sources, "training_documents": len(development),
                               "training_candidates": len(y), "positive_candidates": int(y.sum()),
                               "training_preference_pairs": len(q) // 2, "calibration": calibrated,
                               "thresholds": thresholds, "evaluation": results})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, default=ROOT / "assets")
    parser.add_argument("--artifacts", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--cache", type=Path, default=ROOT / "private-cache")
    parser.add_argument("--output", type=Path, default=ROOT / "results/fusion-exploratory.json")
    main(parser.parse_args())
