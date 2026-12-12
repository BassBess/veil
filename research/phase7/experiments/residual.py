"""Bounded residual review and fictional attribute-inference controls."""
import argparse
from collections import Counter
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from evaluation.phase7 import run_one, setup_profiles, write_report
from evaluation.semantic_attack import bucket, rats, ATTR
from evaluation.semantic_bench import mask_copy, measure, summarize
from evaluation.semantic_cohorts import digest, load
from evaluation.semantic_models import Encoder, specialist
from learning import Candidate, select, structured, scores
from prepare import ROOT, encode
from study import detector
from veil_engine.components import algorithms
from veil_engine.controller import memory_bytes
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions


def apply_scan(row, base, scan):
    visible = mask_copy(row["text"], {(c.start, c.end, c.category) for c in base})
    proposals = [c for c in scan(visible) if visible[c.start:c.end] == row["text"][c.start:c.end]]
    return select(proposals, base)


def residual_study(args):
    rows, checksum = load(args.assets, args.cohort, args.count)
    base_report = json.loads((ROOT / "results/detection-study.json").read_text())
    option = base_report["frozen_operating_points"]["bioes-ce"]
    with np.load(args.artifacts / "bioes-ce.npz", allow_pickle=False) as data:
        head = {key: data[key] for key in data.files}
    encoder = Encoder(args.assets, "minilm", args.threads)
    yalen = Encoder(args.assets, "yalen", args.threads)

    def neural(visible):
        offsets, embeddings = encode(encoder, visible)
        return structured(visible, offsets, scores(head, embeddings.astype(np.float32)), option)

    def supplementary(visible):
        return [Candidate(a, b, ty, .5, "yalen") for a, b, ty in specialist(yalen, visible)]

    registry = algorithms()
    observations = {name: [] for name in ("none", "repeat-v1", "yalen-once", "bioes-once", "bioes-twice",
                                          "bioes-then-yalen")}
    with Store(args.assets / "v1-catalog") as store, ModelSessions() as sessions:
        profiles, _ = setup_profiles(store, registry)
        profile = profiles["v1"]
        for row in rows:
            source = row["text"]
            available, _, _, present = detector(args.cache, "v1", row)
            baseline = [c for c in available if not c.review]
            failures = Counter()

            def repeated(visible):
                found, _, _, _, error = run_one({**row, "text": visible}, profile, store, sessions, registry)
                if error:
                    failures[error] += 1
                return [Candidate(h["start"], h["end"], h["entity_type"], h["confidence"], "v1-repeat")
                        for h in found]

            scans = {"none": (), "repeat-v1": (repeated,), "yalen-once": (supplementary,),
                     "bioes-once": (neural,), "bioes-twice": (neural, neural),
                     "bioes-then-yalen": (neural, supplementary)}
            quick = {(c.start, c.end, c.category) for c in baseline}
            pass_cache = {}
            for name, steps in scans.items():
                candidates = baseline
                elapsed = 0.
                before = sum(failures.values())
                for index, scan in enumerate(steps):
                    key = steps[:index + 1]
                    if key not in pass_cache:
                        started = perf_counter()
                        result = apply_scan(row, candidates, scan)
                        pass_cache[key] = result, (perf_counter() - started) * 1000
                    candidates, ms = pass_cache[key]
                    elapsed += ms
                displayed = {(c.start, c.end, c.category or "UNKNOWN") for c in candidates}
                item = measure(row, displayed, quick, args.cohort)
                item.update(ms=elapsed, memory=memory_bytes(), cpu=0,
                            error=None if present and before == sum(failures.values()) else "incomplete")
                observations[name].append(item)
    return {"cohort": args.cohort, "data_sha256": checksum, "documents": len(rows),
            "encoder_cold_ms": encoder.cold_ms, "yalen_cold_ms": yalen.cold_ms,
            "calibrated_outside_bias": option, "research_artifact_sha256": digest(args.artifacts / "bioes-ce.npz"),
            "mode": "review suggestions; latency is additional to cached v1",
            "runs": {name: summarize(values) for name, values in observations.items()}}


def fictional_attack(assets):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline

    data = {i: rats(assets / "rat" / f"en{i}.jsonl") for i in (1, 2, 3)}
    training = [row for row in data[1] if bucket(row["id"]) < .65]
    labels = [row["indirect_identifiers"][ATTR] for row in training]
    majority = Counter(labels).most_common(1)[0][0]
    model = make_pipeline(TfidfVectorizer(analyzer="char", ngram_range=(3, 5), min_df=2,
                                          max_features=35000, sublinear_tf=True),
                          LogisticRegression(max_iter=500, random_state=7302026))
    model.fit([row["text"] for row in training], labels)
    performance = {}
    import re
    for level, entries in data.items():
        rows = [row for row in entries if bucket(row["id"]) >= .65]
        expected = [row["indirect_identifiers"][ATTR] for row in rows]
        views = {"unmasked": [], "literal-direct-mask": [], "literal-all-mask": []}
        for row in rows:
            source = row["text"]
            views["unmasked"].append(source)
            direct = set()
            for name, fields in (("literal-direct-mask", ("direct_identifiers",)),
                                 ("literal-all-mask", ("indirect_identifiers",))):
                for field in fields:
                    for value in row[field].values():
                        needle = value.strip()
                        if needle:
                            direct.update((m.start(), m.end(), None) for m in re.finditer(
                                r"(?<!\w)" + re.escape(needle) + r"(?!\w)", source, re.I))
                views[name].append(mask_copy(source, direct))
        performance[level] = {"documents": len(rows), "majority_correct": expected.count(majority),
                              **{name: int(np.sum(model.predict(texts) == expected)) for name, texts in views.items()}}
    return {"train_documents": len(training), "seed": 7302026, "target": ATTR,
            "scope": "fictional, unmasked training, literal label masking uses gold only as a diagnostic",
            "sha256": {i: digest(assets / "rat" / f"en{i}.jsonl") for i in data},
            "accuracy_counts": performance}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, default=ROOT / "assets")
    parser.add_argument("--artifacts", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--cache", type=Path, default=ROOT / "private-cache")
    parser.add_argument("--output", type=Path, default=ROOT / "results/residual.json")
    parser.add_argument("--cohort", choices=("spia-test", "challenge"), default="spia-test")
    parser.add_argument("--count", type=int, default=16)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--rat-only", action="store_true")
    args = parser.parse_args()
    offline()
    result = {"fictional_attack": fictional_attack(args.assets)}
    write_report(args.output, result)
    if not args.rat_only:
        result["residual_review"] = residual_study(args)
        write_report(args.output, result)
