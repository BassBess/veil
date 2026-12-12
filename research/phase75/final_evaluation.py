"""Evaluate one frozen append-only profile on source-coordinate, verified masks."""
from collections import Counter
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from baseline import STATE, recovery_folder, source_key, tab_inputs
from development import add_diagnostic, cached_spans
from evaluation.phase7 import run_one
from evaluation.semantic_cohorts import load
from fits import save_json
from inputs import ASSET_ROOT, cache, digest, split_hash
from measurements import (TabProtocol, document_counts, duration, paired, project_ranges,
                          render_ranges, summary)
from phase75_profile import Masker, full_encoding
from prepare import feature_path, path_for
from veil_engine.affiliated_roles import AffiliatedRoles
from veil_engine.catalog import SUPPORTED_ENTITIES
from veil_engine.components import EngineError, Request
from veil_engine.pipeline import SharedCore
from veil_engine.reconciliation import respect_anchors

EXTERNAL = {"meddocan": 24, "sitr": 48, "redactionbench": 32, "challenge": 16}


def new_request(text, language, baseline=()):
    return Request(text, language, frozenset(SUPPORTED_ENTITIES), [], lambda: None, None,
                   observations=tuple(baseline))


def checked_offsets(doc, output):
    # The source engine verifier checks text equality, code point bounds, and
    # presence in the enabled taxonomy for both automatic and review output.
    text = doc["text"]
    return sorted(render_ranges(text, output)), sorted(
        (s["start"], s["end"], s["entity_type"]) for s in output if s.get("requires_review"))


class EncodingCache:
    def __init__(self, allow_new=True):
        self.live = None
        self.allow_new = allow_new
        self.last = None
        self.offsets = None

    def __call__(self, text, checkpoint):
        path = feature_path(cache, text)
        if path.is_file():
            with np.load(path, allow_pickle=False) as data:
                offsets, values = data["offsets"], data["features"]
            self.last = "reused"
        elif self.allow_new:
            if self.live is None:
                from evaluation.semantic_models import Encoder
                self.live = Encoder(ASSET_ROOT, "minilm", 2)
            offsets, values = full_encoding(self.live, text, checkpoint)
            self.last = "live"
        else:
            raise EngineError("No verified research features for this document.", "missing_cached_input")
        if (values.dtype != np.float16 or offsets.dtype != np.int32 or
                values.shape != (len(offsets), 384) or not np.isfinite(values).all()):
            raise ValueError("Invalid saved encoding")
        self.offsets = offsets
        return offsets, values


def load_baseline(row, store, sessions, v1, registry, recovery):
    evidence = cached_spans(row)
    if evidence[-1]:
        return (*evidence[:3], None, "historical_cache")
    path = path_for(recovery, "v1", source_key(row))
    if path.exists():
        with np.load(path, allow_pickle=False) as data:
            error = str(data["error"].item()) or None
        spans, ms, memory, _ = cached_spans(row, "v1", recovery)
        return spans, ms, memory, error, "blind_v1_cache"
    spans, _, ms, memory, error = run_one(row, v1, store, sessions, registry)
    return spans, ms, memory, error, "live"


def append_on_input(row, existing, masker, shared):
    request = new_request(row["text"], row["language"], existing)
    shared.detect(request)
    found = masker.detect(request)
    found = respect_anchors(found, *shared.guard)
    return add_diagnostic(row, existing, found)


def evaluate_cohort(cohort, rows, source, folder, store, sessions, registry, v1, masker, encoding, group,
                    exposure=None, incident=None):
    counts_a, counts_b, masks_a, masks_b, failures, fail_a, groups = [], [], [], [], [], [], []
    variants = Counter()
    timing = []
    shared = SharedCore(v1["legacy_nlp"])
    recovery = recovery_folder(store, tab_inputs(), v1)
    roles = AffiliatedRoles()
    for index, row in enumerate(rows):
        text = row["text"]
        location = path_for(folder, cohort, source_key(row)).with_suffix(".json")
        if location.exists():
            item = json.loads(location.read_bytes())
        else:
            original, ms, memory, base_error, provenance = load_baseline(row, store, sessions, v1, registry, recovery)
            base, _ = checked_offsets(row, original)
            error = base_error
            selected, review, typed_diagnostics = [], [], []
            started = perf_counter()
            encoded = "skipped_language"
            try:
                if error is None:
                    if row["language"] == "en":
                        updated = append_on_input(row, original, masker, shared)
                        encoded = encoding.last
                    else:
                        updated = original
                    selected, review = checked_offsets(row, updated)
                    if cohort == "challenge":
                        suggestions = roles.detect(new_request(text, row["language"]))
                        typed_diagnostics = [(s["start"], s["end"], s["entity_type"]) for s in suggestions]
            except (EngineError, ValueError, OSError, RuntimeError) as exc:
                error = exc.code if isinstance(exc, EngineError) else type(exc).__name__
                selected, review = [], []
            missing_boundaries = []
            if row["language"] == "en" and not error and encoding.offsets is not None:
                # Retain only offsets in ignored caches for boundary-error analysis.
                missing_boundaries = encoding.offsets.tolist()
            item = {"base": base, "candidate": selected, "review": review, "role_suggestions": typed_diagnostics,
                    "offsets": missing_boundaries, "error": error, "base_error": base_error,
                    "v1_provenance": provenance, "encoding": encoded, "v1_inherited_ms": ms,
                    "v1_inherited_process_bytes": memory, "append_stage_ms": (perf_counter() - started) * 1000}
            save_json(location, item)
        a, b = project_ranges(item["base"], cohort), project_ranges(item["candidate"], cohort)
        offsets = np.asarray(item["offsets"]) if item["offsets"] else None
        counts_a.append(document_counts(row, a, a, detailed=True))
        counts_b.append(document_counts(row, b, a, item["review"], offsets, detailed=True))
        if item["role_suggestions"]:
            diagnostic = document_counts(row, b, a, item["role_suggestions"])
            counts_b[-1]["INDIRECT_chars_touched_by_role_review"] = diagnostic["INDIRECT_reviewed"]
        groups.append(group.get(row.get("official_id"), index))
        failures.append(item["error"])
        fail_a.append(item["base_error"])
        masks_a.append(a)
        masks_b.append(b)
        timing.append(item["append_stage_ms"])
        variants.update({f"baseline/{item['v1_provenance']}": 1, f"encoding/{item['encoding']}": 1})
        if (index + 1) % 16 == 0 or index + 1 == len(rows):
            print("frozen", cohort, index + 1, "/", len(rows), "failures", sum(x is not None for x in failures),
                  flush=True)
    result = {"v1": summary(counts_a), "candidate": summary(counts_b),
              "v1_failures": dict(Counter(x for x in fail_a if x is not None)),
              "candidate_failures": dict(Counter(x for x in failures if x is not None)),
              "paired": paired(counts_a, counts_b, groups), "input_provenance_counts": dict(variants),
              "input_sha256": source, "ordered_ids_sha256": split_hash(rows),
              "append_replay_stage_latency": duration(timing)}
    if exposure is not None:
        slices = {"historical_scored_prefix": exposure,
                  "outside_historical_32": set(range(32, len(rows))),
                  "no_prior_scoring_or_audited_family_link": set(range(32, len(rows))) - (incident or set())}
        result["exposure_slices"] = {name: {"v1": summary([counts_a[i] for i in sorted(idx)]),
                                    "candidate": summary([counts_b[i] for i in sorted(idx)]),
                                    "paired": paired([counts_a[i] for i in sorted(idx)],
                                                     [counts_b[i] for i in sorted(idx)],
                                                     [groups[i] for i in sorted(idx)])}
                                     for name, idx in slices.items() if idx}
    return result, masks_a, masks_b, fail_a, failures


