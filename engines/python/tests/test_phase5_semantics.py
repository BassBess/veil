import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_modular_engine import declaration, profile, spec, step
from veil_engine.adjudication import Action, Decision, EvidenceVerifier, apply_decisions, candidates
from veil_engine.components import Capability as Cap, EngineError, Request, algorithms
from veil_engine.model_import import install_local
from veil_engine.model_specs import package_spec
from veil_engine.model_store import Store
from veil_engine.pipeline import run_detection
from veil_engine.runtime import ModelSessions, span
from veil_engine.semantic_runtime import BoundaryAdapter, boundary_spans, windows
from veil_engine.semantic_specs import MANIFEST, SCHEMA
from veil_engine.service import Engine


def request(text, lang="en", selected=None):
    return Request(text, lang, frozenset(selected or {"PERSON", "LOCATION", "ORGANIZATION", "GIVEN_NAME"}),
                   [], lambda: None, lambda callable_, *args: callable_(*args))


def entity(text, value, label, index=0, source="example", **extra):
    start = text.index(value, index)
    return {**span(text, start, start + len(value), label, .8), "provenance": [source], **extra}


class AdjudicationTests(unittest.TestCase):
    def evaluate(self, text, spans, language="en", selected=None):
        req = request(text, language, selected)
        prepared = candidates(spans, text, language)
        decisions = EvidenceVerifier().adjudicate(req, prepared)
        return apply_decisions(req, prepared, decisions, lambda _: True)

    def test_occurrences_depend_on_context_and_disabled_category_requires_review(self):
        text = "Jordan reviewed the report. They travelled to Jordan. 768 MiB."
        original = [entity(text, "Jordan", "PERSON"), entity(text, "Jordan", "PERSON", 10),
                    entity(text, "768 MiB", "LOCATION")]
        effective, excluded, _, counts = self.evaluate(text, original)
        self.assertEqual(counts, {"abstain": 1, "reclassify": 1, "reject": 1})
        self.assertEqual([row["entity_type"] for row in effective], ["PERSON", "LOCATION"])
        self.assertTrue(effective[1]["requires_review"])
        self.assertEqual(excluded[0]["text"], "768 MiB")
        effective, _, _, counts = self.evaluate(text, original[:2], selected={"PERSON"})
        self.assertEqual(counts, {"abstain": 2})
        self.assertTrue(effective[1]["requires_review"])

    def test_validated_and_custom_anchors_cannot_be_rejected(self):
        text = "Eric"
        req = request(text)
        for choices in ({"evidence": "validated"}, {"source": "custom phrase"}):
            item = {**span(text, 0, 4, "PERSON", .91), **choices}
            prepared = candidates([item], text)
            result, excluded, _, counts = apply_decisions(req, prepared, [
                Decision(prepared[0].id, Action.REJECT, "ordinary"),
            ], lambda _: True)
            self.assertEqual([item], result)
            self.assertFalse(excluded)
            self.assertEqual(counts["abstain"], 1)

    def test_arabic_boundary_has_local_support_and_keeps_original_marks(self):
        text = "🧪 وأوضح كَرِيم الحداد أن العمل ببيروت سيبدأ."
        readings = [entity(text, "وأوضح كَرِيم الحداد", "PERSON"),
                    entity(text, "كَرِيم الحداد", "PERSON", source="model-2"),
                    entity(text, "ببيروت", "LOCATION"),
                    entity(text, "بيروت", "LOCATION", source="model-2")]
        effective, _, blocked, counts = self.evaluate(text, readings, language="ar")
        self.assertEqual(counts["repair"], 2)
        self.assertEqual(len(blocked), 2)
        self.assertEqual({row["text"] for row in effective}, {"كَرِيم الحداد", "بيروت"})
        for row in effective:
            self.assertEqual(text[row["start"]:row["end"]], row["text"])
        _, _, _, uncertain = self.evaluate(text, readings[:1], language="ar")
        self.assertEqual(uncertain, {"abstain": 1})

    def test_adjacent_given_names_need_an_independent_complete_boundary(self):
        text = "🧪 Éva-Claire D’Arcy appeared."
        first, second, full = (
            entity(text, "Éva-Claire", "GIVEN_NAME"), entity(text, "D’Arcy", "GIVEN_NAME"),
            entity(text, "Éva-Claire D’Arcy", "PERSON", source="independent"),
        )
        self.assertEqual(self.evaluate(text, [first, second, full])[3]["repair"], 1)
        self.assertNotIn("repair", self.evaluate(text, [first, second])[3])

    def test_reporting_verb_and_terminal_org_punctuation_keep_adjacent_text(self):
        text = "أعلنت ريم زيدان أن جامعة المرفأ ستتعاون مع مؤسسة الجسر الثقافي. ثم غادرت."
        verb = entity(text, "أعلنت", "GIVEN_NAME")
        speaker = entity(text, "ريم زيدان", "PERSON", source="other")
        organization = entity(text, "مؤسسة الجسر الثقافي.", "ORGANIZATION")
        effective, excluded, _, counts = self.evaluate(text, [verb, speaker, organization], language="ar")
        self.assertEqual(counts["reject"], 1)
        self.assertEqual(counts["repair"], 1)
        self.assertEqual([item["text"] for item in effective], ["ريم زيدان", "مؤسسة الجسر الثقافي"])
        self.assertEqual([item["text"] for item in excluded], ["أعلنت"])
        self.assertFalse(self.evaluate(text, [verb], language="ar")[1])

    def test_required_verifier_failure_aborts(self):
        class Missing:
            def adjudicate(self, request, candidates):
                return []

        registry = algorithms()
        registry.register("missing-decisions", "Example", Missing(), Cap.ADJUDICATE)
        recipe = profile(step("missing-decisions", Cap.ADJUDICATE), legacy=False)
        with self.assertRaisesRegex(EngineError, "incomplete or duplicate"):
            run_detection("The fictional name is Jo Vale.", ["PERSON"], "en",
                          [{"phrase": "Jo Vale", "entity_type": "PERSON"}], profile=recipe, registry=registry)

    def test_verification_checkpoints_between_candidate_batches(self):
        text = "X " * 160
        items = [span(text, a, a + 1, "PERSON", .7) for a in range(0, len(text), 2)]
        calls = 0

        def checkpoint():
            nonlocal calls
            calls += 1
            if calls == 2:
                raise EngineError("Cancelled", "cancelled")

        req = Request(text, "en", frozenset({"PERSON"}), [], checkpoint, lambda *_: None)
        with self.assertRaisesRegex(EngineError, "Cancelled"):
            EvidenceVerifier().adjudicate(req, candidates(items, text))
        self.assertEqual(calls, 2)

    def test_rejected_hypothesis_cannot_reappear_during_reconciliation(self):
        class Mentions:
            def detect(self, req):
                return [entity(req.text, "Amber City Council", "ORGANIZATION", provenance=["a", "b"]),
                        entity(req.text, "ACC", "ORGANIZATION")]

        class RejectFirstAcronym:
            def adjudicate(self, req, candidates):
                return [Decision(item.id, Action.REJECT if item.span["text"] == "ACC" else Action.ACCEPT,
                                 "fixture_judgment") for item in candidates]

        registry = algorithms()
        registry.register("mentions", "Example", Mentions(), Cap.DETECT)
        registry.register("rejector", "Example", RejectFirstAcronym(), Cap.ADJUDICATE)
        recipe = profile(step("mentions", Cap.DETECT), step("rejector", Cap.ADJUDICATE), legacy=False)
        recipe["steps"][-2] = step("taxonomy-aware", Cap.FUSE)
        result = run_detection("Amber City Council (ACC) replied. ACC replied.", ["ORGANIZATION"], "en",
                               profile=recipe, registry=registry)
        self.assertEqual([item["text"] for item in result["detections"]], ["Amber City Council", "ACC"])
        self.assertEqual(result["detections"][1]["start"], 34)

    def test_indirect_description_is_review_only_and_opt_in(self):
        text = "Records were shared with the only pediatric surgeon on the island."
        recipe = profile(legacy=False)
        result = run_detection(text, ["INDIRECT_IDENTIFIER"], "en", profile=recipe)
        self.assertEqual(result["detections"][0]["text"], "the only pediatric surgeon on the island")
        self.assertTrue(result["detections"][0]["requires_review"])
        self.assertFalse(run_detection(text, ["EMAIL_ADDRESS"], "en", profile=recipe)["detections"])
        ordinary = "Records were shared with a pediatric surgeon on the island."
        self.assertFalse(run_detection(ordinary, ["INDIRECT_IDENTIFIER"], "en", profile=recipe)["detections"])


