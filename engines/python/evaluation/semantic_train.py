"""Fit and calibrate a privacy head over separate TAB or SPIA partitions."""

import argparse
from pathlib import Path
from time import perf_counter

import numpy as np

from evaluation.phase7 import write_report
from evaluation.realworld_metrics import char_counts, prf, union
from evaluation.semantic_cohorts import SEED, digest, load
from evaluation.semantic_head import extract, probabilities, train
from evaluation.semantic_models import ASSETS, REVISIONS, Encoder
from veil_engine.controller import memory_bytes
from veil_engine.local_only import offline


THRESHOLDS = (.50, .65, .80, .90, .95)


def calibrate(encoder, head, rows):
    metrics = {value: [0, 0, 0] for value in THRESHOLDS}
    quasi = {value: [0, 0, 0] for value in THRESHOLDS}
    for row in rows:
        text = row["text"]
        gold = union(row["gold"])
        quasi_gold = union((a, b) for a, b, _, policy in row["gold"] if policy == "QUASI")
        offsets, distribution = probabilities(encoder, head, text)
        for threshold in THRESHOLDS:
            extracted = extract(text, offsets, distribution, threshold)
            for totals, result in (
                (metrics, char_counts(gold, union(extracted))),
                (quasi, char_counts(quasi_gold, union(span for span in extracted if span[2] == "QUASI"))),
            ):
                totals[threshold] = [a + b for a, b in zip(totals[threshold], result, strict=True)]
    chosen = max(THRESHOLDS, key=lambda t: (prf(quasi[t])["f1"] or 0, prf(metrics[t])["f1"] or 0, t))
    return chosen, {str(t): {"overall": prf(metrics[t]), "quasi": prf(quasi[t])} for t in THRESHOLDS}


def main(args):
    offline()
    train_rows, train_sha = load(args.assets, f"{args.corpus}-train", args.train_count)
    calibration, calibration_sha = load(args.assets, f"{args.corpus}-dev", args.calibration_count)
    encoder = Encoder(args.assets, "minilm", args.threads, legacy_tokenizer=args.legacy_tokenizer)
    started = perf_counter()
    head, training = train(encoder, train_rows, lambda n: print(f"Encoded {n} training documents", flush=True))
    np.savez(args.head, **head)
    threshold, points = calibrate(encoder, head, calibration)
    write_report(args.output, {
        "status": "complete", "corpus": args.corpus, "cohort_seed": SEED, "thread_count": args.threads, "legacy_tokenizer": args.legacy_tokenizer,
        "train_sha256": train_sha, "calibration_sha256": calibration_sha,
        "head_sha256": digest(args.head), "head_bytes": args.head.stat().st_size,
        "encoder_revision": REVISIONS["minilm"], "encoder_artifacts": ASSETS["minilm"],
        "train": training, "calibration_documents": len(calibration),
        "calibration": points, "selected_threshold": threshold,
        "selection": "Highest quasi character F1, then overall character F1, then higher threshold",
        "training_and_calibration_seconds": perf_counter() - started, "sampled_process_bytes": memory_bytes(),
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--corpus", choices=("tab", "spia"), default="tab")
    parser.add_argument("--train-count", type=int, default=192)
    parser.add_argument("--calibration-count", type=int, default=32)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--head", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--legacy-tokenizer", action="store_true")
    main(parser.parse_args())
