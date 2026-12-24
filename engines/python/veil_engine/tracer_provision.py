"""Install the pinned Windows Tracer add-on into the model catalog."""
from contextlib import contextmanager
from functools import lru_cache
from http.client import IncompleteRead, RemoteDisconnected
import hashlib
from importlib.metadata import PackageNotFoundError, distributions, version
import json
import os
from pathlib import Path
import platform
from shutil import disk_usage, rmtree
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from zipfile import ZipFile

from packaging.utils import canonicalize_name, parse_wheel_filename

from veil_engine.components import EngineError
from veil_engine.model_download import transfer_stage
from veil_engine.model_import import copy_artifacts
from veil_engine.model_paths import check_path, lease
from veil_engine.model_store import sync_directory
from veil_engine.tracer_runtime import RUNTIME_FOLDER, installed_runtime

SOURCE = "veil:tracer-runtime/windows-x64"
LOCK_PATH = Path(__file__).with_name("tracer-windows-runtime.json")
RECEIPT = ".veil-tracer-runtime"
HOSTS = {"download.pytorch.org", "download-r2.pytorch.org", "files.pythonhosted.org"}


def runtime_lock():
    raw = LOCK_PATH.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def compatible_base(lock):
    try:
        return all(version(name) == pinned for name, pinned in lock["base"].items())
    except PackageNotFoundError:
        return False


def windows_supported():
    return (sys.platform == "win32" and sys.version_info[:2] == (3, 12)
            and platform.machine().lower() in ("amd64", "x86_64"))


@lru_cache(maxsize=1)
def runtime_option():
    if not windows_supported():
        return None
    try:
        lock, _ = runtime_lock()
        if compatible_base(lock):
            return {"source": SOURCE, "size": sum(wheel["size"] for wheel in lock["wheels"].values())}
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return None


def wheel_versions(wheels):
    names = {}
    for name in wheels:
        package, release, _, _ = parse_wheel_filename(name)
        if package != "pip":
            names[package] = str(release)
    return names


def verified_installation(folder):
    try:
        lock, identity = runtime_lock()
        receipt = folder / RECEIPT
        if (not check_path(receipt, missing=True) or receipt.stat().st_size != 64
                or receipt.read_bytes() != identity.encode("ascii")):
            return False
        installed = {canonicalize_name(dist.metadata["Name"]): dist.version
                     for dist in distributions(path=[str(folder)])}
        return installed == wheel_versions(lock["wheels"]) and compatible_base(lock)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def allowed_url(url):
    target = urlsplit(url)
    return target.scheme == "https" and target.hostname in HOSTS and target.netloc == target.hostname


class RuntimeRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        if not allowed_url(newurl):
            raise EngineError("The optional runtime download redirected to an unsupported host.")
        return super().redirect_request(request, fp, code, message, headers, newurl)


