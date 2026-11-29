#!/usr/bin/env python3
"""Replay fixed Phase 4 rows through Veil using an isolated model catalog."""
import argparse
from collections import defaultdict
from contextlib import nullcontext
import fcntl
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import resource
import sqlite3
from time import monotonic

from realworld import bind_checkpoint, checkpoint_rows, digest, private_directory, write_json
from realworld_live import trace_metrics
from phase4_probes import fixture_rows
from phase5_probes import fixture_rows as phase5_rows
from veil_engine.components import EngineError
from veil_engine.model_store import Store
from veil_engine.pipeline import run_detection
from veil_engine.profiles import model_refs
from veil_engine.research_trace import capture
from veil_engine.service import Engine, offline

SEED = "veil-phase4-engine-r1|"


def read_rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def cohort(phase4, study):
    rows = [r for r in read_rows(phase4) if r["suite"] != "tab"]
    rows.extend({**r, "role": "exposed"} for r in read_rows(study) if r["suite"] == "tab")
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Repeated cohort ID")
    return rows


def choose(rows, *, roles, calibration_cap, exposed_cap, tab_only, no_tab):
    groups, tab = defaultdict(list), []
    for row in rows:
        if row["role"] not in roles:
            continue
        if row["suite"] == "tab":
            tab.append(row)
        elif not tab_only:
            groups[row["role"], row["suite"], row["lang"]].append(row)
    for (role, _, _), group in sorted(groups.items()):
        ordered = sorted(group, key=lambda row: sha256((SEED + row["id"]).encode()).digest())
        cap = calibration_cap if role == "cal" else exposed_cap if role == "exposed" else len(ordered)
        yield from ordered[:cap]
    if not no_tab:
        yield from tab


def run(args):
    os.umask(0o077)
    results = args.results.resolve()
    library = args.library.resolve()
    if args.results.is_symlink() or results.is_relative_to(library) or library.is_relative_to(results):
        raise ValueError("Use sibling private results and staged-library directories")
    private_directory(results)
    with (results / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        replay(args, results, library)


def replay(args, results, library):
    # Model artifacts are in a research copy. Only the disposable catalog can be written.
    work = results / "catalog"
    work.mkdir(mode=0o700, exist_ok=True)
    if not (work / "engine.sqlite3").exists():
        with sqlite3.connect((library / "engine.sqlite3").as_uri() + "?mode=ro", uri=True) as source:
            with sqlite3.connect(work / "engine.sqlite3") as target:
                source.backup(target)
    models = work / "models"
    if not models.exists():
        models.symlink_to(library / "models", target_is_directory=True)
    if not models.is_symlink() or models.resolve() != (library / "models").resolve():
        raise ValueError("The staged model path changed")
    os.environ.update({key: str(work / key) for key in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME")})
    offline()
    store = Store(work)
    engine = Engine(store)
    if args.recipe:
        profile = json.loads(args.recipe.read_text())
    else:
        profile = engine.profiles.get(engine.profiles.active_id())
    profile = engine.profiles.validate(profile)
    if args.phase5_only:
        selected = list(phase5_rows())
    elif args.authored_only or args.all_authored:
        selected = list(fixture_rows())
        if args.all_authored:
            selected.extend(phase5_rows())
    else:
        selected = list(choose(cohort(args.phase4, args.study), roles=args.roles,
                               calibration_cap=args.calibration_cap, exposed_cap=args.exposed_cap,
                               tab_only=args.tab_only, no_tab=args.no_tab))
    if args.only_language:
        selected = [row for row in selected if row["lang"] == args.only_language]
    entities = args.entities.split(",") if args.entities is not None and args.entities else (
        [] if args.entities == "" else None)
    plan = [row["id"] for row in selected]
    manifest = {
        "source": {p.name: digest(p) for p in Path(__import__("veil_engine").__file__).parent.iterdir()
                   if p.is_file() and p.suffix in {".py", ".json"}},
        "data": {"phase4": digest(args.phase4), "study": digest(args.study)},
        "harness": {"replay": digest(Path(__file__)),
                    "authored": digest(Path(__file__).with_name("phase4_probes.py")),
                    "phase5_authored": digest(Path(__file__).with_name("phase5_probes.py"))},
        "models": {key: store.model(key)["files"] for key in sorted(model_refs(profile))},
        "runtime": {name: version(name) for name in ("onnxruntime", "tokenizers", "numpy")},
        "settings": {"profile": profile, "entities": entities, "trace": args.trace},
        "plan_sha256": sha256("".join(plan).encode()).hexdigest(),
    }
    bind_checkpoint(results / "manifest.json", manifest)
    write_json(results / "plan.json", plan)
    output = results / "results.jsonl"
    done = {row["id"] for row in checkpoint_rows(output)}
    if not done <= set(plan):
        raise ValueError("Checkpoint contains unplanned rows")
    with output.open("a", encoding="utf-8", buffering=1) as stream:
        for index, row in enumerate(selected, 1):
            if row["id"] in done:
                continue
            metrics, start = [], monotonic()
            try:
                with capture() if args.trace else nullcontext() as observed:
                    output = run_detection(row["text"], entities, row["lang"], profile=profile,
                                           store=store, sessions=engine.sessions, metrics=metrics)
                spans = [{k: item[k] for k in ("entity_type", "start", "end", "requires_review") if k in item}
                         for item in output["detections"]]
                status = "complete"
            except EngineError as error:
                status, spans = error.code, []
            record = {"id": row["id"], "status": status, "spans": spans,
                      "calls": sum(item["model_calls"] for item in metrics),
                      "ms": round((monotonic() - start) * 1000, 3),
                      "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
            if args.trace and status == "complete":
                record["trace"] = trace_metrics(observed, row, spans)
            if status == "complete" and "adjudication" in output:
                record["adjudication"] = output["adjudication"]
            record["skips"] = {item["component"]: item["decision"] for item in metrics
                               if item["decision"].startswith("skipped_")}
            stream.write(json.dumps(record, allow_nan=False) + "\n")
            if index == 1 or index % 40 == 0:
                print(index, len(plan), status, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("phase4", "study", "library", "results"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--recipe", type=Path)
    parser.add_argument("--roles", nargs="+", choices=("cal", "exposed", "heldout"),
                        default=("cal", "exposed", "heldout"))
    parser.add_argument("--calibration-cap", type=int, default=22)
    parser.add_argument("--exposed-cap", type=int, default=32)
    parser.add_argument("--entities")
    parser.add_argument("--only-language", choices=("ar", "en", "es", "fr"))
    parser.add_argument("--trace", action="store_true", help="record content-free candidate-stage counts")
    subset = parser.add_mutually_exclusive_group()
    subset.add_argument("--tab-only", action="store_true")
    subset.add_argument("--no-tab", action="store_true")
    subset.add_argument("--authored-only", action="store_true")
    subset.add_argument("--all-authored", action="store_true")
    subset.add_argument("--phase5-only", action="store_true")
    run(parser.parse_args())
