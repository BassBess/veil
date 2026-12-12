"""Compare v1, full-span proposals and bounded residual review before synthesis."""
import argparse
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
import random

import numpy as np

from evaluation.phase7 import run_one, setup_profiles, write_report
from evaluation.realworld_metrics import char_counts, prf, union
from evaluation.semantic_models import Encoder, specialist
from identity import synthesis
from identity_study import fixture_rows, matched_predictions, replacement_metrics, SEED
from learning import Candidate, joint_scores, select, structured
from prepare import ROOT, encode
from residual import apply_scan
from veil_engine.components import algorithms
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions


def run(args):
    offline()
    frozen = json.loads((ROOT / "results/detection-study.json").read_text())
    bias = frozen["frozen_operating_points"]["joint"]
    with np.load(args.artifacts / "joint.npz", allow_pickle=False) as data:
        head = {k: data[k] for k in data.files}
    encoder = Encoder(args.assets, "minilm", 2)
    yalen = Encoder(args.assets, "yalen", 2)
    registry = algorithms()
    modes = ("gold", "v1", "v1+joint", "v1+joint+residual-yalen")
    report = {mode: Counter() for mode in modes}
    with Store(args.assets / "v1-catalog") as store, ModelSessions() as sessions:
        profiles, _ = setup_profiles(store, registry)
        for i, (language, source, gold) in enumerate(fixture_rows()):
            row = {"text": source, "language": language}
            found, _, _, _, error = run_one(row, profiles["v1"], store, sessions, registry)
            baseline = [Candidate(hit["start"], hit["end"], hit["entity_type"], hit["confidence"], "v1", False)
                        for hit in found if not hit.get("requires_review")]
            positions, features = encode(encoder, source)
            logits, _ = joint_scores(head, features.astype(np.float32))
            proposed = structured(source, positions, logits, bias)
            proposed = [replace(c, category=c.category if c.category in {
                "PERSON", "DATE_TIME", "ORGANIZATION", "LOCATION"} else "UNKNOWN")
                        for c in proposed]
            hybrid = select(proposed, baseline)
            refined = apply_scan(row, hybrid, lambda visible: [
                Candidate(a, b, category, .5, "yalen")
                for a, b, category in specialist(yalen, visible)])
            gold_keys = {(m.start, m.end, m.category) for m in gold}
            for name, spans in zip(modes, (None, baseline, hybrid, refined), strict=True):
                if spans is None:
                    mentions, matched = gold, len(gold)
                else:
                    # This simulation separately measures all visible proposals if reviewed.
                    items = [{"start": c.start, "end": c.end, "entity_type": c.category} for c in spans]
                    mentions, matched = matched_predictions(source, gold, items)
                replacements = synthesis(source, mentions, "context", language,
                                         random.Random(SEED + i), "preserve")
                values, _ = replacement_metrics(source, mentions, replacements)
                mask = union((m.start, m.end) for m in mentions)
                for kind, filter_ in (("direct", lambda m: m.category in {"PERSON", "EMAIL_ADDRESS"}),
                                      ("indirect", lambda m: m.category == "INDIRECT_IDENTIFIER")):
                    sensitive = union((m.start, m.end) for m in gold if filter_(m))
                    count = char_counts(sensitive, mask)
                    values["remaining_" + kind + "_characters"] += count[2]
                    values["gold_" + kind + "_characters"] += count[0] + count[2]
                values.update(tp=matched, fp=len(mentions) - matched, fn=len(gold_keys) - matched,
                              incomplete=int(name != "gold" and bool(error)))
                report[name].update(values)
    write_report(args.output, {"status": "evaluated", "seed": SEED, "documents": 16,
                               "selection": "Visible suggestions are treated as approved only in simulation",
                               "algorithm": "Fictional four-language fixture, preselected v1 + joint head, graph synthesis and one residual Yalen pass",
                               "runs": {k: {"counts": v, "typed_exact": prf([v["tp"], v["fp"], v["fn"]])}
                                        for k, v in report.items()}})


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--assets", type=Path, default=ROOT / "assets")
    p.add_argument("--artifacts", type=Path, default=ROOT / "artifacts")
    p.add_argument("--output", type=Path, default=ROOT / "results/identity-combination.json")
    run(p.parse_args())