class ScopedProfileTests(unittest.TestCase):
    def test_installed_specialist_applicability_and_explicit_activation(self):
        class Detector:
            def detect(self, req, decoding=None):
                return req.infer(lambda: [entity(req.text, "هالة", "PERSON")])

        with tempfile.TemporaryDirectory() as root, Store(Path(root) / "engine") as store:
            root = Path(root)
            bundle = root / "bundle"
            bundle.mkdir()
            files = {"fixture.onnx": b"fixture", "tokenizer.json": b"{}"}
            for name, content in files.items():
                (bundle / name).write_bytes(content)
            (bundle / "veil-model.json").write_text(json.dumps(declaration(files, [spec(languages=["ar"])])))
            installed = install_local(store, bundle)
            component = "model:" + installed["id"]
            sessions = ModelSessions()
            sessions.loaded[installed["id"]] = Detector()
            engine = Engine(store, sessions)
            recipe = profile(step(component, Cap.DETECT), legacy=False, languages=("en", "fr", "es", "ar"))
            saved = engine.profiles.save(recipe)
            self.assertIsNone(engine.profiles.active_id())
            exported = engine.dispatch({"action": "profile_export", "id": saved["id"]})
            profile_path = root / "profile.json"
            profile_path.write_text(json.dumps(exported))
            imported = engine.dispatch({"action": "profile_import", "path": str(profile_path)})
            self.assertEqual(exported, engine.dispatch({"action": "profile_export", "id": imported["id"]}))
            engine.profiles.activate(saved["id"])
            for language, enabled, decision, calls in [
                ("en", ["PERSON"], "skipped_language", 0),
                ("ar", ["ORGANIZATION"], "skipped_categories", 0),
                ("ar", ["PERSON"], "run", 1),
            ]:
                engine.dispatch({"action": "detect", "language": language, "text": "هالة", "entities": enabled})
                actual = next(row for row in engine.last_run["metrics"] if row["component"] == component)
                self.assertEqual((actual["decision"], actual["model_calls"]), (decision, calls))
            result = engine.dispatch({"action": "detect", "language": "ar", "text": "هالة", "entities": []})
            self.assertFalse(result["detections"])
            self.assertFalse(engine.last_run["metrics"])
            with self.assertRaisesRegex(EngineError, "none of the profile languages"):
                engine.profiles.save({**recipe, "languages": ["en"]})

    def test_language_scoped_generator_has_classifier_on_each_language_that_uses_it(self):
        class ScopedDetector:
            calls = 0

            def detect(self, request):
                self.calls += 1
                return []

        class Rules:
            def detect(self, request):
                return []

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        store = Store(directory.name)
        self.addCleanup(store.close)
        engine = Engine(store)
        registry = engine.registry
        detector = ScopedDetector()
        registry.register("arabic-example", "Example", detector, Cap.DETECT, languages=("ar",))
        recipe = profile(step("capitalized-phrases", Cap.GENERATE), step("contextual-linear", Cap.CLASSIFY),
                         legacy=False, languages=("en", "ar"))
        with self.assertRaisesRegex(EngineError, "for each language"):
            engine.profiles.validate(recipe)
        scoped = engine.profiles.validate(profile(step("arabic-example", Cap.DETECT),
                                                   legacy=False, languages=("en", "ar")))
        metrics = []
        run_detection("مرحبا", ["PERSON"], "en", profile=scoped, core=Rules(), registry=registry, metrics=metrics)
        self.assertEqual(detector.calls, 0)
        self.assertEqual(next(x for x in metrics if x["component"] == "arabic-example")["decision"],
                         "skipped_language")
        run_detection("مرحبا", ["PERSON"], "ar", profile=scoped, core=Rules(), registry=registry)
        self.assertEqual(detector.calls, 1)


