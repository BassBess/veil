"""Measure untraced v1 CPU latency at a specified ONNX thread count."""
import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median
import subprocess
from time import perf_counter

from evaluation.phase7 import FIXTURE, documents, package_versions, setup_profiles, write_report
from veil_engine.components import EngineError, algorithms
from veil_engine.controller import memory_bytes
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.pipeline import run_detection
from veil_engine.profiles import steps_from
from veil_engine.runtime import ModelSessions, OnnxRuntime


def main(args):
    offline()
    wanted = {"dev-en-a", "dev-fr-a", "dev-es-a", "dev-ar-a"}
    rows = [row for row in documents() if row["id"] in wanted]
    with Store(args.catalog) as store, ModelSessions(runtime=OnnxRuntime(
            intra_op_threads=args.threads)) as sessions:
        profiles, installed = setup_profiles(store, algorithms())
        if "v1" not in profiles:
            raise SystemExit("Run with the two verified v1 models")
        profile = profiles["v1"]
        started = perf_counter()
        for step in steps_from(profile):
            if step.component.startswith("model:"):
                sessions.load(store, step.component.removeprefix("model:"))
        load_ms = (perf_counter() - started) * 1000
        working = [memory_bytes()]
        runs, status = [], Counter()
        signatures = {}
        for iteration in range(3):
            for row in rows:
                metrics = []
                started = perf_counter()
                try:
                    result = run_detection(row["text"], None, row["language"], profile=profile,
                                           store=store, sessions=sessions, metrics=metrics)
                    status["complete"] += 1
                    signatures[row["id"]] = [[hit["start"], hit["end"], hit["entity_type"]]
                                             for hit in result["detections"]]
                except EngineError as exc:
                    status[exc.code] += 1
                runs.append({"id": row["id"], "iteration": iteration,
                             "ms": (perf_counter() - started) * 1000})
                working.extend(metric["memory_bytes"] for metric in metrics)
        result = {
            "schema": 1, "evidence": "four fictional development documents; resident sessions; no trace",
            "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "cohort_sha256": sha256(FIXTURE.read_bytes()).hexdigest(), "runtime_versions": package_versions(),
            "models": [{k: model[k] for k in ("id", "version", "files", "license")} for model in installed],
            "execution_provider": "CPUExecutionProvider", "intra_op_threads": args.threads,
            "cold_load_ms": load_ms, "median_ms": median(run["ms"] for run in runs),
            "max_observed_working_mib": max((n for n in working if n is not None), default=0) / 2**20,
            "status": dict(status), "runs": runs,
            "prediction_signature": sha256(str(signatures).encode()).hexdigest(),
        }
    write_report(args.output, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--threads", type=int, choices=(1, 2, 4), required=True)
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args())
