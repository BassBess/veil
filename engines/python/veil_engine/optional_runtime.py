"""Private GLiNER adapter worker. The parent retains decoding and inference budgets."""
from contextlib import ExitStack
from dataclasses import replace
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
from time import monotonic

from veil_engine.components import EngineError
from veil_engine.model_specs import boundary_package
from veil_engine.semantic_runtime import BoundaryDecoder, HELP, WINDOW_CHARS, runtime_available
from veil_engine.semantic_specs import ADAPTER, SCHEMA

PROTOCOL = 1
MAX_REQUEST = 8192
STARTUP_SECONDS = 45
MAX_RESPONSE = 2 * 1024**2
BOOTSTRAP = """
import importlib.util
import runpy
import sys

source = sys.argv.pop(1)
spec = importlib.util.spec_from_file_location(
    "veil_engine", source + "/__init__.py", submodule_search_locations=[source]
)
engine = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = engine
spec.loader.exec_module(engine)
runpy.run_module("veil_engine.optional_runtime", run_name="__main__")
"""


def interpreter(path):
    return (sys.platform == "linux" and path is not None and path.is_absolute() and path.is_file()
            and os.access(path, os.X_OK))


class BoundaryProxy(BoundaryDecoder):
    def __init__(self, python, root=None, model_id=None, generation=None):
        self.python = python
        self.root = root
        self.model_id = model_id
        self.generation = generation
        self.child = None
        self.sequence = 0

    @staticmethod
    def failure():
        return EngineError("The optional GLiNER worker stopped or returned an invalid response. Retry detection.",
                           "optional_worker_failed")

    def start(self):
        if not interpreter(self.python):
            raise EngineError(HELP, "model_unavailable")
        package_root = str(Path(__file__).resolve().parent)
        # These are install-provided Nix library/font paths, rather than Python or shell search paths.
        env = {key: os.environ[key] for key in ("LD_LIBRARY_PATH", "FONTCONFIG_FILE") if key in os.environ}
        env.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", TRANSFORMERS_OFFLINE="1",
                   TOKENIZERS_PARALLELISM="false", OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1",
                   HOME="/nonexistent", XDG_CACHE_HOME="/nonexistent")
        args = [str(self.python), "-I", "-B", "-X", "utf8", "-c", BOOTSTRAP, package_root]
        if self.root is not None:
            args += [str(self.root), self.model_id, str(self.generation)]
        bwrap = os.environ.get("VEIL_WORKER_BWRAP")
        if bwrap:
            prefix = str(Path(sys.prefix).parents[2])
            wrapper = [bwrap, "--die-with-parent", "--unshare-pid", "--unshare-net",
                       "--unshare-ipc", "--cap-drop", "ALL", "--ro-bind", "/nix/store", "/nix/store",
                       "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--ro-bind", prefix, prefix]
            if self.root is not None:
                wrapper += ["--ro-bind", str(self.root), str(self.root)]
            args = wrapper + ["--chdir", package_root, "--", *args]
        try:
            self.child = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, close_fds=True,
                                          start_new_session=True, env=env, cwd=package_root)
            self.sequence = 0
            for pipe in (self.child.stdin, self.child.stdout):
                os.set_blocking(pipe.fileno(), False)
        except OSError:
            self.close()
            raise EngineError(HELP, "model_unavailable") from None

    def healthy(self):
        return self.child is not None and self.child.poll() is None

    def close(self):
        child, self.child = self.child, None
        if child is None:
            return
        if child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        child.stdin.close()
        child.stdout.close()
        try:
            child.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            pass

    def exchange(self, action, checkpoint, seconds, **payload):
        assert self.child is not None
        self.sequence += 1
        request = {"protocol": PROTOCOL, "request_id": self.sequence, "action": action, **payload}
        data = json.dumps(request, ensure_ascii=True, allow_nan=False).encode() + b"\n"
        if len(data) > MAX_REQUEST:
            raise self.failure()
        deadline = monotonic() + seconds
        response = bytearray()

        def ready(selector):
            while True:
                checkpoint()
                left = deadline - monotonic()
                if left <= 0:
                    raise EngineError("The optional GLiNER worker timed out. Retry detection.", "timeout")
                if selector.select(min(left, .025)):
                    return

        try:
            with selectors.DefaultSelector() as selector:
                selector.register(self.child.stdin, selectors.EVENT_WRITE)
                while data:
                    ready(selector)
                    data = data[os.write(self.child.stdin.fileno(), data):]
                selector.unregister(self.child.stdin)
                selector.register(self.child.stdout, selectors.EVENT_READ)
                while True:
                    ready(selector)
                    part = os.read(self.child.stdout.fileno(), min(65536, MAX_RESPONSE + 1 - len(response)))
                    response.extend(part)
                    if not part or len(response) > MAX_RESPONSE:
                        raise self.failure()
                    if b"\n" in part:
                        if response.count(b"\n") != 1 or not response.endswith(b"\n"):
                            raise self.failure()
                        break
            reply = json.loads(response)
            if (type(reply) is not dict or reply.get("protocol") != PROTOCOL
                    or type(reply.get("request_id")) is not int or reply["request_id"] != self.sequence):
                raise self.failure()
            if reply.get("code") == "model_unavailable":
                raise EngineError(HELP, "model_unavailable")
            if reply.get("code") == "invalid_model":
                raise EngineError("The optional GLiNER model failed validation. Check its artifacts.", "invalid_model")
            if reply.get("code") == "incomplete":
                raise EngineError("The optional GLiNER model could not complete this window.", "incomplete")
            if set(reply) != {"protocol", "request_id", "result"}:
                raise self.failure()
            return reply["result"]
        except (OSError, ValueError) as error:
            self.close()
            if isinstance(error, EngineError):
                raise
            raise self.failure() from None
        except BaseException:
            self.close()
            raise

    def hello(self, checkpoint):
        self.start()
        if self.exchange("hello", checkpoint, STARTUP_SECONDS) != {"adapter": ADAPTER}:
            self.close()
            raise self.failure()

    def load(self, checkpoint):
        if self.healthy():
            return
        self.close()
        self.hello(checkpoint)
        if self.exchange("load", checkpoint, 90) is not True:
            self.close()
            raise self.failure()

    def detect(self, request, decoding=None):
        if request.check_worker_memory is None:
            return super().detect(request, decoding)

        def checkpoint():
            request.checkpoint()
            if self.child is not None:
                # Count the interpreter inside bubblewrap as well as the wrappers.
                request.check_worker_memory(tree_rss(self.child.pid))

        return super().detect(replace(request, checkpoint=checkpoint), decoding)

    def extract_checked(self, window, schema, checkpoint):
        self.load(checkpoint)
        result = self.exchange("extract", checkpoint, 40, window=window, categories=list(schema))
        if not isinstance(result, dict):
            self.close()
            raise self.failure()
        return result


