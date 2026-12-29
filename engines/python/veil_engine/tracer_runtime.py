"""Offline worker for the installed, pinned Tracer language pack."""
from contextlib import redirect_stdout
import hashlib
from importlib.metadata import distributions
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread
from time import monotonic
import types

from veil_engine.components import EngineError
from veil_engine.language_pack import ASSET, KEY, fingerprints, ready, write_receipt
from veil_engine.model_paths import acquire, check_path

RUNTIME_FOLDER = "tracer-runtime"
TORCH = "2.8.0+cpu"
TRANSFORMERS = "5.27.1"
LANGUAGES = ("en", "fr", "es")
MAX_TEXT_BYTES = 500_000
MAX_REPLY_BYTES = 16_000_000
STARTUP_SECONDS = 90


def runtime_folder(root=None):
    if root is not None:
        managed = Path(root) / RUNTIME_FOLDER
        if check_path(managed, directory=True, missing=True):
            return managed
    return Path(sys.prefix) / RUNTIME_FOLDER


def installed_runtime(root=None):
    cpu_library = "torch_cpu.dll" if sys.platform == "win32" else "libtorch_cpu.so"
    try:
        folder = runtime_folder(root)
        files = (folder / "torch/__init__.py", folder / "transformers/__init__.py",
                 folder / "torch/lib" / cpu_library)
        if not all(check_path(path, managed=False) and path.stat().st_size > 0 for path in files):
            return False
        if root is not None and folder == Path(root) / RUNTIME_FOLDER:
            from veil_engine.tracer_provision import verified_installation

            return verified_installation(folder)
        versions = {name.lower(): dist.version for dist in distributions(path=[str(folder)])
                    if (name := dist.metadata["Name"])}
        return versions.get("torch") == TORCH and versions.get("transformers") == TRANSFORMERS
    except (OSError, EngineError):
        return False


def unavailable():
    return EngineError("Tracer needs its local CPU runtime and shared model package. Check Language profiles.",
                       "model_unavailable")


