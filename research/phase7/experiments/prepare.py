"""Cache source-aligned features and matched detector predictions by document."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from evaluation.phase7 import run_one, setup_profiles, write_report
from evaluation.semantic_cohorts import load
from evaluation.semantic_models import ASSETS, REVISIONS, Encoder, privacy_filter, specialist
from veil_engine.components import algorithms
from veil_engine.controller import memory_bytes
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "manifests/protocol.json"
WINDOW = {"limit": 160, "halo": 24}
PROFILES = ("core", "horizon", "nym", "v1", "v1-roles")


def path_for(cache, variant, source):
    key = sha256(source.encode("utf-8")).hexdigest()
    return cache / variant / key[:2] / f"{key}.npz"


def feature_path(cache, source, salt="-complete"):
    revision = REVISIONS["minilm"].split("@")[1]
    return path_for(cache, f"minilm-{revision}-160-24{salt}", source)


def write_arrays(path, **arrays):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_suffix(".partial")
    with temporary.open("wb") as stream:
        np.savez(stream, **arrays)
    temporary.replace(path)


def encode(encoder, text):
    windows = list(encoder.windows(text, **WINDOW))
    if not windows:
        return np.empty((0, 2), dtype=np.int32), np.empty((0, 384), dtype=np.float16)
    return (np.asarray([p for offsets, _ in windows for p in offsets], dtype=np.int32),
            np.concatenate([values for _, values in windows]).astype(np.float16))


def main(args):
    offline()
    protocol = json.loads(PROTOCOL.read_text())
    sizes = {k: v for phase in ("train", "development", "evaluation")
             for k, v in protocol[phase].items()}
    registry = algorithms()
    args.cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    summary = {"target": args.target, "threads": args.threads, "cohorts": {}}
    with ExitStack() as stack:
        if args.target in {"minilm", "minilm-legacy", "yalen", "opf"}:
            model = "minilm" if args.target == "minilm-legacy" else args.target
            encoder = Encoder(args.assets, model, args.threads, legacy_tokenizer=args.target == "minilm-legacy")
            summary.update(cold_ms=encoder.cold_ms, revision=REVISIONS[model], artifacts=ASSETS[model])
        elif args.target == "presidio":
            from presidio_analyzer import AnalyzerEngine

            started = perf_counter()
            import spacy
            from presidio_analyzer.nlp_engine import SpacyNlpEngine
            from presidio_analyzer.predefined_recognizers import EmailRecognizer
            from veil_engine.detector import OfflineEmailRecognizer

            nlp = SpacyNlpEngine(models=[{"lang_code": "en", "model_name": "en_core_web_sm"}])
            nlp.nlp = {"en": spacy.load("en_core_web_sm")}
            analyzer = AnalyzerEngine(nlp_engine=nlp)
            analyzer.registry.remove_recognizer(EmailRecognizer.__name__)
            analyzer.registry.add_recognizer(OfflineEmailRecognizer(
                name=EmailRecognizer.__name__, supported_language="en"))
            summary["cold_ms"] = (perf_counter() - started) * 1000
        else:
            store = stack.enter_context(Store(args.assets / "v1-catalog"))
            profiles, installed = setup_profiles(store, registry)
            summary["models"] = [{"source": model.get("source"), "files": model["files"]}
                                 for model in installed]
            sessions = ModelSessions()
        for cohort in args.cohorts:
            rows, digest = load(args.assets, cohort, sizes[cohort])
            failures = []
            completed = reused = 0
            for number, row in enumerate(rows):
                source = row["text"]
                # Language participates in detector cache keys. Frozen encoding is language agnostic.
                detector_key = row["language"] + "\n" + source
                path = (feature_path(args.cache, source, "" if args.target == "minilm-legacy" else "-complete")
                        if args.target.startswith("minilm") else path_for(args.cache, args.target, detector_key))
                if path.exists():
                    reused += 1
                    continue
                started = perf_counter()
                try:
                    if args.target.startswith("minilm"):
                        offsets, features = encode(encoder, source)
                        write_arrays(path, offsets=offsets, features=features,
                                     ms=(perf_counter() - started) * 1000)
                    elif args.target in PROFILES:
                        found, _, ms, memory, error = run_one(
                            row, profiles[args.target], store, sessions, registry)
                        if error is not None:
                            failures.append({"position": number, "error": error})
                            continue
                        spans = [(x["start"], x["end"], x["entity_type"]) for x in found]
                        write_arrays(path, spans=np.asarray(spans, dtype="U40").reshape(-1, 3),
                                     score=np.asarray([x.get("confidence", .5) for x in found]),
                                     review=np.asarray([x.get("requires_review", False) for x in found]),
                                     ms=ms, memory=memory or 0)
                    else:
                        if args.target == "presidio":
                            if row["language"] != "en":
                                failures.append({"position": number, "error": "unsupported_language"})
                                continue
                            found = analyzer.analyze(text=source, language="en")
                            spans = {(x.start, x.end, x.entity_type) for x in found}
                        else:
                            fn = specialist if args.target == "yalen" else privacy_filter
                            spans = fn(encoder, source)
                        write_arrays(path, spans=np.asarray(sorted(spans), dtype="U40").reshape(-1, 3),
                                     ms=(perf_counter() - started) * 1000)
                    completed += 1
                except (RuntimeError, ValueError) as exc:
                    failures.append({"position": number, "error": type(exc).__name__})
            summary["cohorts"][cohort] = {"documents": len(rows), "sha256": digest, "executed": completed,
                                          "reused": reused, "failures": failures}
            summary["sampled_process_bytes"] = memory_bytes()
            write_report(args.output, summary)
            print(args.target, cohort, completed, reused, len(failures), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("minilm", "minilm-legacy", "presidio", "yalen", "opf", *PROFILES))
    parser.add_argument("cohorts", nargs="+")
    parser.add_argument("--assets", type=Path, default=ROOT / "assets")
    parser.add_argument("--cache", type=Path, default=ROOT / "private-cache")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--threads", type=int, default=2)
    main(parser.parse_args())
