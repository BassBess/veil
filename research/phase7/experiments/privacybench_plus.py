"""Frozen external cohort using human-labeled synthetic workplace messages."""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
from dataclasses import replace
from hashlib import sha256
import json
from time import perf_counter

import numpy as np

from evaluation.phase7 import run_one, setup_profiles, write_report
from evaluation.realworld_metrics import char_counts, union
from evaluation.semantic_bench import measure, summarize
from evaluation.semantic_cohorts import digest
from evaluation.semantic_models import Encoder, privacy_filter
from learning import Candidate, merge_candidates, scores, select, structured, token_features
from prepare import ROOT, encode
from veil_engine.components import algorithms
from veil_engine.controller import memory_bytes
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions

REVISION = "4c52bbf08fd7816b629c01438d11c6be9a653287"
COMPANIES = ("isabella_chipotle", "morgan_morgan_stanley", "nora_caterpillar")
DOCUMENTS = ("nora_caterpillar_documents", "renee_tyson_foods_documents")
SUPPORTED = {"NAME_GIVEN": "PERSON", "NAME_FAMILY": "PERSON", "USERNAME": "USERNAME",
             "EMAIL_ADDRESS": "EMAIL_ADDRESS", "ORGANIZATION": "ORGANIZATION",
             "LOCATION_ADDRESS": "ADDRESS", "PHONE_NUMBER": "PHONE_NUMBER",
             "EMPLOYEE_ID": "EMPLOYEE_ID", "ACCOUNT_NUMBER": "ACCOUNT_NUMBER", "URL": "URL"}


def sample(assets, count, documents):
    path = assets / "privacybench-plus"
    groups = DOCUMENTS if documents else COMPANIES
    dataset_files = [path / f"{company}.jsonl" for company in groups]
    overlay_file = path / "indirect_identifiers.jsonl"
    overlay = defaultdict(list)
    for span in map(json.loads, overlay_file.open(encoding="utf-8")):
        overlay[(span["file"].rsplit("/", 1)[-1], span["line"])].append(span)
    result, report = [], Counter()
    for company, file in zip(groups, dataset_files, strict=True):
        items = []
        for line, row in enumerate(map(json.loads, file.open(encoding="utf-8")), 1):
            text = row["text"]
            if not 0 < len(text) <= (4500 if documents else 6500):
                continue
            gold = set()
            valid = True
            for entity in row["ground_truth_spans"]:
                a, b = entity["start"], entity["end"]
                label = entity["label"]
                if label not in SUPPORTED or not 0 <= a < b <= len(text) or text[a:b] != entity["text"]:
                    valid = False
                    break
                mapped = SUPPORTED[label]
                gold.add((a, b, mapped, "QUASI" if mapped in {"ORGANIZATION", "ADDRESS"} else "DIRECT"))
            if not valid:
                report["unaligned_or_unsupported_rows"] += 1
                continue
            held = [s for s in overlay[(file.name, line)] if 0 <= s["start"] < s["end"] <= len(text)
                    and text[s["start"]:s["end"]] == s["text"]]
            if documents and not held:
                continue
            order = sha256(f"veil-73-privacybench-plus|{company}|{row['meta']['row_id']}".encode()).digest()
            items.append((order, {"text": text, "gold": gold, "language": "en", "company": company,
                                  "overlay": {(s["start"], s["end"]) for s in held},
                                  "family": row["meta"].get("filename", row["meta"]["row_id"])}))
        items.sort(key=lambda item: item[0])
        distinct = {}
        for _, row in items:
            distinct.setdefault(row["family"], row)
        result.extend(list(distinct.values())[:count])
    return result, {p.name: digest(p) for p in (*dataset_files, overlay_file)}, report


