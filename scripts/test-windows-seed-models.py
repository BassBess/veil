"""Small regression fixtures for catalog recovery without real model weights."""
import copy
import hashlib
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from sqlite3 import DatabaseError
import unittest
from unittest.mock import patch

from veil_engine.default_recipe import MODELS, profile_template
from veil_engine.model_library import VERIFIED_MODELS
from veil_engine.model_store import Store, model_identity
from veil_engine.profiles import DEFAULT_STEPS
from veil_engine.service import Engine

spec = importlib.util.spec_from_file_location("seed", Path(__file__).with_name("windows-seed-models.py"))
seed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seed)


class SeedModelsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.target = self.root / "app" / "privacy-engine"
        self.target.parent.mkdir()
        self.vault = self.target.parent / "identities.vault"
        self.vault.write_bytes(b"fictional vault marker")
        self.bundle = self.root / "m"
        self.entries = {}
        for key in MODELS:
            entry = copy.deepcopy(VERIFIED_MODELS[key])
            for name in entry["sizes"]:
                path = self.bundle / key / name
                path.parent.mkdir(parents=True, exist_ok=True)
                data = f"synthetic {key} {name}".encode()
                path.write_bytes(data)
                entry["sizes"][name] = len(data)
                entry["manifest"]["files"][name] = hashlib.sha256(data).hexdigest()
            self.entries[key] = entry
        registry = patch.dict(VERIFIED_MODELS, self.entries)
        preload = patch("veil_engine.runtime.ModelSessions.load", autospec=True)
        for substitute in (registry, preload):
            substitute.start()
            self.addCleanup(substitute.stop)

    def seed(self):
        seed.provision(self.bundle, self.target)
        self.assertEqual(self.vault.read_bytes(), b"fictional vault marker")

    def assert_default(self):
        with Store(self.target) as store:
            profiles = Engine(store).profiles
            self.assertEqual(len(store.installed()), 2)
            profile, = profiles.listing()
            self.assertEqual(profile["recipe"], {"id": "veil.default", "version": 1})
            self.assertEqual(profiles.active_id(), profile["id"])
            for model in store.installed():
                store.verify_orphan(store.models / model["id"], model["files"], lambda: None)
            return profile["id"]

    def test_empty_directory_and_repeated_launch(self):
        self.target.mkdir()
        self.seed()
        first = self.assert_default()
        self.seed()
        self.assertEqual(self.assert_default(), first)

    def test_partial_orphan_and_missing_catalog(self):
        data, files, _ = seed.pinned_metadata(self.entries[MODELS[0]])
        with Store(self.target) as store:
            target = store.models / model_identity(data, files)
            target.mkdir()
        (target / "README.md").write_bytes((self.bundle / MODELS[0] / "README.md").read_bytes())
        self.seed()
        self.assert_default()

    def test_partial_registered_model_and_existing_custom_profile(self):
        self.seed()
        with Store(self.target) as store:
            engine = Engine(store)
            custom = engine.profiles.save({**profile_template(DEFAULT_STEPS), "name": "Fictional custom"})
            engine.profiles.activate(custom["id"])
            model = store.installed()[0]
            directory = store.models / model["id"]
            (directory / "config.json").unlink()
            (directory / "tokenizer.json").write_bytes(b"truncated synthetic tokenizer")
            intact = directory / "README.md"
            original_stat = intact.stat()
        self.seed()
        with Store(self.target) as store:
            self.assertEqual(store.model(model["id"]), model)
            store.verify_orphan(directory, model["files"], lambda: None)
            self.assertEqual(intact.stat().st_mtime_ns, original_stat.st_mtime_ns)
            self.assertEqual(Engine(store).profiles.active_id(), custom["id"])
            self.assertEqual(Engine(store).profiles.get(custom["id"])["name"], custom["name"])

    def test_explicit_deactivation_and_deletion_are_preserved(self):
        self.seed()
        with Store(self.target) as store:
            profiles = Engine(store).profiles
            profile = profiles.active_id()
            profiles.activate(None)
            profiles.delete(profile)
        self.seed()
        with Store(self.target) as store:
            self.assertIsNone(Engine(store).profiles.active_id())

    def test_bad_bundle_leaves_catalog_untouched(self):
        path = self.bundle / MODELS[-1] / "config.json"
        path.write_bytes(b"invalid")
        with self.assertRaisesRegex(seed.SetupError, "VEIL-MODELS"):
            self.seed()
        self.assertFalse(self.target.exists())

    def test_corrupt_catalog_is_kept(self):
        self.target.mkdir()
        catalog = self.target / "engine.sqlite3"
        catalog.write_bytes(b"invalid catalog")
        with self.assertRaises(DatabaseError):
            self.seed()
        self.assertEqual(catalog.read_bytes(), b"invalid catalog")


if __name__ == "__main__":
    unittest.main()
