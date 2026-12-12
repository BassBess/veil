"""Geometry, mask/classifier separation and opt-in engine integration fixtures."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from evaluation.semantic_cohorts import digest
from learning import Candidate
from measurements import render_ranges
from phase75_profile import Masker, Proposal, additions, decode, features
from veil_engine.components import Capability, EngineError, algorithms
from veil_engine.pipeline import run_detection


def span(text, a, b, category="PERSON", **kwargs):
    return {"start": a, "end": b, "entity_type": category, "confidence": .8,
            "text": text[a:b], **kwargs}


class Phase75Geometry(unittest.TestCase):
    def test_unicode_and_internal_whitespace(self):
        text = "é𐐀  123\nAb"
        off = np.asarray([(0, 1), (1, 2), (4, 7), (8, 10)], dtype=np.int32)
        scores = np.ones(4)
        resolved = decode(text, off, scores, 0)
        self.assertEqual(resolved, [Proposal(0, 7, 0, 3), Proposal(8, 10, 3, 4)])
        self.assertEqual(decode("x", np.empty((0, 2), dtype=np.int32), np.empty(0), 0), [])

    def test_fragments_and_overlap(self):
        text = "X-A12  99"
        off = np.asarray([(0, 3), (2, 5), (7, 9)], dtype=np.int32)
        proposals = decode(text, off, np.ones(3), 0)
        self.assertEqual(proposals, [Proposal(0, 9, 0, 3)])
        base = [span(text, 2, 5, "ID_NUMBER", evidence="validated")]
        typed = [Candidate(0, 9, "CODE", .9, "fixture")]
        result = additions(text, proposals, base, typed, {"ID_NUMBER", "INDIRECT_IDENTIFIER"})
        self.assertEqual([(s["start"], s["end"]) for s in result], [(0, 2), (5, 9)])
        self.assertEqual(render_ranges(text, [*result, *base]),
                         [(0, 2, "ID_NUMBER"), (2, 5, "ID_NUMBER"), (5, 9, "ID_NUMBER")])

    def test_removed_typing_evidence(self):
        p = [Proposal(0, 9, 0, 2)]
        typed = [Candidate(0, 5, "PERSON", .9, "fixture")]
        base = [span("Alice 123", 0, 5)]
        found = additions("Alice 123", p, base, typed, {"PERSON", "INDIRECT_IDENTIFIER"}, keep=[True])
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0]["requires_review"])
        self.assertEqual(found[0]["entity_type"], "INDIRECT_IDENTIFIER")
        self.assertEqual(additions("Alice 123", p, base, typed, {"PERSON"}, keep=[True]), [])

    def test_untyped_and_retention_abstain(self):
        text = "Only Specialist"
        p = [Proposal(0, len(text), 0, 2)]
        result = additions(text, p, [], [], {"PERSON", "INDIRECT_IDENTIFIER"})
        self.assertTrue(result[0]["requires_review"])
        self.assertEqual(render_ranges(text, result), [])
        typed = [Candidate(0, len(text), "PERSON", .8, "fixture")]
        self.assertEqual(additions(text, p, [], typed, {"INDIRECT_IDENTIFIER"}), [])
        self.assertTrue(additions(text, p, [], typed, {"PERSON", "INDIRECT_IDENTIFIER"}, keep=[False])[0]
                        ["requires_review"])

    def test_repetition_requires_independent_candidate_evidence(self):
        text = "Mara Vale / Mara Vale"
        p = [Proposal(0, 9, 0, 2), Proposal(12, 21, 2, 4)]
        x = np.ones(4)
        np.testing.assert_array_equal(features(text, p, x, x)[:, -1], [1, 1])
        np.testing.assert_array_equal(features(text, p, x, x * -1)[:, -1], [0, 0])

    def test_long_sequence_keeps_last_span(self):
        text = "ab " * 1800
        off = np.asarray([(i, i + 2) for i in range(0, len(text), 3)], dtype=np.int32)
        logits = np.full(len(off), -1.)
        logits[-1] = 1.
        self.assertEqual(decode(text, off, logits, 0)[0].end, len(text) - 1)

    def test_missing_and_mismatched_model(self):
        with TemporaryDirectory() as folder:
            p = Path(folder) / "invalid.npz"
            with self.assertRaisesRegex(EngineError, "unavailable"):
                Masker(p, "0" * 64, None).ensure_available()
            np.savez(p, mask_w=np.ones(768))
            with self.assertRaisesRegex(EngineError, "unavailable"):
                Masker(p, digest(p), None).ensure_available()


class EngineComposition(unittest.TestCase):
    def test_only_opt_in_append_preserves_baseline_and_review(self):
        text = "Mara Vale  /  City"
        base = span(text, 0, 4, evidence="validated")

        class Core:
            def detect(self, request):
                return [base]

        class Extra:
            def detect(self, request):
                self.observations = request.observations
                return [span(text, 0, 9), span(text, 5, 9),
                        span(text, 14, 18, "INDIRECT_IDENTIFIER", requires_review=True)]

        registry, extra = algorithms(), Extra()
        registry.register("test-append", "test", extra, Capability.DETECT, append_only=True)
        default = run_detection(text, None, "en", registry=registry, core=Core())
        self.assertEqual(default["detections"], [base])
        profile = {"languages": ["en"], "legacy_nlp": False, "budget": {}, "steps": [
            {"component": "test-append", "capability": "span_detection"},
            {"component": "exact-span", "capability": "detection_fusion"},
            {"component": "veil-ranking", "capability": "entity_ranking"}]}
        opted_in = run_detection(text, None, "en", registry=registry, profile=profile, core=Core())
        self.assertEqual(extra.observations, (base,))
        self.assertEqual(render_ranges(text, opted_in["detections"]), [(0, 4, "PERSON"), (5, 9, "PERSON")])


if __name__ == "__main__":
    unittest.main()
