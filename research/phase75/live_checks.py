"""Fresh-process latency, RAM and output parity checks on fixed development inputs."""
import json
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
import sys
from time import perf_counter

import numpy as np

from development import cached_spans
from evaluation.phase7 import run_one
from evaluation.semantic_cohorts import load
from final_evaluation import EncodingCache, append_on_input, checked_offsets
from fits import save_json
from inputs import ASSET_ROOT, digest
from measurements import duration
from phase75_profile import Masker, opt_in
from veil_engine.components import algorithms
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.pipeline import SharedCore
from veil_engine.runtime import ModelSessions


def run(path, config, output):
    offline()
    manifest = json.loads(path.read_bytes())
    selected = manifest["candidate"]
    v1 = manifest["baseline_profile"]
    tab, _ = load(ASSET_ROOT, "tab-dev", 18)
    spia, _ = load(ASSET_ROOT, "spia-dev", 24)
    docs = [*spia[:5], *[sorted(tab, key=lambda r: len(r["text"]))[i] for i in (0, 8, -1)]]
    started = perf_counter()
    registry = algorithms()
    failures, mismatches, latency, captures = [], [], [], []
    with Store(ASSET_ROOT / "v1-catalog", readonly=True) as store, ModelSessions() as sessions:
        actual = Masker(selected["artifact"], selected["sha256"], ASSET_ROOT)
        profile = v1 if config == "v1" else opt_in(v1, registry, store, actual)
        cold_setup = (perf_counter() - started) * 1000
        for i, row in enumerate(docs):
            result, _, ms, _, error = run_one(row, profile, store, sessions, registry)
            latency.append(ms)
            if error is not None:
                failures.append(error)
            captures.append(checked_offsets(row, result))
            print(config, "live", i + 1, "/", len(docs), round(ms), error or "ok", flush=True)
        peak = getrusage(RUSAGE_SELF).ru_maxrss * 1024
        replay_encoding = EncodingCache(allow_new=False)
        replay = Masker(selected["artifact"], selected["sha256"], ASSET_ROOT, encode=replay_encoding)
        shared = SharedCore(v1["legacy_nlp"])
        for i, (row, returned) in enumerate(zip(docs, captures, strict=True)):
            baseline, _, _, found = cached_spans(row)
            if not found:
                mismatches.append({"sample": i, "reason": "missing_historical_v1"})
                continue
            expected = baseline if config == "v1" else append_on_input(row, baseline, replay, shared)
            fast, review = checked_offsets(row, expected)
            if (fast, review) != returned:
                got, wanted = set(returned[0]), set(fast)
                mismatches.append({"sample": i, "reason": "cached_live_prediction_difference",
                                   "automatic_live_only_spans": len(got - wanted),
                                   "automatic_replay_only_spans": len(wanted - got)})
        extra = {}
        if config == "candidate" and actual.encoder is not None:
            from phase75_profile import full_encoding
            cached_off, cached_values = replay_encoding(docs[0]["text"], lambda: None)
            with_live = full_encoding(actual.encoder, docs[0]["text"], lambda: None)
            extra["cache_round_trip"] = {"offsets_exact": np.array_equal(with_live[0], cached_off),
                                         "float16_features_exact": np.array_equal(with_live[1], cached_values)}
            repeated, _, _, _, failure = run_one(docs[0], profile, store, sessions, registry)
            extra["repeat_identical"] = not failure and checked_offsets(docs[0], repeated) == captures[0]
            if not extra["repeat_identical"] or not all(extra["cache_round_trip"].values()):
                mismatches.append({"reason": "nonidentical repeat or embedding cache"})
    save_json(output, {"configuration": config, "setup_ms": cold_setup, "cold_request_ms": latency[0],
                       "warm": duration(latency[1:]), "peak_rss_bytes": peak, "failures": failures,
                       "mismatches": mismatches, "frozen_manifest_sha256": digest(path), **extra})


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
