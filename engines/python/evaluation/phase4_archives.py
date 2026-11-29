#!/usr/bin/env python3
"""Verify and rescore the shortlisted variants in the six Phase 4 result ZIPs."""
import argparse
from collections import defaultdict
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from phase4_replay import read_rows
from realworld import add_record, digest, write_json
from realworld_metrics import MAPPING_HASH, VERSION, prf, score

# The operating points in the PDF were selected by global calibration F1.
VARIANTS = {
    "archive-p3-context": "default", "archive-p3-legacy": "default", "engine-context": "default",
    "local-nym": "bio-bias-05", "local-horizon": "o-bias-10", "nym-base": "argmax-30",
    "horizon-base": "bio-bias-05", "camel-msa": "bio-bias-05", "camel-mix": "bio-bias-05",
    "gliner-open": "threshold-70", "gliner2-pii": "threshold-70", "privacy-filter": "argmax-30",
    "lexical": "linear-svm-recall", "crf": "crf-recall", "finetune-horizon": "finetune-bio",
}


def inventory(archive):
    names = set()
    for member in archive.infolist():
        path = PurePosixPath(member.filename)
        if path.is_absolute() or ".." in path.parts or "\\" in member.filename or member.filename in names:
            raise ValueError("Unsafe or duplicate member in research archive")
        if member.file_size > 64 * 1024**2:
            raise ValueError("Oversized member in research archive")
        names.add(member.filename)
    return names


def archive_predictions(path, by_id):
    data, plans, origins, manifest = {}, {}, {}, {}
    with ZipFile(path) as outer:
        members = inventory(outer)
        for filename in sorted(members):
            if not filename.endswith(".zip"):
                continue
            raw = outer.read(filename)
            with ZipFile(BytesIO(raw)) as inner:
                files = inventory(inner)
                extract = lambda name: json.loads(inner.read(name))
                status = extract("status.json")
                manifest[PurePosixPath(filename).name] = {
                    "sha256": sha256(raw).hexdigest(),
                    "status": {k: v.get("state", v.get("status")) for k, v in status.items()},
                    "cohort_sha256": extract("cohort-manifest.json")["sha256"],
                }
                with inner.open("index.jsonl") as stream:
                    index = {r["id"]: r for r in map(json.loads, stream)}
                for job, variant in VARIANTS.items():
                    job_file = f"predictions/{job}.jsonl"
                    if job_file not in files or (not job.startswith("archive-")
                                                 and status.get(job, {}).get("state", status.get(job, {}).get("status")) != "complete"):
                        continue
                    plan = set(extract(f"plans/{job}.json"))
                    available = {}
                    with inner.open(job_file) as stream:
                        for record in map(json.loads, stream):
                            ident = record["id"]
                            if ident not in plan or ident in available:
                                raise ValueError("Duplicate or unplanned archived request")
                            if ident not in by_id:
                                raise ValueError("Archived data does not match the supplied cohort")
                            item = index[ident]
                            text = by_id[ident]["text"]
                            if (item["length"] != len(text)
                                    or item["text_sha256"] != sha256(text.encode()).hexdigest()):
                                raise ValueError("Archived source identity mismatch")
                            spans = record["variants"].get(variant)
                            available[ident] = None if record.get("error") or spans is None else [
                                {"start": s["start"], "end": s["end"], "entity_type": s["type"]} for s in spans]
                    if sum(v is not None for v in available.values()) > sum(
                            v is not None for v in data.get(job, {}).values()):
                        data[job], plans[job], origins[job] = available, plan, PurePosixPath(filename).name
    return data, plans, origins, manifest


def totals(by_id, keys, predictions):
    measures, status = {}, defaultdict(int)
    for ident in keys:
        observed = predictions.get(ident)
        status["missing" if ident not in predictions else "failed" if observed is None else "complete"] += 1
        result = score(by_id[ident], observed or [])
        add_record(measures, {k: result[k] for k in ("scores", "mentions", "documents", "labels")})
    if measures:
        measures["scores"] = {k: prf(v) for k, v in measures["scores"].items()}
    return {"planned": len(keys), "status": dict(status), **measures}


def run(args):
    by_id = {r["id"]: r for r in read_rows(args.cohort)}
    data, plans, origins, archives = archive_predictions(args.archive, by_id)
    report = {"version": VERSION, "mapping_sha256": MAPPING_HASH, "archive_sha256": digest(args.archive),
              "archives": archives, "jobs": {}, "pairs": {}}
    for name, predicted in data.items():
        groups = defaultdict(set)
        for ident in plans[name]:
            row = by_id[ident]
            groups[f"{row['role']}/{row['suite']}/{row['lang']}"].add(ident)
        report["jobs"][name] = {"source": origins[name], "variant": VARIANTS[name],
                                "groups": {g: totals(by_id, keys, predicted) for g, keys in groups.items()}}
    for alternative in ("finetune-horizon", "nym-base", "camel-msa"):
        if alternative not in data or "engine-context" not in data:
            continue
        left, right = data["engine-context"], data[alternative]
        groups = defaultdict(set)
        for ident in plans["engine-context"] & plans[alternative]:
            row = by_id[ident]
            if row["role"] in ("heldout", "exposed"):
                groups[f"{row['role']}/{row['suite']}/{row['lang']}"].add(ident)
        report["pairs"][alternative] = {}
        for group, keys in groups.items():
            usable = {ident for ident in keys if left.get(ident) is not None and right.get(ident) is not None}
            union = {ident: left[ident] + right[ident] for ident in usable}
            report["pairs"][alternative][group] = {
                "matched_plans": len(keys), "completed_on_both": len(usable),
                "baseline": totals(by_id, usable, left), "alternative": totals(by_id, usable, right),
                "unreconciled_union": totals(by_id, usable, union),
            }
    write_json(args.output, report)
    print(len(data), "jobs rescored from", len(archives), "archives")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("archive", "cohort", "output"):
        parser.add_argument("--" + flag, type=Path, required=True)
    run(parser.parse_args())
