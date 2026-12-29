import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from veil_engine.diagnostics import detector_probe, pdf_probe, snapshot
from veil_engine.languages import ModelUnavailable
from veil_engine.default_recipe import profile_template
from veil_engine.model_store import Store
from veil_engine.profiles import DEFAULT_STEPS
from veil_engine.service import Engine, legacy_availability


class DiagnosticsTests(unittest.TestCase):
    def test_missing_pdf_binding_is_a_content_free_status(self):
        with patch.dict("sys.modules", {"pymupdf": None}):
            self.assertEqual(pdf_probe(), {"status": "unavailable"})

    def test_ignores_untrusted_profile_model_and_run_text(self):
        class Fixture:
            def dispatch(self, action):
                return {
                    "active_profile": "private-id",
                    "profiles": [{"id": "private-id", "name": "private-title", "languages": ["fr"],
                                  "legacy_nlp": False, "budget": {}, "steps": [{"capability": "span_detection",
                                                                               "component": "private-path"}]}],
                    "models": [{"id": "private-model", "active": True, "name": "private-name"}],
                    "catalog": [],
                    "runtime_capabilities": {"legacy": {"languages": {"fr": False}}, "onnx": {"usable": True},
                                             "gliner": {"usable": False}, "worker_isolation": "private-environment"},
                    "tracer_pack": {"ready": False},
                    "recommended_profile": {"saved_id": None},
                    "last_run": {"status": "complete", "text": "private-document"},
                }
        report = snapshot(Fixture())
        self.assertNotIn("private-", json.dumps(report))
        self.assertEqual(report["profile"], "custom")
        self.assertEqual(report["custom_model_count"], 1)
        self.assertEqual(report["last_detection"], "complete")
        self.assertIsNone(report["runtime"]["tracer"])
        self.assertIn("pymupdf-lite", report["packages"])
        fixture = Fixture()
        state = fixture.dispatch({})
        state["advanced_profile"] = {"active": True}
        with patch.object(fixture, "dispatch", return_value=state):
            self.assertEqual(snapshot(fixture)["profile"], "advanced")

    def test_same_capabilities_distinguish_builtin_detectors_fusion_and_ranking(self):
        with TemporaryDirectory() as directory, Store(directory) as store:
            engine = Engine(store)
            profile = profile_template(DEFAULT_STEPS)
            profile["name"] = "private-profile"
            profile["steps"].insert(0, {"component": "affiliated-roles-v1", "capability": "span_detection"})
            engine.profiles.save(profile, activate_if_first=True)
            previous = snapshot(engine)
            for index, component in enumerate(("spreadsheet-staff-ids-v1", "taxonomy-aware", "confidence-ranking")):
                profile["steps"][index]["component"] = component
                engine.profiles.save(profile, engine.profiles.active_id())
                current = snapshot(engine)
                self.assertNotEqual(previous["settings"], current["settings"])
                self.assertEqual(current["settings"]["steps"][index]["component"], component)
                self.assertNotIn("private-", json.dumps(current))
                previous = current
            engine.dispatch({"action": "detect", "language": "en", "entities": ["EMAIL_ADDRESS"],
                             "text": "private-document morgan@example.org"})
            report = snapshot(engine)
            self.assertNotIn("private-", json.dumps(report))
            self.assertNotIn("morgan", json.dumps(report))
            decisions = {step["component"]: step["decision"] for step in report["last_components"]}
            self.assertEqual(decisions["spreadsheet-staff-ids-v1"], "skipped_categories")
            self.assertEqual(decisions["confidence-ranking"], "run")

    def test_fictional_core_probe_does_not_need_an_installed_model(self):
        self.assertEqual(detector_probe(), "passed")

    def test_legacy_language_readiness_updates_in_a_warm_worker(self):
        installed = {"en"}

        def require(language):
            if language not in installed:
                raise ModelUnavailable("Fictional missing language pack")

        with patch("veil_engine.languages.require_legacy_language", side_effect=require):
            self.assertTrue(legacy_availability()["en"])
            self.assertFalse(legacy_availability()["fr"])
            installed.clear()
            installed.add("fr")
            self.assertFalse(legacy_availability()["en"])
            self.assertTrue(legacy_availability()["fr"])
