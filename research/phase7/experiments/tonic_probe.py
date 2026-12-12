"""Run deterministic, local PrivacyBench replacement checks on authorized labels."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import random

from evaluation.phase7 import write_report
from evaluation.realworld_metrics import prf
from evaluation.semantic_cohorts import digest
from identity import Mention, associate, synthesis
from identity_study import MODES, SEED, append_counts, pair_metrics, replacement_metrics
from prepare import ROOT

SETS = ("aaron_pfizer", "camille_nike", "elena_stripe", "malik_spotify")
TYPES = {"NAME_GIVEN": ("PERSON", "given"), "NAME_FAMILY": ("PERSON", "family"),
         "NAME_FULL": ("PERSON", "full"), "EMAIL": ("EMAIL_ADDRESS", ""),
         "EMAIL_ADDRESS": ("EMAIL_ADDRESS", ""), "ORGANIZATION": ("ORGANIZATION", "full"),
         "DATE": ("DATE_TIME", "")}


def collect(directory, limit):
    for folder in SETS:
        path = directory / folder / "spans.jsonl"
        with path.open(encoding="utf-8") as stream:
            rows = sorted(map(json.loads, stream),
                          key=lambda r: sha256(r["text"].encode()).digest())
        accepted = 0
        for row in rows:
            text = row["text"]
            mentions = []
            last = 0
            for span in sorted(row["ground_truth_spans"], key=lambda item: (item["start"], -item["end"])):
                start, end = span["start"], span["end"]
                if not 0 <= start < end <= len(text) or text[start:end] != span["text"]:
                    continue
                if (span["label"] not in TYPES or len(span["characters"]) != 1 or start < last):
                    continue
                category, role = TYPES[span["label"]]
                mentions.append(Mention(start, end, category, role, span["characters"][0]))
                last = end
            if len([m for m in mentions if m.category == "PERSON"]) < 2:
                continue
            yield text, mentions
            accepted += 1
            if accepted >= limit:
                break


def main(args):
    directory = args.assets / "tonic"
    pairs = {name: (0, 0, 0) for name in ("exact", "aliases", "conservative")}
    metrics = {name: Counter() for name in MODES}
    rows = 0
    for rows, (text, mentions) in enumerate(collect(directory, args.per_group), 1):
        for method in pairs:
            gold = {i: m.subject for i, m in enumerate(mentions) if m.category == "PERSON"}
            pairs[method] = append_counts(pairs[method], pair_metrics(gold, associate(text, mentions, method)))
        for name, policy in MODES.items():
            values = synthesis(text, mentions, name, "en", random.Random(SEED + rows), policy)
            result, _ = replacement_metrics(text, mentions, values)
            metrics[name].update(result)
    write_report(args.output, {"status": "evaluated", "seed": SEED, "documents": rows,
                               "selection": "Digest-ordered documents with at least two verified person mentions",
                               "policy": "Subset of supported, uniquely owned, disjoint gold annotations",
                               "revision": "a558605ebae33fa8251661cbdec01f27984f3bfc", "license": "CC-BY-4.0",
                               "data_sha256": {key: digest(directory / key / "spans.jsonl") for key in SETS},
                               "deterministic_local_replacement_metrics": metrics,
                               "pairwise_local_metrics": {name: prf(c) for name, c in pairs.items()}})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, default=ROOT / "assets")
    parser.add_argument("--output", type=Path, default=ROOT / "results/tonic-local.json")
    parser.add_argument("--per-group", type=int, default=12)
    main(parser.parse_args())
