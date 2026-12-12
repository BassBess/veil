"""Prepare missing blind v1 predictions. This stage never accesses gold spans or scores."""
from pathlib import Path
import fcntl

import numpy as np

from evaluation.phase7 import run_one, setup_profiles
from fits import atomic, fingerprint
from inputs import ASSET_ROOT, cache, digest, split_hash
from prepare import path_for
from veil_engine.components import algorithms
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions

STATE = cache / "phase75"


def tab_inputs():
    import json
    from evaluation.semantic_cohorts import choose

    rows = json.loads((ASSET_ROOT / "tab-pinned/echr_test.json").read_bytes())
    return choose([(r["doc_id"], {"official_id": r["doc_id"], "text": r["text"], "language": "en"})
                   for r in rows], "tab-test", 127)


def code_and_catalog(store):
    return {"engine_code": {
        str(p): digest(p) for p in sorted(Path("engines/python/veil_engine").rglob("*"))
        if p.is_file() and p.suffix in {".py", ".json"}}, "installed": store.installed()}


def recovery_folder(store, rows, v1):
    return STATE / "v1" / fingerprint({"inputs": code_and_catalog(store), "profile": v1,
                                       "tab_test": split_hash(rows)})


def source_key(row):
    return row["language"] + "\n" + row["text"]


def main():
    offline()
    rows = tab_inputs()
    registry = algorithms()
    with Store(ASSET_ROOT / "v1-catalog", readonly=True) as store, ModelSessions() as sessions:
        profiles, _ = setup_profiles(store, registry)
        v1 = profiles["v1"]
        folder = recovery_folder(store, rows, v1)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (folder / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            needed = [r for r in rows if not path_for(cache, "v1", source_key(r)).exists()]
            print("blind v1 missing historical cache documents", len(needed), flush=True)
            for i, row in enumerate(needed):
                local = path_for(folder, "v1", source_key(row))
                if local.exists():
                    continue
                spans, _, ms, memory, error = run_one(row, v1, store, sessions, registry)
                print("blind v1", i + 1, len(needed), round(ms), error or "ok", flush=True)
                atomic(local, lambda stream: np.savez(stream, error=np.array(error or ""),
                    spans=np.asarray([(x["start"], x["end"], x["entity_type"]) for x in spans],
                                     dtype="U40").reshape(-1, 3),
                    score=np.asarray([x.get("confidence", .5) for x in spans]),
                    review=np.asarray([x.get("requires_review", False) for x in spans]), ms=ms, memory=memory))


if __name__ == "__main__":
    main()