def tree_rss(pid):
    pending = [pid]
    total = 0
    for _ in range(32):
        if not pending:
            return total
        current = pending.pop()
        proc = Path(f"/proc/{current}")
        try:
            for line in (proc / "status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    total += int(line.split()[1]) * 1024
                    break
            pending.extend(int(item) for item in (proc / f"task/{current}/children").read_text().split())
        except FileNotFoundError:
            continue
    raise EngineError("The optional worker exceeded its process limit.", "memory_budget")


def status(python, in_process):
    if python is None:
        usable = in_process and runtime_available()
        return {"installed": usable, "usable": usable, "mode": "development" if usable else "unavailable"}
    installed = interpreter(python)
    if not installed:
        return {"installed": False, "usable": False, "mode": "isolated"}
    worker = BoundaryProxy(python)
    try:
        worker.hello(lambda: None)
        usable = True
    except EngineError:
        usable = False
    finally:
        worker.close()
    return {"installed": True, "usable": usable, "mode": "isolated"}


def serve(args):
    from veil_engine.local_only import offline
    from veil_engine.model_store import Store
    from veil_engine.runtime import ModelSessions
    import resource

    offline()
    for kind, bound in ((resource.RLIMIT_AS, 9 * 1024**3), (resource.RLIMIT_CORE, 0)):
        soft, hard = resource.getrlimit(kind)
        limit = min(value for value in (bound, soft, hard) if value != resource.RLIM_INFINITY)
        resource.setrlimit(kind, (limit, hard))
    adapter = None
    sequence = 0
    with ExitStack() as ownership:
        while line := sys.stdin.buffer.readline(MAX_REQUEST + 1):
            if len(line) > MAX_REQUEST or not line.endswith(b"\n"):
                return
            try:
                request = json.loads(line)
                sequence += 1
                if (type(request) is not dict or request.get("protocol") != PROTOCOL
                        or type(request.get("request_id")) is not int or request["request_id"] != sequence):
                    return
                action = request.get("action")
                if action == "hello" and sequence == 1:
                    if not runtime_available():
                        raise EngineError(HELP, "model_unavailable")
                    result = {"adapter": ADAPTER}
                elif action == "load" and sequence == 2 and len(args) == 3:
                    root, model_id, generation = args
                    store = ownership.enter_context(Store(root, readonly=True))
                    ownership.enter_context(store.model_lease(model_id))
                    model = store.model(model_id)
                    if str(model.get("generation", 0)) != generation or not boundary_package(model):
                        raise EngineError("The GLiNER generation changed.", "invalid_model")
                    adapter = ModelSessions().load_boundary(store, model)
                    result = True
                elif action == "extract" and adapter is not None:
                    window, categories = request.get("window"), request.get("categories")
                    if (type(window) is not str or not 0 < len(window) <= WINDOW_CHARS
                            or type(categories) is not list or not 0 < len(categories) <= len(SCHEMA)
                            or not all(type(key) is str and key in SCHEMA for key in categories)):
                        return
                    result = adapter.extract(window, {key: SCHEMA[key] for key in categories})
                else:
                    return
                frame = {"result": result}
            except EngineError as error:
                frame = {"code": error.code}
            except Exception:
                frame = {"code": "optional_worker_failed"}
            frame.update(protocol=PROTOCOL, request_id=sequence)
            output = json.dumps(frame, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
            if len(output) + 1 > MAX_RESPONSE:
                return
            print(output, flush=True)


if __name__ == "__main__":
    serve(sys.argv[1:])
