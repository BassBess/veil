"""Measure live, matched requests in a fresh process for each detector recipe."""
import argparse
from contextlib import ExitStack
import json
from math import ceil
from resource import getrusage, RUSAGE_SELF
from statistics import median
from time import perf_counter, process_time

import numpy as np

from evaluation.phase7 import run_one, setup_profiles, write_report
from evaluation.semantic_cohorts import load
from evaluation.semantic_models import Encoder, privacy_filter
from learning import joint_scores, select, structured
from prepare import ROOT, encode
from veil_engine.components import algorithms
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions


def run(args):
    offline()
    rows, sha = load(args.assets, args.cohort, args.count)
    frozen = json.loads((ROOT / "results/detection-study.json").read_text())
    started = perf_counter()
    registry = algorithms()
    findings = []
    with ExitStack() as stack:
        if args.configuration.startswith("v1"):
            store = stack.enter_context(Store(args.assets / "v1-catalog"))
            profiles, _ = setup_profiles(store, registry)
            sessions = stack.enter_context(ModelSessions())
        if "joint" in args.configuration:
            with np.load(args.artifacts / "joint.npz", allow_pickle=False) as state:
                head = {k: state[k] for k in state.files}
            encoder = Encoder(args.assets, "minilm", 2)
        elif "opf" in args.configuration:
            encoder = Encoder(args.assets, "opf", 2)
        startup = (perf_counter() - started) * 1000
        cpu = process_time()
        for row in rows:
            start = perf_counter()
            error = None
            detected = 0
            if args.configuration.startswith("v1"):
                hits, _, _, _, error = run_one(row, profiles["v1"], store, sessions, registry)
                detected += len(hits)
            if "joint" in args.configuration:
                offsets, features = encode(encoder, row["text"])
                logits, _ = joint_scores(head, features.astype(np.float32))
                detected += len(select(structured(row["text"], offsets, logits,
                                                 frozen["frozen_operating_points"]["joint"])))
            if "opf" in args.configuration:
                detected += len(privacy_filter(encoder, row["text"]))
            findings.append({"source_characters": len(row["text"]), "ms": (perf_counter() - start) * 1000,
                             "failure": error, "candidate_count_before_cross_detector_selection": detected})
        warm = sorted(v["ms"] for v in findings[1:])
        write_report(args.output, {"configuration": args.configuration, "cohort": args.cohort,
                                   "documents": len(findings), "sha256": sha, "threads": 2,
                                   "startup_ms": startup, "first_request_ms": findings[0]["ms"],
                                   "warm_median_ms": median(warm), "warm_p95_ms": warm[ceil(.95 * len(warm)) - 1],
                                   "peak_rss_bytes": getrusage(RUSAGE_SELF).ru_maxrss * 1024,
                                   "inference_cpu_seconds": process_time() - cpu, "requests": findings})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("configuration", choices=("v1", "joint", "v1+joint", "v1+opf"))
    parser.add_argument("--assets", type=type(ROOT), default=ROOT / "assets")
    parser.add_argument("--artifacts", type=type(ROOT), default=ROOT / "artifacts")
    parser.add_argument("--cohort", default="spia-test")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--output", type=type(ROOT), required=True)
    run(parser.parse_args())