class TracerWorker:
    def __init__(self, root):
        self.root = Path(root)
        self.process = None
        self.leases = []

    def close(self):
        process, self.process = self.process, None
        leases, self.leases = self.leases, []
        try:
            if process is not None:
                if process.poll() is None:
                    process.kill()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            for descriptor in reversed(leases):
                os.close(descriptor)

    def _wait(self, operation, checkpoint, timeout=None):
        result = Queue(maxsize=1)

        def run():
            try:
                result.put((True, operation()))
            except Exception as error:
                result.put((False, error))

        Thread(target=run, daemon=True).start()
        deadline = None if timeout is None else monotonic() + timeout
        try:
            while True:
                checkpoint()
                if deadline is not None and monotonic() >= deadline:
                    raise EngineError("The Tracer worker timed out.", "timeout")
                try:
                    success, value = result.get(timeout=0.05)
                except Empty:
                    continue
                if not success:
                    raise value
                return value
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _read(process):
        data = process.stdout.readline(MAX_REPLY_BYTES + 1)
        if not data.endswith(b"\n") or len(data) > MAX_REPLY_BYTES:
            raise ValueError("Invalid Tracer worker response.")
        return json.loads(data)

    def load(self, checkpoint=lambda: None):
        if self.process is not None and self.process.poll() is None:
            return
        self.close()
        if not installed_runtime(self.root):
            raise unavailable()
        pack = self.root / KEY
        try:
            before = fingerprints(pack)
        except (OSError, EngineError):
            raise unavailable() from None
        source = Path(__file__).resolve().parent.parent
        python_flags = ["-I"] if sys.flags.isolated else ["-E", "-s"]
        try:
            runtime = runtime_folder(self.root)
            if runtime == self.root / RUNTIME_FOLDER:
                self.leases.append(acquire(self.root / ".locks/tracer-runtime", exclusive=False, checkpoint=checkpoint))
                if not installed_runtime(self.root):
                    raise unavailable()
            self.leases.append(acquire(self.root / ".locks/tracer-pack", exclusive=False, checkpoint=checkpoint))
            if fingerprints(pack) != before:
                raise unavailable()
            process = subprocess.Popen(
                [sys.executable, *python_flags, "-B", "-u", "-m", "veil_engine.tracer_runtime",
                 str(pack), str(os.getpid()), str(runtime)],
                cwd=source, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
            self.process = process
            if self._wait(lambda: self._read(process), checkpoint, STARTUP_SECONDS) != {"ready": True}:
                raise unavailable()
            if fingerprints(pack) != before:
                raise unavailable()
            if not ready(self.root):
                # The worker rehashed every artifact before sending its ready frame.
                write_receipt(pack, before)
        except (OSError, ValueError) as error:
            self.close()
            if isinstance(error, EngineError):
                raise
            raise unavailable() from None

    def __call__(self, text, checkpoint):
        self.load(checkpoint)
        process = self.process
        frame = json.dumps(text, ensure_ascii=False).encode("utf-8") + b"\n"

        def exchange():
            process.stdin.write(frame)
            process.stdin.flush()
            return self._read(process)

        try:
            return self._wait(exchange, checkpoint, 900)
        except (OSError, ValueError) as error:
            if isinstance(error, EngineError):
                raise
            raise EngineError("Advanced detection stopped before the scan finished. Switch to Standard and retry.",
                              "incomplete") from None


def load_detector(pack, runtime=None):
    sys.path.insert(0, str(runtime if runtime is not None else runtime_folder(pack.parent)))
    import torch
    import torch._dynamo
    import transformers

    if torch.__version__ != TORCH or transformers.__version__ != TRANSFORMERS:
        raise unavailable()
    torch.set_num_threads(3)

    source = pack / "modeling_pii_masking.py"
    code = source.read_bytes()
    for name, expected in ASSET["sha256"].items():
        if name == source.name:
            digest = hashlib.sha256(code).hexdigest()
        else:
            with (pack / name).open("rb") as artifact:
                digest = hashlib.file_digest(artifact, "sha256").hexdigest()
        if digest != expected:
            raise unavailable()

    module = types.ModuleType("veil_pinned_tracer")
    module.__file__ = str(source)
    sys.modules[module.__name__] = module
    exec(compile(code, module.__file__, "exec"), module.__dict__)
    config = json.loads((pack / "config.json").read_bytes())
    model_class = getattr(module, config["auto_map"]["AutoModel"].split(".")[-1])
    model = model_class.from_pretrained(str(pack), local_files_only=True,
                                       use_safetensors=True, dtype=torch.float32).eval()
    tokenizer = transformers.AutoTokenizer.from_pretrained(
        str(pack), local_files_only=True, trust_remote_code=False
    )

    def detect(text):
        encoded = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True,
                            verbose=False, truncation=False)
        ids, offsets = encoded["input_ids"], encoded["offset_mapping"]
        if not ids:
            return []
        with torch.inference_mode():
            total = None
            count = torch.zeros(len(ids), 1)
            # Limit peak per-window attention while retaining a global decode.
            window_size = 1536
            for start in range(0, len(ids), window_size - 256):
                window = torch.tensor([ids[start:start + window_size]])
                logits = model(input_ids=window, attention_mask=torch.ones_like(window)).logits[0].float()
                if len(logits) != window.shape[1] or not bool(torch.isfinite(logits).all()):
                    raise RuntimeError("Invalid Tracer logits.")
                if total is None:
                    total = torch.zeros(len(ids), logits.shape[1])
                total[start:start + len(logits)] += logits
                count[start:start + len(logits)] += 1
                if start + len(logits) >= len(ids):
                    break
            if not bool((count > 0).all()):
                raise RuntimeError("Incomplete Tracer windows.")
            spans = model.viterbi.decode(total.div_(count), offsets, text=text)
        return [(s.start, s.end, str(getattr(s, "label", getattr(s, "entity_type", "?")))) for s in spans]

    return detect


def serve(pack, runtime=None):
    from veil_engine.local_only import offline

    offline()
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                      HF_HUB_DISABLE_IMPLICIT_TOKEN="1", TOKENIZERS_PARALLELISM="false")
    stdout = sys.stdout
    with redirect_stdout(sys.stderr):
        detect = load_detector(pack, runtime)
        print('{"ready":true}', file=stdout, flush=True)
        while line := sys.stdin.buffer.readline(MAX_TEXT_BYTES * 6 + 4):
            if not line.endswith(b"\n"):
                raise ValueError("Invalid Tracer request.")
            text = json.loads(line)
            if not isinstance(text, str) or not 0 < len(text.encode("utf-8")) <= MAX_TEXT_BYTES:
                raise ValueError("Text exceeds the standard detection limit.")
            print(json.dumps(detect(text), ensure_ascii=True, allow_nan=False), file=stdout, flush=True)


def watch_windows_parent(parent):
    # Native cancellation can terminate the engine while Tracer is computing.
    # Windows does not terminate child processes automatically with the parent.
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x00100000, False, parent)
    if not handle:
        raise OSError("The Veil engine parent is unavailable.")

    def monitor():
        kernel.WaitForSingleObject(handle, 0xFFFFFFFF)
        kernel.CloseHandle(handle)
        os._exit(1)

    Thread(target=monitor, daemon=True).start()


if __name__ == "__main__":
    if sys.platform == "win32":
        watch_windows_parent(int(sys.argv[2]))
    serve(Path(sys.argv[1]), Path(sys.argv[3]) if len(sys.argv) > 3 else None)
