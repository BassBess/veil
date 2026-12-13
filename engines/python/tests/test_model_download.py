"""Hugging Face download policy and verification without a live network."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import socket
import tempfile
import threading
import unittest
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from veil_engine.components import EngineError
from veil_engine.model_download import Hub, ModelRedirects, discard_download, download
from veil_engine.model_import import MAX_TOKENIZER
from veil_engine.model_specs import MANIFEST
from veil_engine.model_store import BLOCK_SIZE, MAX_FILE, Store

REPO = "example/fictional-ner"
COMMIT = "b" * 40
WEIGHTS = "onnx/model_quantized.onnx"
DATA = b"fictional model weights"
DIGEST = hashlib.sha256(DATA).hexdigest()


class RedirectTests(unittest.TestCase):
    def setUp(self):
        self.handler = ModelRedirects()
        self.request = Request(f"https://huggingface.co/{REPO}/resolve/{COMMIT}/{WEIGHTS}")

    def follow(self, destination):
        return self.handler.redirect_request(self.request, None, 302, "Found", {}, destination)

    def test_trusted_cdn_lfs_xet_and_hub_redirects_keep_the_signed_url(self):
        for host in (
            "huggingface.co", "us.aws.cdn.hf.co", "europe-west4.us.gcp.cdn.hf.co",
            "CDN-LFS-EU-1.HF.CO:443", "cdn-lfs.huggingface.co", "cas-bridge.xethub.hf.co",
            "transfer.xethub-eu.hf.co",
        ):
            with self.subTest(host=host):
                url = f"https://{host}/artifact?signature=fixture%2B%2F%3D"
                redirected = self.follow(url)
                self.assertEqual(redirected.full_url, url)
                self.assertEqual(redirected.get_method(), "GET")

    def test_redirects_recheck_authority_and_scheme(self):
        self.request = self.follow("https://us.aws.cdn.hf.co/artifact")
        for url in (
            "http://us.aws.cdn.hf.co/file",
            "https://us.aws.cdn.hf.co:444/file",
            "https://other.aws.cdn.hf.co/file",
            "https://us.aws.cdn.hf.co.example.test/file",
            "https://us.aws.cdn.hf.co./file",
            "https://example.test@us.aws.cdn.hf.co/file",
            "https://us.aws.cdn.hf.co@example.test/file",
            "https://us%2eaws.cdn.hf.co/file",
            "https://anyone.hf.co/file",
            "https://127.0.0.1/file",
            "https://127.0.0.1:443/file",
            "https://s3.us-east-1.amazonaws.com/other-bucket/file",
        ):
            with self.subTest(url=url), self.assertRaisesRegex(EngineError, "unsupported download destination"):
                self.follow(url)


class FakeHub:
    def __init__(self, entries, files):
        self.requested = []
        self.files = {f"/{REPO}/resolve/{COMMIT}/{name}": value for name, value in files.items()}
        self.files[f"/api/models/{REPO}/revision/main?blobs=true"] = json.dumps(
            {"sha": COMMIT, "siblings": entries, "cardData": {"language": ["en"]}}
        ).encode()

    def open(self, path):
        self.requested.append(path)
        return io.BytesIO(self.files[path])


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(directory.name)
        self.addCleanup(self.store.db.close)

    def import_model(self, hub, selected=True):
        url = f"https://huggingface.co/{REPO}/resolve/main/{WEIGHTS}" if selected else REPO
        return download(self.store, url, True, lambda: None, lambda *_: None, hub)

    def test_pinned_lfs_download_survives_oversized_optional_tokenizer(self):
        entries = [
            {"rfilename": WEIGHTS, "size": len(DATA), "lfs": {"sha256": DIGEST}},
            {"rfilename": "tokenizer.json", "size": MAX_TOKENIZER + 1},
        ]
        hub = FakeHub(entries, {WEIGHTS: DATA})
        item = self.import_model(hub)
        self.assertEqual(hub.requested[-1], f"/{REPO}/resolve/{COMMIT}/{WEIGHTS}")
        self.assertEqual(item["files"], {WEIGHTS: {"sha256": DIGEST, "size": len(DATA)}})
        self.assertEqual(item["source"]["revision"], COMMIT)
        self.assertEqual(item["adapters"], [])
        self.assertIn(f"{MAX_TOKENIZER // 1024**2} MiB", item["compatibility_note"])

    def test_bad_lfs_digest_rejects_same_size_artifact_without_publishing(self):
        entries = [{"rfilename": WEIGHTS, "size": len(DATA), "lfs": {"sha256": "0" * 64}}]
        hub = FakeHub(entries, {WEIGHTS: DATA})
        with self.assertRaisesRegex(EngineError, "incorrect checksum"):
            self.import_model(hub)
        self.assertEqual(self.store.installed(), [])
        self.assertFalse(list(self.store.models.iterdir()))

    def test_explicit_revision_cannot_be_replaced_by_another_commit(self):
        hub = FakeHub([], {})
        requested = "a" * 40
        path = f"/api/models/{REPO}/revision/{requested}?blobs=true"
        hub.files[path] = hub.files[f"/api/models/{REPO}/revision/main?blobs=true"]
        with self.assertRaisesRegex(EngineError, "valid model revision"):
            download(self.store, f"https://huggingface.co/{REPO}/resolve/{requested}/{WEIGHTS}",
                     True, lambda: None, lambda *_: None, hub)
        self.assertEqual(hub.requested, [path])
        self.assertEqual(self.store.installed(), [])

    def test_manifest_and_lfs_checksums_must_agree(self):
        manifest = {"schema": 1, "name": "Synthetic model", "version": "1", "license": "CC0-1.0",
                    "files": {WEIGHTS: "0" * 64}}
        entries = [{"rfilename": WEIGHTS, "size": len(DATA), "lfs": {"sha256": DIGEST}},
                   {"rfilename": MANIFEST}]
        hub = FakeHub(entries, {MANIFEST: json.dumps(manifest).encode()})
        with self.assertRaisesRegex(EngineError, "disagree"):
            self.import_model(hub, selected=False)
        self.assertEqual(hub.requested[-1], f"/{REPO}/resolve/{COMMIT}/{MANIFEST}")
        self.assertEqual(self.store.installed(), [])

    def test_required_model_and_manifest_tokenizer_limits_still_apply(self):
        hub = FakeHub([{"rfilename": WEIGHTS, "size": MAX_FILE + 1}], {})
        with self.assertRaisesRegex(EngineError, "size limit"):
            self.import_model(hub)
        self.assertEqual(len(hub.requested), 1)
        manifest = {"schema": 1, "name": "Synthetic model", "version": "1", "license": "CC0-1.0",
                    "files": {"tokenizer.json": "0" * 64}}
        entries = [{"rfilename": "tokenizer.json", "size": MAX_TOKENIZER + 1}, {"rfilename": MANIFEST}]
        hub = FakeHub(entries, {MANIFEST: json.dumps(manifest).encode()})
        with self.assertRaisesRegex(EngineError, "tokenizer exceeds"):
            self.import_model(hub, selected=False)
        self.assertEqual(len(hub.requested), 2)
        self.assertEqual(self.store.installed(), [])


class ResumeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = directory.name
        self.body = b"fictional model weights\n" * (BLOCK_SIZE // 6)
        self.digest = hashlib.sha256(self.body).hexdigest()
        self.id = "d" * 32
        self.ranges = []
        self.interrupt = True
        self.honor_range = True
        self.bad_range = False
        fixture = self

        class Server(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                if self.path.startswith("/api/"):
                    body = json.dumps({
                        "sha": COMMIT,
                        "siblings": [{"rfilename": WEIGHTS, "size": len(fixture.body),
                                      "lfs": {"sha256": fixture.digest}}],
                    }).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                requested = self.headers.get("Range")
                fixture.ranges.append(requested)
                start = int(requested.removeprefix("bytes=").removesuffix("-")) if requested and fixture.honor_range else 0
                self.send_response(206 if start else 200)
                if start:
                    header_start = start + int(fixture.bad_range)
                    self.send_header("Content-Range", f"bytes {header_start}-{len(fixture.body)-1}/{len(fixture.body)}")
                self.send_header("Content-Length", str(len(fixture.body) - start))
                self.end_headers()
                if fixture.interrupt:
                    self.wfile.write(fixture.body[:BLOCK_SIZE + 64])
                    self.wfile.flush()
                    self.connection.shutdown(socket.SHUT_WR)
                    self.close_connection = True
                else:
                    try:
                        self.wfile.write(fixture.body[start:])
                    except (BrokenPipeError, ConnectionResetError):
                        pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        local = build_opener(ProxyHandler({}))
        hub = Hub()

        class FixtureOpener:
            def open(self, request, timeout):
                url = urlsplit(request.full_url)
                target = f"http://127.0.0.1:{server.server_address[1]}{url.path}"
                if url.query:
                    target += "?" + url.query
                return local.open(Request(target, headers=dict(request.header_items())), timeout=timeout)

        hub.opener = FixtureOpener()
        self.hub = hub

    def fetch(self, store, checkpoint=lambda: None, progress=lambda *_: None):
        return download(store, REPO, True, checkpoint, progress, self.hub, job_id=self.id)

    def interrupted_bytes(self):
        with Store(self.root) as store:
            with self.assertRaises(EngineError) as result:
                self.fetch(store)
            self.assertEqual(result.exception.code, "download_interrupted")
            self.assertEqual(store.installed(), [])
            partial = store.root / ".downloads" / self.id / "payload" / WEIGHTS
            self.assertTrue(0 < partial.stat().st_size < len(self.body))
            self.assertEqual(partial.read_bytes(), self.body[:partial.stat().st_size])
            return partial.stat().st_size

    def test_resumes_after_socket_loss_and_catalog_reopen(self):
        saved = self.interrupted_bytes()
        self.interrupt = False
        with Store(self.root) as reopened:
            model = self.fetch(reopened)
            self.assertEqual(model["files"][WEIGHTS], {"size": len(self.body), "sha256": self.digest})
            self.assertEqual((reopened.models / model["id"] / WEIGHTS).read_bytes(), self.body)
            discard_download(reopened, self.id)
            self.assertFalse((reopened.root / ".downloads" / self.id).exists())
        self.assertEqual(self.ranges, [None, f"bytes={saved}-"])

    def test_pause_checkpoint_resumes_with_full_response_if_range_is_ignored(self):
        self.interrupt = False
        paused = False

        def checkpoint():
            if paused:
                raise EngineError("Paused by the test.", "download_interrupted")

        def progress(received, *_):
            nonlocal paused
            paused = received >= BLOCK_SIZE

        with Store(self.root) as store:
            with self.assertRaises(EngineError) as stopped:
                self.fetch(store, checkpoint, progress)
            self.assertEqual(stopped.exception.code, "download_interrupted")
            self.assertEqual(store.installed(), [])
        self.honor_range = False
        with Store(self.root) as reopened:
            self.assertEqual(self.fetch(reopened)["files"][WEIGHTS]["sha256"], self.digest)
        self.assertEqual(self.ranges, [None, f"bytes={BLOCK_SIZE}-"])

    def test_invalid_range_keeps_model_out_of_library(self):
        self.interrupted_bytes()
        self.interrupt = False
        self.bad_range = True
        with Store(self.root) as reopened:
            with self.assertRaisesRegex(EngineError, "invalid byte range"):
                self.fetch(reopened)
            self.assertEqual(reopened.installed(), [])
