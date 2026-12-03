#!/usr/bin/env python3
"""Sample a serial broker and optional child with fictional input and a disposable catalog."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from statistics import median
from time import monotonic

from veil_engine.components import Capability
from veil_engine.default_recipe import recommended_profile
from veil_engine.model_library import library_entries
from veil_engine.model_specs import boundary_package
from veil_engine.model_store import Store
from veil_engine.optional_runtime import tree_rss
from veil_engine.profiles import DEFAULT_STEPS, model_refs
from veil_engine.runtime import ModelSessions
from veil_engine.service import Engine, offline

SOURCE = "Fictional Morgan Example met Ariana Vale in Paris."
CATEGORIES = ["PERSON", "ORGANIZATION", "LOCATION"]


def sample(sessions):
    pending = [os.getpid()]
    handles = processes = 0
    while pending:
        pid = pending.pop()
        proc = Path(f"/proc/{pid}")
        try:
            handles += len(list((proc / "fd").iterdir()))
            pending.extend(map(int, (proc / f"task/{pid}/children").read_text().split()))
            processes += 1
        except FileNotFoundError:
            continue
    return {"tree_rss_bytes": tree_rss(os.getpid()), "processes": processes, "fds": handles,
            "loaded_sessions": len(sessions.loaded)}


def measure(engine, profile, label):
    started = monotonic()
    engine.profiles.activate(profile["id"])
    activation = monotonic() - started
    timeline = [sample(engine.sessions)]
    elapsed = []
    expected = None
    request = {"action": "detect", "text": SOURCE, "entities": CATEGORIES, "language": "en"}
    for _ in range(13):
        started = monotonic()
        response = engine.dispatch(request)
        elapsed.append(monotonic() - started)
        current = response["detections"]
        if expected is None:
            expected = current
        elif current != expected:
            raise RuntimeError("Repeated fictional detections differed")
        timeline.append(sample(engine.sessions))
    long_source = (SOURCE + "\n") * 48
    started = monotonic()
    response = engine.dispatch({**request, "text": long_source})
    assert response["detections"]
    long_seconds = monotonic() - started
    timeline.append(sample(engine.sessions))
    assert set(engine.sessions.loaded) == model_refs(profile)
    return {"profile": label, "activation_seconds": round(activation, 4), "short_scalars": len(SOURCE),
            "first_short_seconds": round(elapsed[0], 4), "warm_repetitions": len(elapsed) - 1,
            "warm_median_seconds": round(median(elapsed[1:]), 4), "warm_max_seconds": round(max(elapsed[1:]), 4),
            "long_scalars": len(long_source), "long_seconds": round(long_seconds, 4), "samples": timeline}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path, help="disposable verified catalog copy")
    parser.add_argument("--optional-python", type=Path, help="isolated optional runtime in the same package")
    args = parser.parse_args()
    if not (args.catalog / "engine.sqlite3").is_file():
        parser.error("a pre-staged disposable model catalog is required")
    offline()
    with ExitStack() as stack:
        store = stack.enter_context(Store(args.catalog))
        sessions = stack.enter_context(ModelSessions(optional_python=args.optional_python, in_process_boundary=False))
        engine = Engine(store, sessions)
        models = store.installed()
        definition, _ = recommended_profile(list(library_entries(models)), DEFAULT_STEPS)
        default = engine.profiles.save(definition)
        profiles = [("default", default)]
        if args.optional_python:
            model, = [model for model in models if boundary_package(model)]
            step = {"component": "model:" + model["id"], "capability": Capability.DETECT}
            custom = {key: value for key, value in definition.items() if key != "recipe"}
            optional = engine.profiles.save({**custom, "name": "Fictional optional probe", "steps": [
                step, {"component": "exact-span", "capability": Capability.FUSE},
                {"component": "veil-ranking", "capability": Capability.RANK},
            ]})
            mixed = engine.profiles.save({**custom, "name": "Fictional mixed probe",
                                          "steps": [step, *custom["steps"]]})
            profiles += [("optional", optional), ("mixed", mixed), ("default_reactivated", default)]
        for label, profile in profiles:
            print(json.dumps(measure(engine, profile, label)), flush=True)
        engine.profiles.activate(None)
        for model_id in set().union(*(model_refs(profile) for _, profile in profiles)):
            with store.model_lease(model_id, exclusive=True):
                pass
        print(json.dumps({"unloaded": sample(sessions), "exclusive_leases_reacquired": True}), flush=True)


if __name__ == "__main__":
    main()