class BoundaryContractTests(unittest.TestCase):
    def test_manifest_requires_exact_pinned_files_and_checksums(self):
        package, _ = package_spec(MANIFEST)
        self.assertEqual(package["adapters"][0]["capability"], Cap.DETECT)
        for change in ("config.json", "model.py"):
            manifest = copy.deepcopy(MANIFEST)
            manifest["files"][change] = "0" * 64
            with self.assertRaises(EngineError):
                package_spec(manifest)

    def test_missing_optional_dependency_is_explicit(self):
        with patch("veil_engine.semantic_runtime.runtime_available", return_value=False):
            with self.assertRaises(EngineError) as caught:
                BoundaryAdapter(None, None, None)
        self.assertEqual(caught.exception.code, "model_unavailable")

    def test_offsets_raw_scores_and_overlap_are_checked(self):
        source = "🧪 ليلى منصور، ليلى"
        schema = {key: SCHEMA[key] for key in ("PERSON", "LOCATION")}
        hits = {"entities": {
            "PERSON": [{"start": 2, "end": 12, "text": source[2:12], "confidence": .92},
                       {"start": 14, "end": 18, "text": source[14:18], "confidence": .91}],
            "LOCATION": [{"start": 2, "end": 6, "text": source[2:6], "confidence": .50}],
        }}
        rows = list(boundary_spans(hits, source, 20, schema))
        self.assertEqual([(row["start"], row["end"]) for row in rows], [(22, 32), (34, 38), (22, 26)])
        for field, value in (("confidence", float("nan")), ("text", "wrong"), ("start", True)):
            invalid = copy.deepcopy(hits)
            invalid["entities"]["PERSON"][0][field] = value
            with self.assertRaises(EngineError):
                list(boundary_spans(invalid, source, 20, schema))
        with self.assertRaises(EngineError):
            list(boundary_spans({"entities": {}}, source, 0, schema))

    def test_window_coverage_reaches_every_character_and_respects_cancellation(self):
        text = ("🧪 Héloïse بَيْرُوت; مرحبًا. " * 1200) + "final"
        spans = list(windows(text, lambda: None))
        self.assertEqual(spans[0][0], 0)
        self.assertEqual(spans[-1][1], len(text))
        self.assertTrue(all(b[0] < a[1] for a, b in zip(spans, spans[1:])))
        self.assertTrue(all(end - start <= 1000 for start, end in spans))
        calls = 0

        def checkpoint():
            nonlocal calls
            calls += 1
            if calls == 3:
                raise EngineError("Cancelled", "cancelled")

        with self.assertRaisesRegex(EngineError, "Cancelled"):
            list(windows(text, checkpoint))

    def test_invalid_source_unicode_is_a_controlled_error(self):
        with self.assertRaises(EngineError) as error:
            run_detection("\ud800", [], "en")
        self.assertEqual(error.exception.code, "unsupported_input")