def run(args):
    offline()
    frozen = json.loads((ROOT / "results/detection-study.json").read_text())
    points = frozen["frozen_operating_points"]
    # Preserve the comparative hypotheses selected on TAB and SPIA development.
    with np.load(args.artifacts / "bioes-context.npz", allow_pickle=False) as data:
        head = {key: data[key] for key in data.files}
    if digest(args.artifacts / "bioes-context.npz") != frozen["training"]["bioes-context"]["artifact_sha256"]:
        raise ValueError("Model differs from the frozen study")
    rows, checksums, source_report = sample(args.assets, args.per_company, args.documents_overlay)
    names = ("v1", "bioes-context", "v1+bioes-context", "opf", "v1+union-opf")
    metrics = {key: [] for key in names}
    company_counts = Counter()
    encoder = Encoder(args.assets, "minilm", args.threads)
    opf = Encoder(args.assets, "opf", args.threads)
    registry = algorithms()
    started = perf_counter()
    output = {"status": "executing", "dataset_revision": REVISION, "source_sha256": checksums,
              "source_checks": source_report, "policy": ("Human labels on complete pages up to 4500 characters, one overlay-positive page per source file"
                         if args.documents_overlay else "Human labels on complete messages, five populated labels"),
              "scope": "Unseen cohort for the local experiments. Publisher model training exposure is unknown.",
              "intent": "Compare two finalists selected on development against unchanged v1 on an unseen authoring source",
              "cold_ms": {"minilm": encoder.cold_ms, "opf": opf.cold_ms}, "threads": args.threads,
              "seed": frozen["seed"]}
    def persist():
        aggregate = {key: summarize(result) for key, result in metrics.items() if result}
        for run in aggregate.values():
            if overlay := run.pop("overlay_coverage_diagnostic", None):
                run["overlay_coverage_diagnostic"] = {"covered": overlay["tp"], "missed": overlay["fn"],
                                                      "recall": overlay["recall"]}
        output.update(documents=sum(company_counts.values()), documents_by_company=company_counts,
                      runs=aggregate, elapsed_seconds=perf_counter() - started)
        write_report(args.output, output)
    with ExitStack() as scope:
        store = scope.enter_context(Store(args.assets / "v1-catalog"))
        sessions = scope.enter_context(ModelSessions())
        profiles, _ = setup_profiles(store, registry)
        for row in rows:
            text = row["text"]
            hits, _, baseline_ms, _, error = run_one(row, profiles["v1"], store, sessions, registry)
            base = [Candidate(h["start"], h["end"], h["entity_type"], h["confidence"],
                              "v1", h.get("requires_review", False)) for h in hits]
            started_head = perf_counter()
            offsets, vector = encode(encoder, text)
            selected = structured(text, offsets, scores(head, token_features(vector, True)), points["bioes-context"])
            selected = [replace(c, category=c.category if c.category in SUPPORTED.values() else None) for c in selected]
            head_ms = (perf_counter() - started_head) * 1000
            started_opf = perf_counter()
            opf_candidates = [Candidate(a, b, label, .5, "opf") for a, b, label in privacy_filter(opf, text)]
            opf_ms = (perf_counter() - started_opf) * 1000
            options = ([base, selected, select(selected, base), opf_candidates, merge_candidates(base, opf_candidates)])
            elapsed = [baseline_ms, head_ms, baseline_ms + head_ms, opf_ms, baseline_ms + opf_ms]
            for name, spans, ms in zip(names, options, elapsed, strict=True):
                predicted = {(c.start, c.end, c.category or "UNKNOWN") for c in spans}
                quick = {(c.start, c.end, c.category or "UNKNOWN") for c in spans if not c.review}
                result = measure(row, predicted, quick, "challenge")
                # The separately released overlay has sparse coverage and no negative examples.
                if row["overlay"]:
                    hits = char_counts(union(row["overlay"]), union(predicted))
                    result["metrics"]["overlay_coverage_diagnostic"] = [hits[0], 0, hits[2]]
                result.update(ms=ms, cpu=0., error=error if name.startswith("v1") else None, memory=memory_bytes())
                metrics[name].append(result)
            company_counts[row["company"]] += 1
            if sum(company_counts.values()) % 12 == 0:
                persist()
    output["status"] = "evaluated"
    persist()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=type(ROOT), default=ROOT / "assets")
    parser.add_argument("--artifacts", type=type(ROOT), default=ROOT / "artifacts")
    parser.add_argument("--per-company", type=int, default=24)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--documents-overlay", action="store_true")
    parser.add_argument("--output", type=type(ROOT), default=ROOT / "results/privacybench-plus.json")
    run(parser.parse_args())
