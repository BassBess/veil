import unittest

import numpy as np

from evaluation.phase7_candidates import alternatives, column_ids, memory, minimal_review
from veil_engine.affiliated_roles import AffiliatedRoles
from veil_engine.components import Capability, Request, algorithms
from veil_engine.contextual import ContextualLinear
from veil_engine.default_recipe import profile_template
from veil_engine.learned_fusion import LearnedFusion
from veil_engine.pipeline import run_detection
from veil_engine.profiles import DEFAULT_STEPS
from veil_engine.token_decoding import NativeSequence, TokenDecoding


class Phase7Tests(unittest.TestCase):
    def test_hash_pinned_parameters_load_from_checkout(self):
        self.assertIsNotNone(ContextualLinear().ensure_available())
        self.assertIsNotNone(LearnedFusion().ensure_available())

    def test_affiliated_roles_preserve_unicode_boundaries_and_require_review(self):
        examples = {
            "en": "the sole archivist at her institute specializing in acoustic cylinders",
            "fr": "la seule chercheuse de son institut spécialisée en mycologie",
            "es": "la única técnica de su centro especializada en instrumentos",
            "ar": "الباحثة الوحيدة في مركزها المتخصصة في الفخار",
        }
        for language, role in examples.items():
            with self.subTest(language=language):
                request = Request("😀 " + role + "، rest", language, frozenset({"INDIRECT_IDENTIFIER"}),
                                  [], lambda: None, None)
                found = AffiliatedRoles().detect(request)
                self.assertEqual([(item["start"], item["end"], item["text"]) for item in found],
                                 [(2, 2 + len(role), role)])
                self.assertTrue(found[0]["requires_review"])
                self.assertEqual(AffiliatedRoles().detect(Request(
                    request.text, language, frozenset({"PERSON"}), [], lambda: None, None)), [])

    def test_role_rejects_instructions_and_unscoped_roles(self):
        for text in ("The only instruction in her department mentions an archivist.",
                     "The only archivist at the fair watched the clock."):
            request = Request(text, "en", frozenset({"INDIRECT_IDENTIFIER"}), [], lambda: None, None)
            self.assertEqual(AffiliatedRoles().detect(request), [])

    def test_role_checkpoint_propagates_cancellation(self):
        def cancelled():
            raise RuntimeError("cancelled")

        request = Request("The only teacher in her department specializing in glass.", "en",
                          frozenset({"INDIRECT_IDENTIFIER"}), [], cancelled, None)
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            AffiliatedRoles().detect(request)

    def test_review_only_roles_cannot_influence_other_pipeline_candidates(self):
        first = "The sole archivist at her institute specializing in acoustic cylinders"
        second = "the only teacher in her department specializing in glass"
        text = f"{first}. Meanwhile, {second}."

        class Core:
            def detect(self, request):
                start = request.text.index("acoustic cylinders")
                return [{"entity_type": "PERSON", "start": start, "end": start + 18,
                         "text": "acoustic cylinders", "confidence": .9}]

        class Generator:
            def generate(self, request):
                if request.observations:
                    raise AssertionError("Review-only role reached contextual generation")
                return []

        registry = algorithms()
        registry.register("test-context", "Test contextual validator", Generator(), Capability.GENERATE)
        profile = profile_template(DEFAULT_STEPS)
        profile["steps"][:0] = [{"component": "affiliated-roles-v1", "capability": "span_detection"},
                                {"component": "test-context", "capability": "candidate_generation"}]
        categories = ["PERSON", "INDIRECT_IDENTIFIER"]
        result = run_detection(text, categories, "en", profile=profile, registry=registry, core=Core())
        self.assertEqual([item["text"] for item in result["detections"]], ["acoustic cylinders", second])
        self.assertFalse(result["detections"][0].get("requires_review", False))
        self.assertTrue(result["detections"][1]["requires_review"])

    def test_column_uses_provenance_and_leaves_identical_stock_code_alone(self):
        text = "Employee ID | Stock code\nAB-12345 | AB-12345\n\nCD-22222 | EF-12345"
        self.assertEqual(list(column_ids(text, "en", imported=False)), [])
        found = list(column_ids(text, "en", imported=True))
        self.assertEqual([(item["start"], item["text"]) for item in found], [(25, "AB-12345")])
        self.assertTrue(found[0]["requires_review"])

    def test_surname_requires_unique_seed_and_never_uses_first_name_as_alias(self):
        def seed(text, value, start=0):
            left = text.index(value, start)
            return {"entity_type": "PERSON", "start": left, "end": left + len(value)}

        text = "Jordan Bell returned from Jordan. Bell wrote to Jordan. Nora Bell was elsewhere."
        one = [seed(text, "Jordan Bell")]
        self.assertEqual([hit["text"] for hit in memory(text, "en", one, surnames=True)], ["Jordan Bell", "Bell"])
        two = [*one, seed(text, "Nora Bell")]
        self.assertEqual([hit["text"] for hit in memory(text, "en", two, surnames=True)], ["Jordan Bell", "Nora Bell"])

    def test_joint_alternatives_align_different_token_boundaries_and_categories(self):
        def token(model, start, end, category, score=.31):
            return ("model:" + model, "token", start, end, None, 0, .56, "native_O",
                    1, 0, 0, 1, score, category, None)

        text = "😀 Léa"
        events = [token("a", 2, 5, "PERSON"), token("b", 2, 3, "PERSON"), token("b", 3, 5, "PERSON"),
                  token("a", 2, 5, "ORGANIZATION"), token("b", 2, 5, "ORGANIZATION", .10)]
        hits = list(alternatives(text, events, minimum=.25, margin=.30, joint=True))
        self.assertEqual([(hit["text"], hit["entity_type"], hit["start"]) for hit in hits],
                         [("Léa", "PERSON", 2)])

    def test_constrained_decoder_uses_legal_weak_start_without_rewriting_scores(self):
        options = TokenDecoding(mode="constrained", min_confidence=.3, outside_bias=-.45)
        probabilities = np.array([[.48, .37, .15], [.20, .08, .72]])
        sequence = NativeSequence(np, ["O", "B-PERSON", "I-PERSON"])
        self.assertEqual(sequence.select(probabilities, options), [1, 2])
        self.assertEqual(probabilities[0, 1], .37)

    def test_bounded_review_optimizer_keeps_high_utility_place(self):
        groups = [{"job", "place"}, {"place", "event"}]
        self.assertEqual(minimal_review(groups, {"job": 1, "place": 1, "event": 1}), ("place",))
        self.assertEqual(minimal_review(groups, {"job": 1, "place": 3, "event": 1}), ("event", "job"))
