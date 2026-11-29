#!/usr/bin/env python3
"""Compare matching GLiNER-only and mixed fictional requests against Phase 6."""
import argparse
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import resource
import subprocess
import sys
from time import monotonic

FIXTURES = [
    ("en", "Fictional Morgan Example met Ariana Vale in Paris."),
    ("ar", "قابلت مريم خالد في بيروت."),
    ("es", "Lucía Cano habló con Pedro Vidal en Madrid."),
    ("fr", "Élodie Martin a parlé à René Noël à Paris."),
]
TOLERANCE = 1e-6


def run_side(args):
    if args.side == "baseline":
        sys.path.insert(0, str(args.phase6_source / "engines/python"))
        # The Phase 6 reference ran the optional dependencies in-process.
        sys.path.append(str(args.default_python.parent.parent / "lib/python3.12/site-packages"))
    from veil_engine.components import Capability
    from veil_engine.default_recipe import recommended_profile
    from veil_engine.model_library import library_entries
    from veil_engine.model_specs import boundary_package
    from veil_engine.model_store import Store
    from veil_engine.pipeline import run_detection
    from veil_engine.profiles import DEFAULT_STEPS
    from veil_engine.runtime import ModelSessions
    from veil_engine.service import Engine, offline

    offline()
    kwargs = {} if args.side == "baseline" else {
        "optional_python": args.gliner_python, "in_process_boundary": False,
    }
    started = monotonic()
    with ExitStack() as cleanup:
        store = Store(args.catalog)
        sessions = ModelSessions(**kwargs)
        cleanup.callback(store.db.close)
        if args.side == "isolated":
            cleanup.callback(sessions.close)
        engine = Engine(store, sessions)
        gliner, = [model for model in store.installed() if boundary_package(model)]
        default, _ = recommended_profile(list(library_entries(store.installed())), DEFAULT_STEPS)
        step = {"component": "model:" + gliner["id"], "capability": Capability.DETECT}
        default = {key: value for key, value in default.items() if key != "recipe"}
        default["name"] = "Fictional parity fixture"
        only = {**default, "steps": [step, {"component": "exact-span", "capability": Capability.FUSE},
                                     {"component": "veil-ranking", "capability": Capability.RANK}]}
        first_non_detector = next(i for i, item in enumerate(default["steps"]) if item["capability"] != Capability.DETECT)
        mixed = {**default, "steps": [*default["steps"][:first_non_detector], step, *default["steps"][first_non_detector:]]}
        rows = []
        for name, definition in (("gliner", only), ("mixed", mixed)):
            profile = engine.profiles.validate(definition)
            for lang, source in FIXTURES:
                metrics = []
                result = run_detection(source, ["PERSON", "ORGANIZATION", "LOCATION"], lang,
                                       profile=profile, store=store, sessions=sessions, metrics=metrics)
                rows.append({"profile": name, "language": lang, "status": "complete",
                             "metrics": [[row["component"], row["decision"], row["model_calls"]] for row in metrics],
                             "spans": [[item[key] for key in ("start", "end", "entity_type", "confidence")]
                                       for item in result["detections"]]})
        worker_rss = None
        crash_retry = None
        if args.side == "isolated":
            from veil_engine.optional_runtime import tree_rss
            with sessions.loaded[gliner["id"]].research_adapters() as adapters:
                child = adapters[Capability.DETECT].child
                worker_rss = tree_rss(child.pid)
                child.kill()
                child.wait(timeout=5)
            assert not sessions.is_loaded(gliner)
            lang, source = FIXTURES[-1]
            result = run_detection(source, ["PERSON", "ORGANIZATION", "LOCATION"], lang,
                                   profile=profile, store=store, sessions=sessions)
            crash_retry = rows[-1]["spans"] == [
                [item[key] for key in ("start", "end", "entity_type", "confidence")]
                for item in result["detections"]]
            assert crash_retry
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps({"rows": rows, "elapsed_s": round(monotonic() - started, 3),
                      "parent_peak_kib": peak, "optional_worker_sample_bytes": worker_rss, "crash_retry": crash_retry}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("--catalog", "--phase6-source", "--default-python", "--gliner-python"):
        parser.add_argument(option, type=lambda value: Path(value).absolute(), required=True)
    parser.add_argument("--side", choices=("baseline", "isolated"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.side:
        run_side(args)
        return
    env = {key: value for key, value in os.environ.items() if not key.startswith(("PYTHON", "HF_", "VEIL_DEV_"))}
    env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="2", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    reports = {}
    for side, python in (("baseline", args.gliner_python), ("isolated", args.default_python)):
        child = subprocess.run([python, "-I", "-B", __file__, *sys.argv[1:], "--side", side],
                               env=env, stdout=subprocess.PIPE, check=True, timeout=240)
        reports[side] = json.loads(child.stdout)
    differences = []
    baseline, isolated = (report.pop("rows") for report in reports.values())
    for old, new in zip(baseline, isolated, strict=True):
        old_spans, new_spans = old.pop("spans"), new.pop("spans")
        if old != new or [row[:3] for row in old_spans] != [row[:3] for row in new_spans]:
            raise SystemExit("Optional parity differs in status, steps, model calls, or ordered spans.")
        for left, right in zip(old_spans, new_spans, strict=True):
            if not math.isclose(left[-1], right[-1], abs_tol=TOLERANCE, rel_tol=0):
                raise SystemExit("Optional parity exceeded the confidence tolerance.")
            differences.append(abs(left[-1] - right[-1]))
    print(json.dumps({"matched_requests": len(baseline), "matched_spans": len(differences),
                      "confidence_abs_tolerance": TOLERANCE, "max_abs_difference": max(differences, default=0),
                      "runtime": reports}))


if __name__ == "__main__":
    main()
