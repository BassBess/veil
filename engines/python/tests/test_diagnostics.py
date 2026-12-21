import json
import unittest
from unittest.mock import patch

from veil_engine.diagnostics import detector_probe, snapshot
from veil_engine.languages import ModelUnavailable
from veil_engine.service import legacy_availability


class DiagnosticsTests(unittest.TestCase):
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
