"""Source-coordinate metrics, failure accounting and paired family intervals."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout, redirect_stderr
from importlib.util import find_spec, module_from_spec, spec_from_file_location
from io import StringIO
import re
from statistics import median
from math import ceil

import numpy as np

from c3_reference import mask
from evaluation.realworld_metrics import union
from inputs import ASSET_ROOT, digest
from study import category_projection
from tab_gate import compare

SCORER = ASSET_ROOT / "tab-pinned/evaluation.py"
SCORER_HASH = "4a58863d647cfc3845056b3d63db9348a6adc1384de6ed28e7fd9df224f533ca"
ALL_LABELS = ("DIRECT", "QUASI", "INDIRECT")


def ratio(a, b):
    return a / b if b else 0.


def render_ranges(text, spans):
    """Build the source edit map while checking the exact replacement geometry."""
    edits = []
    position = 0
    pieces = []
    for item in sorted(spans, key=lambda value: value["start"]):
        if item.get("requires_review"):
            continue
        a, b = item["start"], item["end"]
        if not position <= a < b <= len(text) or text[a:b] != item["text"]:
            raise ValueError("Final engine offsets cannot be rendered")
        pieces.extend((text[position:a], "█" * (b - a)))
        edits.append((a, b, item["entity_type"]))
        position = b
    pieces.append(text[position:])
    if sum(map(len, pieces)) != len(text):
        raise ValueError("Source-coordinate mask changed the text length")
    return edits


def project_ranges(spans, cohort):
    return {(int(a), int(b), category_projection(kind, cohort, False) or "UNKNOWN") for a, b, kind in spans}


def direct_annotations(row):
    return {v for layer in row.get("annotators", [row["gold"]]) for v in layer if v[3] == "DIRECT"}


def document_counts(row, hits, baseline, review=(), offsets=None, detailed=False):
    text = row["text"]
    n = len(text)
    gold = row["gold"]
    g = mask(n, gold)
    p = mask(n, hits)
    b = mask(n, baseline)
    review = mask(n, review)
    typed = {(a, b, code) for a, b, code, _ in gold}
    truth_bounds = {(a, b) for a, b, _ in typed}
    p_bounds = {(a, b) for a, b, _ in hits}
    result = Counter(documents=1, source_chars=n, tp=int((p & g).sum()), fp=int((p & ~g).sum()),
                     fn=int((g & ~p).sum()), typed_tp=len(typed & hits), typed_gold=len(typed),
                     typed_pred=len(hits), untargeted_exact_matches=len(truth_bounds & p_bounds),
                     fp_added=int((p & ~b & ~g).sum()), fp_removed=int((b & ~p & ~g).sum()),
                     reviewed_characters=int(review.sum()))
    for policy in ALL_LABELS:
        truth = (direct_annotations(row) if policy == "DIRECT"
                 else {v for v in gold if v[3] == policy})
        coverage = mask(n, truth)
        result.update({f"{policy}_chars": int(coverage.sum()),
                       f"{policy}_masked": int((coverage & p).sum()),
                       f"{policy}_lost": int((coverage & b & ~p).sum()),
                       f"{policy}_gained": int((coverage & p & ~b).sum()),
                       f"{policy}_mentions": len(truth),
                       f"{policy}_full": sum(p[a:z].all() for a, z, *_ in truth),
                       f"{policy}_reviewed": int((coverage & review).sum()),
                       f"{policy}_complete_lost": sum(b[a:z].all() and not p[a:z].all() for a, z, *_ in truth),
                       f"{policy}_complete_gained": sum(p[a:z].all() and not b[a:z].all() for a, z, *_ in truth)})
    if detailed:
        result.update(fn_detail(row, hits, p, p_bounds, offsets))
        note = mask(n, row.get("no_mask", ()))
        all_votes = mask(n, {span for layer in row.get("annotators", [gold]) for span in layer})
        result.update(fp_characters_marked_no_mask=int((p & ~g & note).sum()),
                      fp_characters_positive_in_any_layer=int((p & ~g & all_votes).sum()))
        for a, z, kind in hits:
            result[f"fp_spans/{kind}"] += int(not g[a:z].any())
            result[f"fp_whitespace_or_punct/{kind}"] += sum(
                not g[i] and not text[i].isalnum() for i in range(a, z))
    return result


def fn_detail(row, hits, prediction, bounds, offsets):
    result = Counter()
    text = row["text"]
    hit_types = defaultdict(set)
    for a, b, category in hits:
        hit_types[a, b].add(category)
    starts, ends = (offsets.T if offsets is not None and len(offsets) else ((), ()))
    by_value = defaultdict(list)
    for a, b, category, policy in row["gold"]:
        by_value[text[a:b].casefold(), category].append((a, b))
        result[f"gold/{policy}/{category}"] += 1
        if (a, b) in bounds and category not in hit_types[a, b]:
            result[f"type_confusion/{category}/" + ",".join(sorted(hit_types[a, b]))] += 1
        if not prediction[a:b].all():
            result[f"miss/{policy}/{category}"] += 1
            result["miss_partial_boundary" if prediction[a:b].any() else "miss_no_overlap"] += 1
            if len(starts):
                result["miss_exact_token_boundary_unavailable"] += int(
                    not (a in starts and b in ends))
    for occurrences in by_value.values():
        if len(occurrences) < 2 or not len(starts):
            continue
        covered = [a for a, b in occurrences if prediction[a:b].all()]
        if covered:
            for a, b in occurrences:
                if not prediction[a:b].all():
                    distance = min(abs(int(np.searchsorted(starts, a)) - int(np.searchsorted(starts, c)))
                                   for c in covered)
                    result["missed_repeated_literal_beyond_160_tokens" if distance > 160
                           else "missed_repeated_literal_within_160_tokens"] += 1
    return result


def summary(records):
    c = Counter()
    for record in records:
        c.update(record)
    return {"counts": {k: int(v) for k, v in c.items()}, "character_precision": ratio(c["tp"], c["tp"] + c["fp"]),
            "character_recall": ratio(c["tp"], c["tp"] + c["fn"]),
            "character_f1": ratio(2*c["tp"], 2*c["tp"] + c["fp"] + c["fn"]),
            "typed_exact_span_f1": ratio(2*c["typed_tp"], c["typed_gold"] + c["typed_pred"]),
            "boundary_only_exact_span_f1": ratio(2*c["untargeted_exact_matches"], c["typed_gold"] + c["typed_pred"]),
            "false_positive_characters_per_1000": ratio(1000*c["fp"], c["source_chars"]),
            "direct_character_recall_any_layer": ratio(c["DIRECT_masked"], c["DIRECT_chars"]),
            "quasi_character_recall_projected": ratio(c["QUASI_masked"], c["QUASI_chars"])}


def paired(records_a, records_b, group_ids):
    grouped = defaultdict(lambda: np.zeros((2, 3), dtype=np.int64))
    for a, b, family in zip(records_a, records_b, group_ids, strict=True):
        grouped[family] += [[a[k] for k in ("tp", "fp", "fn")], [b[k] for k in ("tp", "fp", "fn")]]
    m = np.asarray(list(grouped.values()))
    if len(m) < 2:
        return {"families": len(m), "status": "insufficient_independent_families"}
    rng = np.random.default_rng(7302026)
    samples = m[rng.integers(len(m), size=(2000, len(m)))].sum(axis=1)
    f1 = 2 * samples[:, :, 0] / np.maximum(1, samples.sum(axis=2) + samples[:, :, 0])
    return {"families": len(m), "draws": len(samples), "difference_f1_percentage_points_95_percentile":
            [float(x) for x in np.percentile(100 * (f1[:, 1] - f1[:, 0]), [2.5, 97.5])]}


def duration(values):
    if not values:
        return None
    values = sorted(values)
    return {"p50_ms": median(values), "p95_ms": values[ceil(.95 * len(values)) - 1], "requests": len(values)}


class TabProtocol:
    def __init__(self, split, expected):
        self.split = split
        if digest(SCORER) != SCORER_HASH:
            raise ValueError("Publisher scorer hash changed")
        self.source = SCORER.with_name(f"echr_{split}.json")
        self.nlp = "en_core_web_md" if find_spec("en_core_web_md") else "en_core_web_sm"
        self.missing = [name for name in ("en_core_web_md", "transformers") if not find_spec(name)]
        self.weighting = None
        self.weighting_error = None
        spec = spec_from_file_location("phase75_tab_evaluation", SCORER)
        self.publisher = module_from_spec(spec)
        spec.loader.exec_module(self.publisher)
        with redirect_stdout(StringIO()):
            self.gold = self.publisher.GoldCorpus(str(self.source), spacy_model=self.nlp)
        self.expected_ids = set(expected)
        self.exact_split = (len(expected) == len(self.expected_ids) and
                            self.expected_ids == self.gold.documents.keys() and
                            self.expected_ids == set(self.gold.splits.get(split, [])))

    def load_weighting(self):
        if self.nlp == "en_core_web_md" and "transformers" not in self.missing:
            try:
                self.weighting = self.publisher.BertTokenWeighting()
            except (OSError, RuntimeError, ImportError) as exc:
                self.weighting_error = type(exc).__name__

    def doc(self, identity, hits):
        return self.publisher.MaskedDocument(identity, union(hits))

    def entity_counts(self, identity, hits, direct):
        doc = self.doc(identity, hits)
        gold = self.gold.documents[identity]
        selected = gold.get_entities_to_mask(direct, not direct)
        return sum(gold.is_masked(doc, entity) for entity in selected), len(selected)

    def metrics(self, rows, predictions):
        used = [r["official_id"] for r in rows]
        if len(used) != len(set(used)) or not set(used) <= self.expected_ids:
            raise ValueError("TAB scorer received repeated or unexpected IDs")
        docs = [self.doc(k, p) for k, p in zip(used, predictions, strict=True)]
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            gold, publisher = self.gold, self.publisher
            metrics = {
                "token_recall": gold.get_recall(docs),
                "direct_entity_recall": gold.get_entity_recall(docs, True, False),
                "quasi_entity_recall": gold.get_entity_recall(docs, False, True),
                "token_precision": gold.get_precision(docs, publisher.UniformTokenWeighting()),
            }
            if self.weighting is not None:
                metrics["weighted_token_precision"] = gold.get_precision(docs, self.weighting)
        return metrics

    def verdict(self, rows, predictions, metrics, failures, manifest, path, all_layers):
        scored = [r["official_id"] for r in rows]
        source_hash = digest(self.source)
        return compare({"dataset": "TAB", "split": self.split, "expected_documents": len(self.expected_ids),
                        "scored_documents": sum(f is None for f in failures), "failed_documents": sum(
                            f is not None for f in failures),
                        "unique_documents": len(set(scored)), "all_annotators": all_layers,
                        "official_protocol_verified": self.nlp == "en_core_web_md" and self.weighting is not None,
                        "exact_split_verified": self.exact_split and set(scored) == self.expected_ids,
                        "frozen_before_scoring": digest(path) == manifest and len(rows) == len(predictions),
                        "unrounded_metrics": True, "single_configuration": True,
                        "config_sha256": manifest, "split_sha256": source_hash,
                        "scorer_sha256": digest(SCORER), "metrics": metrics})


def raw_direct_entity_counts(source, coverage):
    """Strict direct grouping gate on original annotation layers, including empty ones."""
    entities = defaultdict(list)
    for name, layer in source["annotations"].items():
        for m in layer["entity_mentions"]:
            if m["identifier_type"] == "DIRECT":
                entities[name, m["entity_id"]].append((m["start_offset"], m["end_offset"]))
    return sum(all(coverage[a:b].all() for a, b in group) for group in entities.values()), len(entities)
