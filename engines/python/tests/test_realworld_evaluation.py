import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evaluation import realworld_metrics as metrics

# The CLI also runs from its directory as a standalone script with stdlib only.
import sys
with patch.object(sys, "path", [str(Path(metrics.__file__).parent), *sys.path]):
    from realworld import bind_checkpoint, checkpoint_rows, summarize
    from realworld_live import trace_metrics


class MetricTests(unittest.TestCase):
    def test_interval_union_and_undefined_precision(self):
        union = metrics.union([(0, 6), (2, 4), (6, 7), (10, 12)])
        self.assertEqual(union, [(0, 7), (10, 12)])
        self.assertEqual(metrics.char_counts(union, [(1, 3), (8, 11)]), [3, 2, 6])
        self.assertIsNone(metrics.prf([0, 0, 4])["precision"])
        self.assertEqual(metrics.prf([1, 2, 3])["f2"], 5 / 19)

    def test_benchmark_maps_do_not_use_production_parent_semantics(self):
        from veil_engine.catalog import SUPPORTED_ENTITIES
        all_predictions = [{"entity_type": c, "start": i, "end": i + 1}
                           for i, c in enumerate(sorted(SUPPORTED_ENTITIES))]
        gold = {"text": "x" * len(all_predictions), "suite": "mapa-spaced", "gold": []}
        scores = metrics.score(gold, all_predictions)
        self.assertEqual(sum(scores["labels"]["predicted"].values()), len(SUPPORTED_ENTITIES))
        mapped = scores["categories"]
        for category in ("AGE", "GENDER", "ID_NUMBER"):
            self.assertIn("unmapped:" + category, mapped)
        self.assertEqual(mapped["PERSON"]["exact"][1], 3)
        self.assertEqual(metrics.PREDICTION_MAPS["tab"]["ACCOUNT_ID"], "CODE")
        self.assertEqual(metrics.PREDICTION_MAPS["tab"]["GOVERNMENT_ID"], "CODE")
        self.assertEqual(metrics.PREDICTION_MAPS["tab"]["FAX_NUMBER"], "CODE")
        self.assertEqual(metrics.PREDICTION_MAPS["tab"]["COORDINATE"], "LOCATION")

    def test_native_and_nested_scores_are_separate(self):
        gold = {"text": "Acd ef", "suite": "arabic-ner", "gold": [
            {"type": "PER", "start": 0, "end": 3}, {"type": "ORG", "start": 0, "end": 6},
        ], "other_gold": [{"type": "ANG"}]}
        pred = [{"entity_type": "ORGANIZATION", "start": 0, "end": 6}]
        got = metrics.score(gold, pred)
        self.assertEqual(got["scores"]["character"], [6, 0, 0])
        self.assertEqual(got["scores"]["literal_exact"], [0, 1, 2])
        self.assertEqual(got["scores"]["corrected_exact"], [1, 0, 1])
        self.assertEqual(got["scores"]["outermost_projected_exact"], [1, 0, 0])
        self.assertEqual(got["labels"]["ignored_native_gold"], {"ANG": 1})

    def test_direct_code_digits_vs_separators_fragmentation_and_exact_type(self):
        code = {"type": "CODE", "start": 0, "end": 8, "identifier": "DIRECT", "votes": 1}
        row = {"text": "١٢٣٤٥/٠٨", "suite": "tab", "gold": [code], "annotators": 2,
               "entity_groups": [[code]], "no_mask": []}
        pred = [{"start": 0, "end": 5, "entity_type": "GOVERNMENT_ID"},
                {"start": 6, "end": 8, "entity_type": "DATE_TIME"}]
        scored = metrics.score(row, pred)
        counts = scored["mentions"]["DIRECT_CODE"]
        self.assertEqual(tuple(counts[k] for k in ("full", "all_digits", "fragmented", "nonalnum_only_gap")),
                         (0, 1, 1, 1))
        self.assertEqual(scored["scores"]["alnum"], [7, 0, 0])
        self.assertEqual(scored["scores"]["majority_ranges"], [0, 7, 0])
        pred = [{"start": 0, "end": 8, "entity_type": "ID_NUMBER"}]
        self.assertEqual(metrics.score(row, pred)["mentions"]["DIRECT_CODE"]["exact_type"], 1)

    def test_original_unicode_boundaries_and_validation(self):
        source = "🧪é١\u200f"
        self.assertEqual(metrics.offset_boundaries(source, "utf-8"), [0, 4, 6, 8, 11])
        self.assertEqual(metrics.offset_boundaries(source, "utf-16-le"), [0, 2, 3, 4, 5])
        with self.assertRaisesRegex(ValueError, "Invalid"):
            metrics.key_spans([{"type": "PERSON", "start": True, "end": 3}], 4, "type")

    def test_annotator_votes_cover_overlapping_ranges_once(self):
        masks = [[(0, 4)], [(1, 5)], [(3, 7)]]
        self.assertEqual(metrics.voted_ranges(masks, 2), [(1, 5)])
        self.assertEqual(metrics.voted_ranges(masks, 3), [(3, 4)])

    def test_stage_coverage_deduplicates_overflow_window_offsets(self):
        from veil_engine.research_trace import capture, component

        with capture() as trace, component("fixture"):
            for window in range(2):
                trace.add("token", 0, 2, category="LOCATION", reason="accepted", window=window)
                trace.add("adapter_retained", 0, 2, category="LOCATION", window=window)
        row = {"suite": "arabic-ner", "text": "سد", "gold": [{"type": "LOC", "start": 0, "end": 2}]}
        result = trace_metrics(trace, row, [])
        stage = result["stages"]["fixture"]["adapter_retained"]
        self.assertEqual((stage["unique_ranges"], stage["covered_gold_chars"], stage["exact_typed_mentions"]),
                         (1, 2, 1))
        self.assertEqual(result["diagnostic"]["fixture"]["LOC"]["first_substantive_gap"], {"downstream": 1})

    def test_end_to_end_counts_missing_while_completed_only_excludes_it(self):
        row = {"id": "a", "suite": "arabic-ner", "lang": "ar", "cluster": "g",
               "text": "س", "gold": [{"type": "PER", "start": 0, "end": 1}]}
        failed = {**row, "metrics": metrics.score(row, []), "error": "missing"}
        complete = {**row, "metrics": metrics.score(row, [
            {"entity_type": "PERSON", "start": 0, "end": 1}]), "error": None}
        result = summarize([complete, failed])
        self.assertEqual(result["arabic-ner/*/end_to_end"]["scores"]["character"]["recall"], .5)
        self.assertEqual(result["arabic-ner/*/completed"]["scores"]["character"]["recall"], 1)