def open_wheels(wheels):
    opener = build_opener(ProxyHandler({}), RuntimeRedirects())

    @contextmanager
    def source(name, offset=0):
        url = wheels[name]["source"]
        if not allowed_url(url):
            raise EngineError("The optional runtime download source is unsupported.")
        headers = {"User-Agent": "Veil Optional Runtime", "Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        try:
            with opener.open(Request(url, headers=headers), timeout=20) as response:
                yield response
        except HTTPError as error:
            retry = error.code in (408, 429) or 500 <= error.code < 600
            raise EngineError("The optional runtime download server returned an error.",
                              "download_interrupted" if retry else "operation_failed") from None
        except (URLError, TimeoutError, IncompleteRead, RemoteDisconnected, ConnectionError):
            raise EngineError("The optional runtime download was interrupted. Resume when ready.",
                              "download_interrupted") from None

    @contextmanager
    def resume(name, offset, size):
        with source(name, offset) as response:
            if response.status == 200:
                yield response, False
            elif response.status == 206 and response.headers.get("Content-Range") == f"bytes {offset}-{size - 1}/{size}":
                yield response, True
            else:
                raise EngineError("The optional runtime server returned an invalid byte range.")

    return source, resume


def run_local(code, args, checkpoint):
    deadline = monotonic() + 600
    with subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", code, *map(str, args)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    ) as worker:
        try:
            while True:
                checkpoint()
                if monotonic() >= deadline:
                    raise EngineError("The optional runtime setup timed out.", "download_interrupted")
                try:
                    return worker.wait(timeout=0.1) == 0
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            if worker.poll() is None:
                worker.kill()
            raise


INSTALL = """
import runpy
import sys
from veil_engine.local_only import offline
offline()
sys.path.insert(0, sys.argv.pop(1))
runpy.run_module("pip", run_name="__main__")
"""

PROBE = """
import sys
from pathlib import Path
from veil_engine.local_only import offline
offline()
folder = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(folder))
import torch
import torch._dynamo
import transformers
assert Path(torch.__file__).resolve().is_relative_to(folder)
assert Path(transformers.__file__).resolve().is_relative_to(folder)
assert torch.version.cuda is None
"""


def publish(prepared, target):
    if not check_path(target, directory=True, missing=True):
        prepared.rename(target)
        return
    backup = Path(mkdtemp(prefix=".tracer-repair-", dir=target.parent))
    previous = backup / "runtime"
    try:
        target.rename(previous)
    except OSError:
        backup.rmdir()
        raise
    try:
        prepared.rename(target)
    except OSError:
        previous.rename(target)
        backup.rmdir()
        raise
    rmtree(backup, ignore_errors=True)


def remove_addon(store):
    from veil_engine.language_pack import KEY

    targets = [store.root / RUNTIME_FOLDER, store.root / KEY]
    with (lease(store.locks / "tracer-runtime", exclusive=True),
          lease(store.locks / "tracer-pack", exclusive=True)):
        present = [target for target in targets if check_path(target, directory=True, missing=True)]
        if not present:
            return
        removed = Path(mkdtemp(prefix=".tracer-remove-", dir=store.root))
        moved = []
        try:
            for target in present:
                target.rename(removed / target.name)
                moved.append(target)
        except OSError:
            for target in reversed(moved):
                (removed / target.name).rename(target)
            removed.rmdir()
            raise
        sync_directory(store.root)
        rmtree(removed)


def install_runtime(store, authorized, checkpoint, progress, *, job_id=None):
    if authorized is not True:
        raise EngineError("Authorize the optional runtime download first.")
    lock, identity = runtime_lock()
    if not windows_supported() or not compatible_base(lock):
        raise EngineError("This optional runtime requires the compatible Veil Windows x64 package.", "model_unavailable")
    target = store.root / RUNTIME_FOLDER
    wheels = lock["wheels"]
    sizes = {name: item["size"] for name, item in wheels.items()}
    hashes = {name: item["sha256"] for name, item in wheels.items()}
    with lease(store.locks / "tracer-runtime", exclusive=True, checkpoint=checkpoint):
        if installed_runtime(store.root) and target.is_dir() and run_local(PROBE, [target], checkpoint):
            return {"id": RUNTIME_FOLDER}
        with transfer_stage(store, job_id, f"{SOURCE}:{identity}") as download:
            remaining = sum(
                max(size - ((download / name).stat().st_size if check_path(download / name, missing=True) else 0), 0)
                for name, size in sizes.items()
            )
            if disk_usage(store.root).free < remaining:
                raise EngineError("Free local storage before resuming this model download.", "download_interrupted")
            source, resume = open_wheels(wheels)
            copy_artifacts(download, wheels, source, checkpoint, progress, hashes, sizes,
                           resume=resume, pinned_sizes=True, pinned_wheels=True)
            bootstrap, = [name for name in wheels if name.startswith("pip-")]
            payload = [download / name for name in wheels if name != bootstrap]
            unpacked = 0
            for wheel in payload:
                with ZipFile(wheel) as archive:
                    unpacked += sum(entry.file_size for entry in archive.infolist())
            if disk_usage(store.root).free < unpacked:
                raise EngineError("Free local storage before resuming this model download.", "download_interrupted")
            # Installed wheels contain more entries than the catalog permits in a model staging directory.
            with TemporaryDirectory(prefix=".tracer-runtime-stage-", dir=store.root) as temporary:
                staged = Path(temporary) / "runtime"
                args = [download / bootstrap, "--isolated", "--disable-pip-version-check", "install",
                        "--no-index", "--no-deps", "--no-compile", "--target", staged, *payload]
                if not run_local(INSTALL, args, checkpoint):
                    raise EngineError("Veil could not install the verified optional runtime.")
                (staged / RECEIPT).write_text(identity, encoding="ascii")
                if not verified_installation(staged) or not run_local(PROBE, [staged], checkpoint):
                    raise EngineError("The optional runtime failed its import check.", "model_unavailable")
                checkpoint()
                publish(staged, target)
                sync_directory(store.root)
    return {"id": RUNTIME_FOLDER}
