"""Linux process and socket tests for the existing model catalog."""
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import errno
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch

from veil_engine.components import EngineError
from veil_engine.model_download import download, repair
from veil_engine.model_import import install_local, open_local
from veil_engine.model_store import Store
from veil_engine.service import Engine
import test_onnx_adapters

REVISION = "f" * 40
SOURCE = f"https://huggingface.co/fixture/model/resolve/{REVISION}/model.onnx"
DATA = b"fictional artifact" * 140_000

WORKER = r"""
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.request import urlopen
from veil_engine.model_download import download, repair
from veil_engine.model_import import install_local
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions

mode, root, *args = sys.argv[1:]

def barrier(*fields):
    print(json.dumps(fields), flush=True)
    if not sys.stdin.readline():
        raise RuntimeError("Test barrier lost its owner.")

class Hub:
    def open(self, path):
        return urlopen(args[0] + path, timeout=8)

with Store(root) as store, ModelSessions() as sessions:
    if mode == "load":
        model_id = args[0]
        sessions.load(store, model_id)
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        barrier(child.pid)
        sessions.unload(model_id)
        child.terminate()
        child.wait(timeout=2)
    elif mode == "activate":
        from veil_engine.components import EngineError, algorithms
        from veil_engine.profiles import Profiles
        from unittest.mock import patch
        load = sessions.load

        def hold(*parameters):
            result = load(*parameters)
            barrier()
            return result

        with patch.object(sessions, "load", side_effect=hold):
            try:
                Profiles(store, algorithms(), sessions).activate(args[0])
            except EngineError:
                print(json.dumps({"rolled_back": not sessions.loaded}), flush=True)
            else:
                raise AssertionError("An outdated profile was activated.")
    elif mode == "stage":
        with store.stage() as directory:
            Path(directory, "model.onnx").write_bytes(b"incomplete")
            barrier()
    elif mode == "install":
        barrier()
        print(install_local(store, args[0])["id"], flush=True)
    elif mode == "fetch":
        from veil_engine.components import EngineError

        def checkpoint():
            if args[1] == "postpublish" and any(store.models.iterdir()):
                barrier()
            if args[1] == "cancel" and (store.root / "fixture-cancel").exists():
                raise EngineError("Cancelled by fixture.", "cancelled")

        def progress(*event):
            if args[1] in {"transfer", "cancel"} and event[0] >= 1024**2:
                barrier()

        def hold_verified(*parameters):
            barrier()
            return publish(*parameters)

        if args[1] == "prepublish":
            publish = store.publish
            store.publish = hold_verified
        try:
            download(store, args[3], True, checkpoint, progress, Hub())
        except EngineError as error:
            if error.code != "cancelled":
                raise
            print(json.dumps({"cancelled": True}), flush=True)
    elif mode in ("remove", "repair"):
        rename = Path.rename
        replace = os.replace

        def after_rename(source, target):
            result = rename(source, target)
            if Path(target).name == "payload":
                barrier()
            return result

        def after_replace(source, target):
            replace(source, target)
            if Path(target).name == "model.onnx":
                barrier()

        if mode == "remove":
            Path.rename = after_rename
            store.remove(args[0])
        else:
            os.replace = after_replace
            repair(store, args[1], True, lambda: None, lambda *_: None, Hub())
"""


class LoopbackHub:
    def __init__(self):
        self.transfer = Event()
        self.release = Event()
        self.mode = "valid"
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                if self.path.startswith("/api/"):
                    size = len(DATA) + (1 if owner.mode == "wrong_length" else 0)
                    value = {"sha": REVISION, "siblings": [{"rfilename": "model.onnx", "size": size,
                             "lfs": {"sha256": sha256(DATA).hexdigest()}}]}
                    payload = json.dumps(value).encode()
                elif owner.mode == "wrong_hash":
                    payload = bytes(len(DATA))
                elif owner.mode == "truncated":
                    payload = DATA[:100]
                else:
                    payload = DATA
                self.send_response(200)
                length = len(DATA) if owner.mode == "truncated" and not self.path.startswith("/api/") else len(payload)
                self.send_header("Content-Length", str(length))
                self.end_headers()
                try:
                    if owner.mode == "slow" and not self.path.startswith("/api/"):
                        self.wfile.write(payload[:1024**2])
                        self.wfile.flush()
                        owner.transfer.set()
                        if not owner.release.wait(8):
                            return
                        payload = payload[1024**2:]
                    self.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_exc):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def open(self, path):
        from urllib.request import urlopen
        return urlopen(self.url + path, timeout=8)


