"""Content-free, span-only Spanish clinical regression on MEDDOCAN's test split."""
import argparse
from collections import Counter
from hashlib import md5, sha256
import json
from pathlib import Path, PurePosixPath
from statistics import median
import subprocess
from zipfile import ZipFile

from evaluation.phase7 import run_one, setup_profiles, write_report
from evaluation.realworld_metrics import char_counts, counts, prf, union
from veil_engine.components import algorithms
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions

PUBLISHER_MD5 = "6a09eb975580fdf56bc7041eadc9c921"
CONFIGS = ("core-context", "v1", "v1-roles")
DOCUMENT_COUNT = 16
SEED = "veil-phase7-meddocan-v1"


def clinical_rows(archive):
    names = set(archive.namelist())
    annotated = [name for name in names if name.endswith(".ann") and name[:-4] + ".txt" in names
                 and "test" in map(str.lower, PurePosixPath(name).parts)]
    if len(annotated) < DOCUMENT_COUNT:
        raise ValueError("The official archive has no sufficient BRAT test split")
    ordered = sorted(annotated, key=lambda name: sha256((SEED + name).encode()).digest())
    for name in ordered[:DOCUMENT_COUNT]:
        text = archive.read(name[:-4] + ".txt").decode("utf-8")
        gold = set()
        for line in archive.read(name).decode("utf-8").splitlines():
            if not line.startswith("T"):
                continue
            annotation = line.split("\t", 2)[1].split(" ", 1)[1]
            for fragment in annotation.split(";"):
                start, end = map(int, fragment.split())
                if not 0 <= start < end <= len(text):
                    raise ValueError("An official annotation offset is invalid")
                gold.add((start, end))
        yield {"language": "es", "text": text, "gold": gold}


def main(args):
    data = args.archive.read_bytes()
    if md5(data, usedforsecurity=False).hexdigest() != PUBLISHER_MD5:
        raise SystemExit("Archive differs from the official MEDDOCAN v1 publisher checksum")
    offline()
    with ZipFile(args.archive) as archive:
        rows = list(clinical_rows(archive))
    result = {
        "schema": 1, "dataset": "MEDDOCAN v1.0", "source": "https://zenodo.org/records/4279323",
        "license": "CC BY 4.0", "archive_sha256": sha256(data).hexdigest(),
        "evidence": "external regression, unknown training exposure; untyped official test subset",
        "source_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "seed": SEED, "scheduled_documents": len(rows), "runs": {},
    }
    with Store(args.catalog) as store, ModelSessions() as sessions:
        registry = algorithms()
        profiles, installed = setup_profiles(store, registry)
        result["models"] = [{k: model[k] for k in ("id", "name", "version", "files", "license")}
                            for model in installed]
        for name in CONFIGS:
            if name not in profiles:
                result["runs"][name] = {"status": "blocked", "reason": "Pinned ONNX catalog is unavailable"}
                continue
            character, spans = [0, 0, 0], [0, 0, 0]
            status, times = Counter(), []
            complete = review = 0
            for row in rows:
                detections, _, elapsed, _, error = run_one(row, profiles[name], store, sessions, registry)
                status[error or "complete"] += 1
                times.append(elapsed)
                predicted = {(item["start"], item["end"]) for item in detections}
                values = char_counts(union(row["gold"]), union(predicted))
                character = [a + b for a, b in zip(character, values, strict=True)]
                spans = [a + b for a, b in zip(spans, counts(row["gold"], predicted), strict=True)]
                complete += bool(row["gold"]) and values[2] == 0
                review += sum(bool(item.get("requires_review")) for item in detections)
            result["runs"][name] = {"status": dict(status), "profile": profiles[name],
                                     "character": prf(character), "exact": prf(spans),
                                     "complete_positive": complete, "review_suggestions": review,
                                     "median_ms": median(times)}
            print(name, dict(status), flush=True)
    write_report(args.output, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args())
