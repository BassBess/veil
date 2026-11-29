#!/usr/bin/env python3
"""Compare archived model outputs locally without emitting source or offsets."""
import argparse
from collections import Counter
from hashlib import file_digest, sha256
import json
from pathlib import Path
import resource
from time import monotonic

from phase4_probes import fixture_rows as phase4_rows
from phase4_replay import cohort
from phase5_probes import fixture_rows as phase5_rows
from veil_engine.components import EngineError
from veil_engine.model_store import Store
from veil_engine.pipeline import run_detection
from veil_engine.profiles import model_refs
from veil_engine.research_trace import capture
from veil_engine.service import Engine, offline


def compare(engine, rows, archive, phase4, study):
    manifest = json.loads((archive / "manifest.json").read_text())
    if not phase4.is_file() or not study.is_file():
        raise ValueError("A required local cohort file is unavailable.")
    for key, path in (("phase4", phase4), ("study", study)):
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != manifest["data"][key]:
                raise ValueError("The cohort fingerprint differs.")
    plan = json.loads((archive / "plan.json").read_text())
    if sha256("".join(plan).encode()).hexdigest() != manifest["plan_sha256"]:
        raise ValueError("The archived plan fingerprint differs.")
    with (archive / "results.jsonl").open() as stream:
        expected = {item["id"]: item for item in map(json.loads, stream)}
    if set(plan) != set(expected) or len(plan) != len(expected):
        raise ValueError("The archive differs from its plan.")
    profile = engine.profiles.validate(manifest["settings"]["profile"])
    for key in model_refs(profile):
        model = engine.store.model(key)
        if manifest["models"][key] != model["files"]:
            raise ValueError("The model metadata fingerprint differs.")
        for name, info in model["files"].items():
            with (engine.store.models / key / name).open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() != info["sha256"]:
                    raise ValueError("The verified model digest differs.")

    def ranges(spans):
        return [(span["start"], span["end"], span["entity_type"]) for span in spans]

    started = monotonic()
    counts = Counter()
    for index, row_id in enumerate(plan, 1):
        row = rows[row_id]
        previous = expected[row_id]
        try:
            with capture():
                result = run_detection(row["text"], manifest["settings"]["entities"], row["lang"],
                                       profile=profile, store=engine.store, sessions=engine.sessions)
            state, actual = "complete", result["detections"]
        except EngineError as error:
            state, actual = error.code, []
        counts["requests"] += 1
        counts["matched_status"] += state == previous["status"]
        counts["matched_spans"] += ranges(actual) == ranges(previous["spans"])
        if index % 100 == 0:
            print(json.dumps(counts), flush=True)
    print(json.dumps({**counts, "elapsed_seconds": round(monotonic() - started, 2),
                      "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}), flush=True)
    return counts["requests"] == counts["matched_status"] == counts["matched_spans"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True, help="disposable verified catalog copy")
    parser.add_argument("--phase4", type=Path, required=True)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--archive", type=Path, action="append", required=True)
    args = parser.parse_args()
    offline()
    if not (args.catalog / "engine.sqlite3").is_file():
        raise ValueError("A pre-staged verified catalog is required.")
    engine = Engine(Store(args.catalog))
    rows = {row["id"]: row for row in [*cohort(args.phase4, args.study), *phase4_rows(), *phase5_rows()]}
    matched = [compare(engine, rows, entry, args.phase4, args.study) for entry in args.archive]
    if not all(matched):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