@unittest.skipUnless(sys.platform == "linux", "Linux lease and SIGKILL checks")
class Lifecycle(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "catalog"
        self.store = Store(self.root)
        self.addCleanup(self.store.close)

    @contextmanager
    def worker(self, mode, *args):
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([
            str(Path(__file__).parent), os.environ.get("PYTHONPATH", "")])}
        with subprocess.Popen([sys.executable, "-c", WORKER, mode, str(self.root), *map(str, args)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env, text=True) as worker:
            try:
                yield worker
            finally:
                if worker.poll() is None:
                    worker.kill()
                worker.wait(timeout=5)

    def line(self, worker):
        ready, _, _ = select.select([worker.stdout], [], [], 10)
        self.assertTrue(ready, "worker failed to reach checkpoint")
        value = worker.stdout.readline()
        self.assertTrue(value, "worker stopped before checkpoint")
        return value

    @staticmethod
    def proceed(worker):
        worker.stdin.write("\n")
        worker.stdin.flush()

    def kill(self, worker):
        worker.kill()
        self.assertEqual(worker.wait(timeout=5), -9)

    def check_integrity(self):
        self.assertEqual(self.store.db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        self.assertFalse(self.store.db.execute("PRAGMA foreign_key_check").fetchall())

    def fixture_bundle(self):
        fixture = test_onnx_adapters.OnnxTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.fixture()
        return fixture.bundle

    @unittest.skipUnless(test_onnx_adapters.HAS_ONNX, "requires locked ONNX test runtime")
    def test_two_loaded_workers_hold_inactive_model_until_unload_and_sigkill(self):
        model_id = install_local(self.store, self.fixture_bundle())["id"]
        engine = Engine(self.store)
        profile = engine.profiles.save({
            "schema": 1, "name": "Fictional active", "policy": "static", "legacy_nlp": False,
            "languages": ["en"], "budget": {},
            "steps": [{"component": f"model:{model_id}", "capability": "span_detection"},
                      {"component": "exact-span", "capability": "detection_fusion"},
                      {"component": "veil-ranking", "capability": "entity_ranking"}],
        })
        engine.profiles.activate(profile["id"])
        engine.sessions.unload(model_id)
        with self.assertRaisesRegex(EngineError, "active profile"):
            self.store.remove(model_id)
        lock = self.store.locks / model_id
        original = lock.stat()
        with self.worker("load", model_id) as first, self.worker("load", model_id) as second:
            self.line(first)
            child_pid, = json.loads(self.line(second))
            engine.profiles.activate(None)
            for action in (
                lambda: self.store.remove(model_id),
                lambda: engine.dispatch({"action": "model_configure", "id": model_id, "mappings": {}}),
                lambda: repair(self.store, model_id, True, lambda: None, lambda *_: None),
            ):
                start = time.monotonic()
                with self.assertRaises(EngineError) as caught:
                    action()
                self.assertEqual(caught.exception.code, "model_busy")
                self.assertLess(time.monotonic() - start, 2)
            interrupt = time.monotonic()
            def checkpoint():
                if time.monotonic() - interrupt > .05:
                    raise EngineError("cancelled", "cancelled")
            with self.assertRaisesRegex(EngineError, "cancelled"):
                with self.store.model_lease(model_id, exclusive=True, checkpoint=checkpoint):
                    self.fail("unexpected lease acquisition")
            self.assertLess(time.monotonic() - interrupt, .5)
            with self.store.model_lease("a" * 64, exclusive=True):
                pass
            self.proceed(first)
            self.assertEqual(first.wait(timeout=5), 0)
            with self.assertRaisesRegex(EngineError, "busy"):
                self.store.remove(model_id)
            self.kill(second)
            try:
                os.kill(child_pid, 0)
                self.store.remove(model_id)
            finally:
                try:
                    os.kill(child_pid, 9)
                except ProcessLookupError:
                    pass
        self.assertTrue(os.path.samestat(original, lock.stat()))
        self.assertFalse(self.store.contains(model_id))
        self.check_integrity()

    @unittest.skipUnless(test_onnx_adapters.HAS_ONNX, "requires locked ONNX test runtime")
    def test_concurrent_identical_installs_publish_one_directory(self):
        bundle = self.fixture_bundle()
        for _ in range(5):
            with self.worker("install", bundle) as first, self.worker("install", bundle) as second:
                self.line(first)
                self.line(second)
                self.proceed(first)
                self.proceed(second)
                model_id = self.line(first).strip()
                self.assertEqual(self.line(second).strip(), model_id)
                self.assertEqual(first.wait(timeout=5), 0)
                self.assertEqual(second.wait(timeout=5), 0)
            self.assertEqual(list(self.store.models.iterdir()), [self.store.models / model_id])
            model = self.store.model(model_id)
            self.store.verify_orphan(self.store.models / model_id, model["files"], lambda: None)
            self.store.remove(model_id)
        self.check_integrity()

    @unittest.skipUnless(test_onnx_adapters.HAS_ONNX, "requires locked ONNX test runtime")
    def test_concurrent_profile_edit_or_delete_runs_while_preload_is_blocked(self):
        model_id = install_local(self.store, self.fixture_bundle())["id"]
        tail = [{"component": "exact-span", "capability": "detection_fusion"},
                {"component": "veil-ranking", "capability": "entity_ranking"}]
        profile = {"schema": 1, "name": "Fictional rules", "policy": "static", "legacy_nlp": False,
                   "languages": ["en"], "budget": {}, "steps": tail}
        engine = Engine(self.store)
        active = engine.profiles.save(profile)["id"]
        engine.profiles.activate(active)
        candidate = {**profile, "name": "Fictional candidate",
                     "steps": [{"component": f"model:{model_id}", "capability": "span_detection"}, *tail]}
        for modify in (lambda ident: engine.profiles.save({**candidate, "name": "Edited"}, ident),
                       engine.profiles.delete):
            model_profile = engine.profiles.save(candidate)["id"]
            with self.worker("activate", model_profile) as worker:
                self.line(worker)
                modify(model_profile)
                self.proceed(worker)
                self.assertEqual(json.loads(self.line(worker)), {"rolled_back": True})
                self.assertEqual(worker.wait(timeout=5), 0)
            self.assertEqual(engine.profiles.active_id(), active)
            with self.store.model_lease(model_id, exclusive=True):
                pass
        self.check_integrity()

    def test_stage_recovery_preserves_active_and_unknown_directories(self):
        unknown = self.store.staging / ("a" * 32)
        unknown.mkdir()
        (unknown / "owner").write_text("unknown")
        with self.worker("stage") as worker:
            self.line(worker)
            with Store(self.root) as other:
                self.assertEqual(other.stage_recovery, {"reclaimed": 0, "active": 1, "unknown": 1, "scan_limited": False})
            self.kill(worker)
        with Store(self.root) as other:
            self.assertEqual(other.stage_recovery["reclaimed"], 1)
            self.assertEqual(list(other.staging.iterdir()), [unknown])

    def test_real_http_interruption_and_verified_retry(self):
        with LoopbackHub() as hub:
            for phase in ("transfer", "prepublish", "postpublish"):
                hub.mode = "slow" if phase == "transfer" else "valid"
                with self.worker("fetch", hub.url, phase, len(DATA), SOURCE) as worker:
                    if phase == "transfer":
                        self.assertTrue(hub.transfer.wait(5))
                    self.line(worker)
                    self.kill(worker)
                hub.release.set()
                self.assertFalse(self.store.installed())
                with Store(self.root) as recovered:
                    self.assertEqual(recovered.stage_recovery["reclaimed"], 1)
                    hub.mode = "valid"
                    model = download(recovered, SOURCE, True, lambda: None, lambda *_: None, hub)
                    self.assertEqual((recovered.models / model["id"] / "model.onnx").read_bytes(), DATA)
                    self.assertEqual(recovered.db.execute("SELECT count(*) FROM sources").fetchone()[0], 1)
                    recovered.remove(model["id"])
            hub.mode = "slow"
            hub.transfer.clear()
            hub.release.clear()
            cancel = self.root / "fixture-cancel"
            with self.worker("fetch", hub.url, "cancel", len(DATA), SOURCE) as worker:
                self.assertTrue(hub.transfer.wait(5))
                self.line(worker)
                cancel.touch()
                hub.release.set()
                self.proceed(worker)
                self.assertEqual(json.loads(self.line(worker)), {"cancelled": True})
                self.assertEqual(worker.wait(timeout=5), 0)
            cancel.unlink()
            self.assertFalse(self.store.installed())
            self.assertFalse(list(self.store.staging.iterdir()))
            hub.mode = "valid"
            retry = download(self.store, SOURCE, True, lambda: None, lambda *_: None, hub)
            self.assertEqual((self.store.models / retry["id"] / "model.onnx").read_bytes(), DATA)
            self.store.remove(retry["id"])
            for failure in ("truncated", "wrong_hash", "wrong_length"):
                hub.mode = failure
                with self.assertRaises(EngineError):
                    download(self.store, SOURCE, True, lambda: None, lambda *_: None, hub)
                self.assertFalse(self.store.installed())
                self.assertFalse(list(self.store.staging.iterdir()))
        self.check_integrity()

    def test_repair_and_remove_kill_leave_consistent_catalog(self):
        with LoopbackHub() as hub:
            model = download(self.store, SOURCE, True, lambda: None, lambda *_: None, hub)
            model_id = model["id"]
            artifact = self.store.models / model_id / "model.onnx"
            artifact.write_bytes(b"damaged fixture")
            with self.worker("repair", hub.url, model_id) as worker:
                self.line(worker)
                self.kill(worker)
            self.assertEqual(self.store.model(model_id), model)
            self.assertEqual(artifact.read_bytes(), DATA)
            with Store(self.root) as recovered:
                retry = repair(recovered, model_id, True, lambda: None, lambda *_: None, hub)
                self.assertEqual(retry["generation"], model.get("generation", 0) + 1)
            with self.worker("remove", model_id) as worker:
                self.line(worker)
                self.kill(worker)
            with Store(self.root) as recovered:
                self.assertEqual(recovered.stage_recovery["reclaimed"], 1)
                self.assertFalse(recovered.installed())
                self.assertEqual(download(recovered, SOURCE, True, lambda: None, lambda *_: None, hub)["id"], model_id)
        self.check_integrity()

    def test_no_follow_checks_and_injected_enospc(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        sentinel = outside / "model.onnx"
        sentinel.write_bytes(b"keep")
        alias = self.root.parent / "alias"
        alias.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(EngineError):
            Store(alias)
        for name in ("models", ".locks", ".staging"):
            target = self.root / name
            held = self.root / (name + ".held")
            target.rename(held)
            target.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(EngineError):
                Store(self.root)
            target.unlink()
            held.rename(target)
        for suffix in ("-journal", "-wal", "-shm"):
            sidecar = self.root / ("engine.sqlite3" + suffix)
            sidecar.symlink_to(sentinel)
            with self.assertRaises(EngineError):
                Store(self.root)
            sidecar.unlink()
        root = self.store.models / ("a" * 64)
        root.mkdir()
        (root / "nested").symlink_to(outside, target_is_directory=True)
        for path in ("nested/model.onnx", "../outside/model.onnx"):
            with self.assertRaises(EngineError):
                with open_local(root, path, managed=True):
                    self.fail("opened unsafe artifact")
        os.link(sentinel, root / "linked.onnx")
        os.mkfifo(root / "pipe.onnx")
        for name in ("linked.onnx", "pipe.onnx"):
            with self.assertRaises(EngineError):
                with open_local(root, name, managed=True):
                    self.fail("opened unsafe artifact")
        with LoopbackHub() as hub, patch("veil_engine.model_store.sync_directory",
                                          side_effect=OSError(errno.ENOSPC, "fixture")):
            with self.assertRaises(OSError):
                download(self.store, SOURCE, True, lambda: None, lambda *_: None, hub)
        self.assertFalse(self.store.installed())
        self.assertEqual(sentinel.read_bytes(), b"keep")
        self.check_integrity()