class CheckpointTests(unittest.TestCase):
    def test_torn_tail_and_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            checkpoint = Path(temp) / "checkpoint.jsonl"
            checkpoint.write_text('{"id":"complete"}\n{"id":"torn')
            self.assertEqual(list(checkpoint_rows(checkpoint)), [{"id": "complete"}])
            self.assertEqual(checkpoint.read_text(), '{"id":"complete"}\n')
            checkpoint.write_text('{"id":"repeat"}\n{"id":"repeat"}\n')
            with self.assertRaisesRegex(ValueError, "duplicate"):
                list(checkpoint_rows(checkpoint))
            manifest = Path(temp) / "manifest.json"
            bind_checkpoint(manifest, {"source": "original"})
            bind_checkpoint(manifest, {"source": "original"})
            with self.assertRaisesRegex(ValueError, "identity"):
                bind_checkpoint(manifest, {"source": "changed"})
            self.assertEqual(json.loads(manifest.read_text()), {"source": "original"})
    def test_corrected_mentions_map_both_sides_and_keep_literal_counts(self):
        source = "🧪 Suárez in 68001"
        row = {"text": source, "suite": "multinerd-ner",
               "gold": [{"start": 2, "end": 8, "type": "PER"}]}
        result = metrics.score(row, [{"start": 2, "end": 8, "entity_type": "UNMAPPED:SURNAME"},
                                     {"start": 12, "end": 17, "entity_type": "CANDIDATE_UNKNOWN"}])
        self.assertEqual(result["mentions"]["all"]["exact_type"], 1)
        self.assertEqual(result["mentions"]["literal"]["exact_type"], 0)
        self.assertEqual(result["scores"]["corrected_exact"], [1, 1, 0])
        self.assertEqual(result["labels"]["unmapped_prediction"], {"CANDIDATE_UNKNOWN": 1})
