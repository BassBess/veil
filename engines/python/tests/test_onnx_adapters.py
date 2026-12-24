"""Tiny generated graphs and a fictional vocabulary exercise the real optional runtime."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from veil_engine.components import Capability, EngineError
from veil_engine.model_import import install_local
from veil_engine.model_store import Store
from veil_engine.service import Engine

HAS_ONNX = all(importlib.util.find_spec(name) for name in ("numpy", "onnx", "onnxruntime", "tokenizers"))


@unittest.skipUnless(HAS_ONNX, "Optional ONNX runtime dependencies are unavailable")
class OnnxTests(unittest.TestCase):
    def setUp(self):
        from onnx import TensorProto, helper
        from tokenizers import Tokenizer, models, pre_tokenizers

        self.helper = helper
        self.TensorProto = TensorProto
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.bundle = self.root / "fictional"
        self.bundle.mkdir()
        tokenizer = Tokenizer(models.WordLevel({"[UNK]": 0, "Mira": 1, "Vale": 2, "x": 3}, unk_token="[UNK]"))
        tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
        tokenizer.save(str(self.bundle / "tokenizer.json"))
        self.store = Store(self.root / "store")
        self.addCleanup(self.store.close)
        self.engine = Engine(self.store)
        self.addCleanup(self.engine.sessions.close)

    def make_graph(self, nodes, inputs, outputs, initializer=(), **settings):
        return self.helper.make_model(
            self.helper.make_graph(nodes, "Synthetic fixture", inputs, outputs, initializer),
            ir_version=10, opset_imports=[self.helper.make_opsetid("", 18)], **settings
        ).SerializeToString()

    def fixture(self):
        h, t = self.helper, self.TensorProto
        vocabulary = h.make_tensor("lookup", t.FLOAT, [4, 3], [10, 0, 0, 0, 10, 0, 0, 0, 10, 10, 0, 0])
        tokens = self.make_graph(
            [h.make_node("Gather", ["lookup", "tokens"], ["ner"])],
            [h.make_tensor_value_info("tokens", t.INT64, [1, "n"])],
            [h.make_tensor_value_info("ner", t.FLOAT, [1, "n", 3])], [vocabulary],
        )
        context = self.make_graph(
            [h.make_node("Constant", [], ["classes"], value=h.make_tensor("scores", t.FLOAT, [1, 2], [0, 6]))],
            [h.make_tensor_value_info("ids", t.INT32, [1, "sequence"]),
             h.make_tensor_value_info("segments", t.INT32, [1, "sequence"])],
            [h.make_tensor_value_info("classes", t.FLOAT, [1, 2])],
        )
        (self.bundle / "tokens.onnx").write_bytes(tokens)
        (self.bundle / "context.onnx").write_bytes(context)
        manifest = {
            "schema": 1, "name": "Synthetic Veil model", "version": "1", "license": "CC0-1.0",
            "files": {item.name: hashlib.sha256(item.read_bytes()).hexdigest() for item in self.bundle.iterdir()},
            "adapters": [
                {"adapter": "onnx-token-v1", "languages": ["en"], "model": "tokens.onnx",
                 "tokenizer": "tokenizer.json", "labels": ["O", "B-PER", "I-PER"],
                 "inputs": {"input_ids": "tokens"}, "output": "ner", "max_length": 8, "stride": 3},
                {"adapter": "onnx-context-v1", "languages": ["en"], "model": "context.onnx",
                 "tokenizer": "tokenizer.json", "labels": ["O", "ORG"],
                 "inputs": {"input_ids": "ids", "token_type_ids": "segments"}, "output": "classes",
                 "max_length": 8, "context_input": "pair"},
            ],
        }
        (self.bundle / "veil-model.json").write_text(json.dumps(manifest))
        return manifest

    def test_local_token_and_context_model_through_active_profile(self):
        self.fixture()
        model = install_local(self.store, self.bundle)
        component = "model:" + model["id"]
        profile = {
            "schema": 1, "name": "Fictional pass", "policy": "static", "legacy_nlp": False,
            "languages": ["en"], "budget": {},
            "steps": [{"component": name, "capability": capability} for name, capability in [
                (component, Capability.DETECT), ("capitalized-phrases", Capability.GENERATE),
                (component, Capability.CLASSIFY), ("exact-span", Capability.FUSE), ("veil-ranking", Capability.RANK)]],
        }
        self.assertFalse(self.engine.dispatch({"action": "status"})["models"][0]["loaded"])
        saved = self.engine.dispatch({"action": "profile_save", "profile": profile})
        self.engine.dispatch({"action": "profile_activate", "id": saved["id"]})
        self.assertTrue(self.engine.dispatch({"action": "status"})["models"][0]["loaded"])
        document = "🙂 " + "x " * 12 + "Mira Vale met Nova Guild. Email mira@example.com"
        result = self.engine.dispatch({"action": "detect", "text": document,
                                       "entities": ["PERSON", "ORGANIZATION", "EMAIL_ADDRESS"]})
        self.assertEqual([(item["text"], item["entity_type"]) for item in result["detections"]],
                         [("Mira Vale", "PERSON"), ("Nova Guild", "ORGANIZATION"),
                          ("mira@example.com", "EMAIL_ADDRESS")])
        self.assertEqual(result["detections"][0]["start"], document.index("Mira"))
        for item in result["detections"]:
            self.assertEqual(item["text"], document[item["start"]:item["end"]])
            self.assertGreater(item["confidence"], 0.5)
        model_metrics = [item for item in self.engine.last_run["metrics"] if item["component"] == component]
        self.assertTrue(all(item["model_calls"] > 0 for item in model_metrics))
        self.engine.dispatch({"action": "model_unload", "id": model["id"]})
        self.assertFalse(self.engine.dispatch({"action": "status"})["models"][0]["loaded"])
        self.engine.dispatch({"action": "detect", "text": document, "entities": ["PERSON"]})
        self.assertTrue(self.engine.dispatch({"action": "status"})["models"][0]["loaded"])

    def test_declared_compatibility_is_verified_at_load(self):
        manifest = self.fixture()
        manifest["adapters"][0]["inputs"] = {"input_ids": "incorrect"}
        (self.bundle / "veil-model.json").write_text(json.dumps(manifest))
        model = install_local(self.store, self.bundle)
        with self.assertRaisesRegex(EngineError, "input names"):
            self.engine.dispatch({"action": "model_load", "id": model["id"]})
        self.assertFalse(self.engine.dispatch({"action": "status"})["models"][0]["loaded"])

    def test_category_selection_skips_inference_and_preserves_custom_rules(self):
        self.fixture()
        model = install_local(self.store, self.bundle)
        profile = {
            "schema": 1, "name": "Category gating", "policy": "static", "legacy_nlp": False,
            "languages": ["en"], "budget": {},
            "steps": [{"component": "model:" + model["id"], "capability": Capability.DETECT,
                       "decoder": {"mode": "constrained", "min_confidence": .3}},
                      {"component": "exact-span", "capability": Capability.FUSE},
                      {"component": "veil-ranking", "capability": Capability.RANK}],
        }
        stored = self.engine.profiles.save(profile)
        self.engine.profiles.activate(stored["id"])
        self.engine.sessions.unload(model["id"])
        source = "🙂 " + "x " * 7 + "Mira Vale sent mira@example.com. Project Cedar."
        fields = {"action": "detect", "text": source, "language": "en"}
        self.assertEqual(self.engine.dispatch({**fields, "entities": []}),
                         {"detections": [], "suppressed": []})
        self.assertFalse(self.engine.last_run["metrics"])
        result = self.engine.dispatch({**fields, "entities": ["EMAIL_ADDRESS", "ORGANIZATION"],
                                      "rules": [{"entity_type": "ORGANIZATION", "phrase": "Project Cedar"}]})
        self.assertEqual([s["text"] for s in result["detections"]], ["mira@example.com", "Project Cedar"])
        self.assertFalse(self.engine.sessions.is_loaded(model))
        result = self.engine.dispatch({**fields, "entities": ["PERSON"]})
        self.assertEqual([s["text"] for s in result["detections"]], ["Mira Vale"])
        self.assertTrue(self.engine.sessions.is_loaded(model))
        self.assertEqual(stored["steps"][0]["decoder"]["version"], 1)

    def test_verified_recommendation_saves_once_and_requires_explicit_activation(self):
        base = self.fixture()
        required = {}
        for key, revision in (("horizon-small", "1"), ("nym-small", "2")):
            manifest = {**base, "version": revision, "name": key,
                        "adapters": [{**base["adapters"][0], "languages": ["en", "fr", "es", "ar"]}],
                        "files": {name: digest for name, digest in base["files"].items() if name != "context.onnx"}}
            entry = {"repository": key, "manifest": manifest,
                     "sizes": {name: (self.bundle / name).stat().st_size for name in manifest["files"]}}
            required[key] = entry
        with patch("veil_engine.model_library.VERIFIED_MODELS", required):
            plan = {"action": "recommended_downloads"}
            self.assertEqual(len(self.engine.dispatch(plan)), 2)
            self.assertTrue(all(m["installed_id"] is None for m in
                                self.engine.dispatch({"action": "status"})["catalog"]))
            with self.assertRaisesRegex(EngineError, "Install the verified models"):
                self.engine.dispatch({"action": "profile_save_recommended"})
            for entry in required.values():
                (self.bundle / "veil-model.json").write_text(json.dumps(entry["manifest"]))
                installed = install_local(self.store, self.bundle / "veil-model.json")
            self.assertEqual(self.engine.dispatch(plan), [])
            fresh = self.engine.dispatch({"action": "status"})
            self.assertIsNone(fresh["active_profile"])
            self.assertFalse(any(m["loaded"] for m in fresh["models"]))
            profile = self.engine.dispatch({"action": "profile_save_recommended"})
            self.assertEqual(self.engine.dispatch({"action": "profile_save_recommended"}), profile)
            self.assertIsNone(self.engine.profiles.active_id())
            custom_doc = {key: value for key, value in profile.items() if key not in {"id", "recipe"}}
            custom = self.engine.profiles.save({**custom_doc, "name": "Fictional custom profile"})
            self.engine.profiles.activate(custom["id"])
            self.assertEqual(self.engine.dispatch({"action": "profile_activate_recommended"}), profile["id"])
            self.assertEqual(self.engine.profiles.get(custom["id"])["name"], "Fictional custom profile")
            self.assertEqual(self.engine.profiles.active_id(), profile["id"])
            self.assertEqual(self.engine.profiles.get(profile["id"])["recipe"], {"id": "veil.default", "version": 1})
            self.assertTrue(all(model["loaded"] for model in self.engine.dispatch({"action": "status"})["models"]))
            artifact = self.store.models / installed["id"] / "tokenizer.json"
            original = artifact.read_bytes()
            artifact.unlink()
            repair = [{"modelId": installed["id"], "size": len(original)}]
            self.assertEqual(self.engine.dispatch(plan), repair)
            artifact.write_bytes(b"x" * len(original))
            self.assertEqual(self.engine.dispatch(plan), repair)
            action = {"action": "prepare_standard_repair", "id": installed["id"]}
            self.engine.dispatch(action)
            self.assertIsNone(self.engine.profiles.active_id())
            artifact.write_bytes(original)
            self.assertEqual(self.engine.dispatch(plan), [])

    def test_native_runtime_rejects_external_data_and_custom_ops(self):
        from veil_engine.runtime import OnnxRuntime

        h, t = self.helper, self.TensorProto
        graph = self.make_graph(
            [h.make_node("Arbitrary", ["x"], ["y"], domain="third.party")],
            [h.make_tensor_value_info("x", t.FLOAT, [1])],
            [h.make_tensor_value_info("y", t.FLOAT, [1])],
        )
        with self.assertRaisesRegex(EngineError, "custom operators"):
            OnnxRuntime().open(graph)
        remote = h.make_tensor("external", t.FLOAT, [1], [1])
        remote.data_location = t.EXTERNAL
        item = remote.external_data.add()
        item.key, item.value = "location", "../external.bin"
        graph = self.make_graph(
            [], [], [h.make_tensor_value_info("external", t.FLOAT, [1])], [remote],
        )
        with self.assertRaisesRegex(EngineError, "external tensor data"):
            OnnxRuntime().open(graph)
