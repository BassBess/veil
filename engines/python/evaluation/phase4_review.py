#!/usr/bin/env python3
"""Local candidate adjudication for a permissioned, source-grouped research corpus."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path

from phase4_replay import read_rows
from realworld import bind_checkpoint, checkpoint_rows, digest, private_directory
from veil_engine.model_store import Store
from veil_engine.pipeline import run_detection
from veil_engine.research_trace import capture
from veil_engine.service import Engine, offline

STAGES = {"core_raw_recognizers", "core_anchors", "mapped_decoded", "adapter_retained",
          "after_anchors", "before_fusion", "selected"}
RATINGS = {"s": "sensitive", "n": "ordinary", "u": "unknown"}


def candidates(trace, text):
    if trace.dropped:
        raise ValueError("Candidate trace was truncated. Use a shorter source segment.")
    positions = defaultdict(set)
    for component, stage, a, b, category, *_ in trace.events:
        if stage in STAGES and isinstance(category, str) and 0 <= a < b <= len(text):
            positions[a, b, category].add((stage, component))
    return sorted(positions.items())


def review(args):
    os.umask(0o077)
    if not args.permissioned:
        raise ValueError("Permissioned local adjudication requires --permissioned")
    out = args.output.resolve()
    if args.output.is_symlink() or out.is_relative_to(args.library.resolve()):
        raise ValueError("Use a separate private output directory")
    private_directory(out)
    bind_checkpoint(out / "manifest.json", {"corpus_sha256": digest(args.corpus),
                                           "profile_sha256": digest(args.profile), "policy": args.policy})
    path = out / "annotations.jsonl"
    done = {r["id"] for r in checkpoint_rows(path)}
    offline()
    engine = Engine(Store(args.library))
    profile = engine.profiles.validate(json.loads(args.profile.read_text()))
    rows = read_rows(args.corpus)
    groups = defaultdict(set)
    for row in rows:
        groups[row["cluster"]].add(row["role"])
        if row["role"] not in ("train", "cal", "locked"):
            raise ValueError("Supply permissioned train, cal, or locked rows")
    if any(len(roles) != 1 for roles in groups.values()):
        raise ValueError("A source group cannot cross partitions")
    with open("/dev/tty", "r", encoding="utf-8") as answers, open(
            "/dev/tty", "w", encoding="utf-8", buffering=1) as terminal, path.open("a", buffering=1) as file:
        for row in rows:
            text = row["text"]
            with capture(120_000) as trace:
                run_detection(text, None, row["lang"], profile=profile, store=engine.store, sessions=engine.sessions)
            for (start, end, category), provenance in candidates(trace, text):
                ident = sha256(json.dumps([row["id"], start, end, category]).encode()).hexdigest()
                if ident in done:
                    continue
                snippet = [text[max(0, start - 80):start], text[start:end], text[end:end + 80]]
                print(category, json.dumps(snippet, ensure_ascii=False), file=terminal)
                print("[s] sensitive  [n] ordinary  [u] unknown  [q] quit", file=terminal)
                while True:
                    answer = answers.readline().strip().lower()
                    if answer in ("q", ""):
                        return
                    if answer in RATINGS:
                        break
                file.write(json.dumps({"id": ident, "role": row["role"], "category": category,
                                       "source_group": sha256(row["cluster"].encode()).hexdigest(),
                                       "start": start, "end": end, "rating": RATINGS[answer],
                                       "provenance": sorted(provenance)}) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("library", "profile", "corpus", "output"):
        p.add_argument("--" + flag, type=Path, required=True)
    p.add_argument("--policy", choices=("selected_categories", "specified_subject"), required=True)
    p.add_argument("--permissioned", action="store_true")
    review(p.parse_args())
