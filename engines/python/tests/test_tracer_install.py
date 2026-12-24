import hashlib
import io
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from veil_engine import language_pack, model_download, service, tracer_provision, tracer_runtime
from veil_engine.components import EngineError
from veil_engine.default_recipe import ADVANCED_RECIPE, profile_template, recommended_profile
from veil_engine.model_store import Store, canonical


FILES = {
    "config.json": b"{}",
    "model.safetensors": b"example-model-bytes",
    "modeling_pii_masking.py": b"# fictional fixture\n",
}
JOB_ID = "a" * 32


class FixtureHub:
    def __init__(self):
        self.requests = []
        self.interrupted = True

    def open(self, path, *, offset=0):
        name = path.rsplit("/", 1)[-1]
        original = FILES[name]
        self.requests.append((name, offset))
        body = original[:5] if self.interrupted and name == "model.safetensors" else original
        stream = io.BytesIO(body[offset:])
        stream.status = 206 if offset else 200
        stream.headers = {"Content-Range": f"bytes {offset}-{len(original) - 1}/{len(original)}"}
        return stream


class TracerInstallationTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.root = Path(folder) / "catalog"
        self.target = self.root / language_pack.KEY
        self.enterContext(patch.object(language_pack, "SIZES", {name: len(data) for name, data in FILES.items()}))
        self.enterContext(patch.object(language_pack, "ASSET", {
            **language_pack.ASSET,
            "sha256": {name: hashlib.sha256(data).hexdigest() for name, data in FILES.items()},
        }))

    def test_diagnostics_distinguish_receipt_from_verification(self):
        with Store(self.root) as store:
            engine = service.Engine(store)
            def report(verify):
                return engine.dispatch({"action": "diagnostics", "verify": verify})["runtime"]

            self.assertEqual(report(True)["tracer_integrity"], "missing")
            hub = FixtureHub()
            hub.interrupted = False
            language_pack.install(store, True, lambda: None, lambda *_: None, hub=hub)
            self.assertEqual(report(False)["tracer_integrity"], "receipt_checked")
            self.assertEqual(report(True)["tracer_integrity"], "verified")
            self.assertEqual(report(True)["tracer_revision"], language_pack.ASSET["revision"])
            (self.target / "config.json").write_bytes(b"[]")
            self.assertEqual(report(True)["tracer_integrity"], "verification_failed")

    def test_worker_resumes_an_interrupted_tracer_pack(self):
        hub = FixtureHub()
        response = []
        request = {"source": language_pack.SOURCE, "authorized": True, "job_id": JOB_ID}
        with (patch.object(service, "request_from_stdin", return_value=request),
              patch.object(service, "respond", side_effect=response.append),
              patch.object(service, "installed_runtime", return_value=True),
              patch.object(model_download, "Hub", return_value=hub)):
            service.download_job(self.root)
            self.assertEqual(response[-1]["code"], "download_interrupted")
            self.assertFalse(language_pack.ready(self.root))
            partial = self.root / ".downloads" / JOB_ID / "payload" / "model.safetensors"
            self.assertEqual(partial.read_bytes(), FILES["model.safetensors"][:5])

            hub.interrupted = False
            hub.requests.clear()
            service.download_job(self.root)
            self.assertEqual(response[-1], {"result": language_pack.KEY})
            self.assertEqual(hub.requests, [("model.safetensors", 5), ("modeling_pii_masking.py", 0)])
            self.assertFalse(partial.parent.parent.exists())
            self.assertTrue(language_pack.ready(self.root))

            hub.requests.clear()
            service.download_job(self.root)
            self.assertEqual(response[-1], {"result": language_pack.KEY})
            self.assertEqual(hub.requests, [])

    def test_legacy_pack_verifies_offline_and_changed_files_are_flagged(self):
        with Store(self.root) as store:
            self.target.mkdir()
            for name in FILES:
                (self.target / name).touch()
            self.assertFalse(language_pack.ready(self.root))
            for name, data in FILES.items():
                (self.target / name).write_bytes(data)
            self.assertFalse(language_pack.ready(self.root))
            with patch.object(model_download, "Hub", side_effect=AssertionError("network is unnecessary")):
                self.assertEqual(language_pack.install(store, True, lambda: None, lambda *_: None),
                                 {"id": language_pack.KEY})
            self.assertTrue(language_pack.ready(self.root))

            model = self.target / "model.safetensors"
            previous = model.stat()
            model.write_bytes(b"?" * previous.st_size)
            os.utime(model, ns=(previous.st_atime_ns, previous.st_mtime_ns + 2_000_000_000))
            self.assertFalse(language_pack.ready(self.root))

    def test_repair_only_downloads_the_corrupt_or_missing_files(self):
        hub = FixtureHub()
        hub.interrupted = False
        with Store(self.root) as store:
            self.target.mkdir()
            weights = self.target / "model.safetensors"
            weights.write_bytes(FILES[weights.name])
            before = weights.stat()
            (self.target / "config.json").write_bytes(b"[]")
            language_pack.install(store, True, lambda: None, lambda *_: None, job_id=JOB_ID, hub=hub)
            self.assertEqual(hub.requests, [("config.json", 0), ("modeling_pii_masking.py", 0)])
            self.assertEqual(weights.stat().st_ino, before.st_ino)
            self.assertEqual(weights.stat().st_mtime_ns, before.st_mtime_ns)
            self.assertTrue(language_pack.ready(self.root))

    def test_runtime_metadata_without_cpu_binary_is_unavailable(self):
        folder = self.root / "runtime"
        for name, version in (("torch", tracer_runtime.TORCH), ("transformers", tracer_runtime.TRANSFORMERS)):
            metadata = folder / f"{name}-{version}.dist-info" / "METADATA"
            metadata.parent.mkdir(parents=True)
            metadata.write_text(f"Name: {name}\nVersion: {version}\n", encoding="ascii")
            module = folder / name / "__init__.py"
            module.parent.mkdir()
            module.write_bytes(b"# fixture\n")
        with patch.object(tracer_runtime, "runtime_folder", return_value=folder):
            self.assertFalse(tracer_runtime.installed_runtime())
            library = folder / "torch/lib" / ("torch_cpu.dll" if sys.platform == "win32" else "libtorch_cpu.so")
            library.parent.mkdir()
            library.write_bytes(b"fixture binary")
            self.assertTrue(tracer_runtime.installed_runtime())

    def test_runtime_lock_reuses_pinned_base_dependencies(self):
        lock, _ = tracer_provision.runtime_lock()
        windows_lock = Path(__file__).resolve().parents[1] / "requirements-windows-x86_64.lock"
        base = dict(line.split()[0].split("==") for line in windows_lock.read_text().splitlines()
                    if line and not line.startswith("#"))
        for name, version in lock["base"].items():
            self.assertEqual(base[name], version)
        self.assertTrue(set(lock["base"]).isdisjoint(tracer_provision.wheel_versions(lock["wheels"])))
        self.assertTrue(all(tracer_provision.allowed_url(item["source"]) for item in lock["wheels"].values()))
        self.assertFalse(tracer_provision.allowed_url("https://files.pythonhosted.org.example.org/wheel"))
        self.assertFalse(tracer_provision.allowed_url("https://example.org@files.pythonhosted.org/wheel"))

    def test_runtime_worker_requires_explicit_authorization(self):
        with Store(self.root) as store, patch.object(tracer_provision, "open_wheels") as opener:
            with self.assertRaisesRegex(EngineError, "Authorize"):
                tracer_provision.install_runtime(store, False, lambda: None, lambda *_: None)
            opener.assert_not_called()

    def test_wheel_copy_reuses_verified_checkpoint_and_rejects_model_import(self):
        from contextlib import contextmanager
        from veil_engine.model_import import copy_artifacts

        wheel = "fixture-1.0-py3-none-any.whl"
        data = b"fictional wheel fixture"
        checksums = {wheel: hashlib.sha256(data).hexdigest()}
        sizes = {wheel: len(data)}
        requested = []

        def unopened(_):
            self.fail("Expected the wheel transfer to resume")

        @contextmanager
        def resume(name, offset, size):
            requested.append((name, offset, size))
            yield io.BytesIO(data[offset:]), True

        with TemporaryDirectory() as folder:
            target = Path(folder)
            (target / wheel).write_bytes(data[:7])
            with self.assertRaises(EngineError):
                copy_artifacts(target, [wheel], unopened, lambda: None, lambda *_: None, checksums, sizes,
                               resume=resume, pinned_sizes=True)
            for _ in range(2):
                copy_artifacts(target, [wheel], unopened, lambda: None, lambda *_: None, checksums, sizes,
                               resume=resume, pinned_sizes=True, pinned_wheels=True)
            self.assertEqual(requested, [(wheel, 7, len(data))])
            self.assertEqual((target / wheel).read_bytes(), data)

    def test_runtime_publishes_only_after_the_offline_probe_succeeds(self):
        from zipfile import ZipFile

        contents = {}
        wheels = ("pip-26.0.1-py3-none-any.whl", "fixture-1.0-py3-none-any.whl")
        for name in wheels:
            stream = io.BytesIO()
            with ZipFile(stream, "w") as archive:
                archive.writestr("module.py", "# fictional wheel contents")
            contents[name] = stream.getvalue()
        lock = {"base": {}, "wheels": {
            name: {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in contents.items()
        }}
        accepted = False
        fetched = []

        def fetch(name):
            fetched.append(name)
            return io.BytesIO(contents[name])

        def local(code, args, checkpoint):
            if code == tracer_provision.INSTALL:
                target = args[args.index("--target") + 1]
                metadata = target / "fixture-1.0.dist-info" / "METADATA"
                metadata.parent.mkdir(parents=True)
                metadata.write_text("Name: fixture\nVersion: 1.0\n", encoding="ascii")
                return True
            return accepted

        with (Store(self.root) as store,
              patch.object(tracer_provision, "runtime_lock", return_value=(lock, "a" * 64)),
              patch.object(tracer_provision, "windows_supported", return_value=True),
              patch.object(tracer_provision, "open_wheels",
                           return_value=(fetch, lambda *_: self.fail("Complete wheels should be reused"))),
              patch.object(tracer_provision, "run_local", side_effect=local)):
            destination = self.root / tracer_runtime.RUNTIME_FOLDER
            with self.assertRaisesRegex(EngineError, "import check"):
                tracer_provision.install_runtime(store, True, lambda: None, lambda *_: None, job_id=JOB_ID)
            self.assertFalse(destination.exists())
            accepted = True
            tracer_provision.install_runtime(store, True, lambda: None, lambda *_: None, job_id=JOB_ID)
            self.assertTrue(tracer_provision.verified_installation(destination))
            self.assertEqual(fetched, list(wheels))

    def test_remove_addon_protects_active_profiles_and_leaves_standard_data(self):
        from veil_engine.model_paths import lease

        with Store(self.root) as store:
            runtime = self.root / tracer_runtime.RUNTIME_FOLDER
            runtime.mkdir()
            self.target.mkdir()
            standard_file = store.models / "standard-fixture"
            standard_file.write_bytes(b"keep the standard model")
            engine = service.Engine(store)
            standard = profile_template(service.DEFAULT_STEPS)
            standard["name"] = "Standard fixture"
            standard_id = engine.profiles.save(standard)["id"]
            advanced = {**standard, "name": "Advanced fixture", "steps": [
                {"component": language_pack.KEY, "capability": "span_detection"}, *standard["steps"],
            ]}
            advanced_id = engine.profiles.save(advanced)["id"]
            with store.write():
                store.db.execute("INSERT INTO active VALUES (1, ?)", (advanced_id,))
            with self.assertRaisesRegex(EngineError, "Switch to Standard"):
                engine.dispatch({"action": "tracer_remove"})
            self.assertTrue(runtime.is_dir())
            engine.dispatch({"action": "profile_activate", "id": standard_id})
            with lease(store.locks / "tracer-pack", exclusive=False):
                with self.assertRaises(EngineError) as blocked:
                    engine.dispatch({"action": "tracer_remove"})
                self.assertEqual(blocked.exception.code, "model_busy")
            self.assertTrue(self.target.is_dir())
            engine.dispatch({"action": "tracer_remove"})
            self.assertFalse(runtime.exists())
            self.assertFalse(self.target.exists())
            self.assertEqual(standard_file.read_bytes(), b"keep the standard model")
            self.assertEqual(engine.profiles.active_id(), standard_id)
            self.assertEqual(engine.profiles.get(advanced_id), advanced)

    def test_advanced_recipe_keeps_standard_models_and_rolls_back_failed_activation(self):
        from veil_engine import profiles

        catalog = [{"id": key, "installed_id": marker * 64}
                   for key, marker in (("horizon-small", "a"), ("nym-small", "b"))]
        standard_model = {"adapters": [{"capability": "span_detection",
                                       "languages": ["en", "fr", "es", "ar"]}]}
        with (Store(self.root) as store,
              patch.object(service, "library_entries", return_value=catalog),
              patch.object(profiles, "library_entries", return_value=catalog),
              patch.object(store, "model", return_value=standard_model),
              patch.object(tracer_runtime.TracerWorker, "load") as load):
            engine = service.Engine(store)
            with patch.object(engine.sessions, "load"):
                standard = engine.dispatch({"action": "profile_activate_recommended"})
                load.side_effect = EngineError("Missing fixture add-on.", "model_unavailable")
                with self.assertRaises(EngineError):
                    engine.dispatch({"action": "profile_activate_advanced"})
                self.assertEqual(engine.profiles.active_id(), standard)

                load.side_effect = None
                advanced_id = engine.dispatch({"action": "profile_activate_advanced"})
                advanced = engine.profiles.get(advanced_id)
                self.assertEqual(advanced["recipe"], ADVANCED_RECIPE)
                self.assertIn("ar", advanced["languages"])
                self.assertEqual(advanced["steps"][1:], engine.profiles.get(standard)["steps"])
                self.assertNotIn("ar", engine.registry.components[language_pack.KEY].languages)
                self.assertEqual(engine.dispatch({"action": "profile_activate_advanced"}), advanced_id)
                self.assertEqual(engine.dispatch({"action": "profile_activate_recommended"}), standard)
    def test_failed_tracer_activation_preserves_default_v1(self):
        with Store(self.root) as store:
            default_id = "b" * 32
            default, _ = recommended_profile(
                [{"id": label, "installed_id": label} for label in ("horizon-small", "nym-small")],
                service.DEFAULT_STEPS,
            )
            # Seed the previously selected recipe without downloading either model.
            with store.write():
                store.db.execute("INSERT INTO profiles VALUES (?, ?)", (default_id, canonical(default)))
                store.db.execute("INSERT INTO active VALUES (1, ?)", (default_id,))

            engine = service.Engine(store)
            tracer = profile_template(service.DEFAULT_STEPS)
            tracer["name"] = "Tracer English"
            tracer["steps"].insert(0, {"component": language_pack.KEY, "capability": "span_detection"})
            candidate = engine.dispatch({"action": "profile_save", "profile": tracer})
            with (patch.object(tracer_runtime, "installed_runtime", return_value=False),
                  patch.object(tracer_runtime.subprocess, "Popen") as spawn):
                with self.assertRaises(EngineError) as failure:
                    engine.dispatch({"action": "profile_activate", "id": candidate["id"]})
                self.assertEqual(failure.exception.code, "model_unavailable")
                spawn.assert_not_called()
            self.assertEqual(engine.profiles.active_id(), default_id)

            self.target.mkdir()
            for name, data in FILES.items():
                (self.target / name).write_bytes(data)
            with (patch.object(tracer_runtime, "installed_runtime", return_value=True),
                  patch.object(tracer_runtime.subprocess, "Popen", side_effect=OSError("worker failed")) as spawn):
                with self.assertRaises(EngineError) as failure:
                    engine.dispatch({"action": "profile_activate", "id": candidate["id"]})
                self.assertEqual(failure.exception.code, "model_unavailable")
                spawn.assert_called_once()
            self.assertEqual(engine.profiles.active_id(), default_id)
            self.assertEqual(engine.profiles.get(default_id), default)