def score_tab(rows, source, manifest_path, manifest_hash, baseline, candidate, fail_a, fail_b):
    tab = TabProtocol("test", [r["official_id"] for r in rows])
    tab.load_weighting()
    # GoldCorpus retains entity IDs and drops only empty layers as specified by
    # the official precision denominator. Audit the input and the loaded entities.
    same = True
    empty = 0
    for identity, original in source.items():
        entities = {(annotator, m["entity_id"]) for annotator, layer in original["annotations"].items()
                    for m in layer["entity_mentions"]}
        loaded = {(e.annotator, e.entity_id) for e in tab.gold.documents[identity].entities.values()}
        same &= entities == loaded
        empty += sum(not layer["entity_mentions"] for layer in original["annotations"].values())
    scores = {}
    for name, predictions, failures in (("v1", baseline, fail_a), ("candidate", candidate, fail_b)):
        metrics = tab.metrics(rows, predictions)
        scores[name] = {"metrics": metrics,
                        "gate": tab.verdict(rows, predictions, metrics, failures, manifest_hash,
                                            manifest_path, same)}
        for name_slice, selected in (("historical32", slice(0, 32)), ("outside_historical32", slice(32, None))):
            scores[name][name_slice] = tab.metrics(rows[selected], predictions[selected])
    return {"engine": "pinned publisher evaluator",
            "protocol": "official" if tab.weighting else "diagnostic with incomplete protocol",
            "tokenization_model": tab.nlp, "missing_dependencies": tab.missing,
            "weighting_error": tab.weighting_error, "scorer_sha256": digest(Path(tab.source).with_name("evaluation.py")),
            "exact_ids": tab.exact_split, "all_annotator_entity_ids_loaded": same,
            "empty_annotator_layers_in_source": empty, **scores}


def run_final(stage, manifest_path, folder, store, sessions, registry, v1, report):
    _, _, source, schedule, tgroup, sgroup, provenance = stage
    manifest_hash = digest(manifest_path)
    manifest = json.loads(manifest_path.read_bytes())
    model = Path(manifest["candidate"]["artifact"])
    encoding = EncodingCache()
    masker = Masker(model, manifest["candidate"]["sha256"], ASSET_ROOT, encode=encoding)
    masker.ensure_available()
    predictions = folder / "predictions" / manifest_hash
    seen_groups = {tgroup[r["official_id"]] for r in schedule["tab-train"]}
    incident = {i for i, r in enumerate(schedule["tab-test"]) if tgroup[r["official_id"]] in seen_groups}
    for cohort in ("tab-test", "spia-test", *EXTERNAL):
        rows = schedule[cohort] if cohort in schedule else load(ASSET_ROOT, cohort, EXTERNAL[cohort])[0]
        _, data_hash = load(ASSET_ROOT, cohort, len(rows))
        if split_hash(rows) != manifest["evaluation_cohorts"][cohort]["ordered_ids_sha256"]:
            raise ValueError("Frozen evaluation split changed")
        args = (cohort, rows, data_hash, predictions, store, sessions, registry, v1, masker, encoding)
        group = tgroup if cohort == "tab-test" else sgroup if cohort == "spia-test" else {}
        result, base, candidate, fail_a, fail_b = evaluate_cohort(
            *args, group, set(range(32)) if cohort == "tab-test" else None, incident)
        report["evaluation"][cohort] = result
        if cohort == "tab-test":
            report["tab_publisher"] = score_tab(rows, source["test"], manifest_path, manifest_hash, base, candidate,
                                               fail_a, fail_b)
        save_json(folder / "final-progress.json", report)
    return report
