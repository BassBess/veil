"""Development-only desktop worker for local detection previews."""
from contextlib import ExitStack
import importlib.util
import os
from pathlib import Path
import sys

from veil_engine.components import EngineError, algorithms
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.preview_profiles import register_profile, review_business_numbers
from veil_engine.runtime import ModelSessions
from veil_engine.service import Engine, serve_requests


from veil_engine.language_pack import KEY, SOURCE, ready
from veil_engine.preview_profiles import LocalDetector
from veil_engine.components import Capability
from veil_engine.controller import Budget


class PreviewEngine(Engine):
    def enforce_detection_latency(self, profile):
        if profile and any(s["component"] in {KEY, "veil-accurate-preview"} for s in profile["steps"]):
            # Preserve explicitly lowered limits on custom profiles.
            return profile["budget"]["max_latency_ms"] < Budget().max_latency_ms
        return True

    def dispatch(self, request):
        if request.get("action") == "status":
            info = super().dispatch(request)
            info["tracer_pack"] = {"source": SOURCE, "ready": ready(self.store.root)}
            return info
        if request.get("action") != "detect":
            return super().dispatch(request)
        active = self.profiles.active_id()
        steps = self.profiles.get(active)["steps"] if active else []
        preview = any(s["component"] in {"veil-fast-preview", "veil-accurate-preview"} for s in steps)
        pack = any(s["component"] == KEY for s in steps)
        if any(s["component"] == "veil-fast-preview" for s in steps) and len(request["text"]) > 512:
            raise EngineError("English Fast preview supports at most 512 characters. No scan completed.",
                              "unsupported_input")
        result = super().dispatch(request)
        if preview or (pack and request.get("language", "en") == "en"):
            result["detections"] = review_business_numbers(request["text"], result["detections"])
        return result


def serve(root):
    offline()
    if os.environ.get("VEIL_DEV_77") != "1" or not (root / "preview77.enabled").is_file():
        raise RuntimeError("Missing preview opt-in")
    path = Path(__file__).resolve().parents[3] / "research/phase76/verify.py"
    spec = importlib.util.spec_from_file_location("veil77_runtime", path)
    runtime = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runtime)
    registry = algorithms()
    with Store(root) as store, ModelSessions() as sessions, ExitStack() as workers:
        current = {}

        def detector(name):
            def predict(text, checkpoint):
                try:
                    if name not in current:
                        workers.close()
                        current.clear()
                        current[name], _ = workers.enter_context(runtime.running("tracer", root / KEY) if name == KEY else runtime.running(name))
                    checkpoint()
                    predictor = current[name]
                    try:
                        return predictor(text, checkpoint)
                    finally:
                        predictor.rows = None
                except Exception as error:
                    workers.close()
                    current.clear()
                    if isinstance(error, EngineError):
                        raise
                    raise EngineError("Preview worker failed. Verify local model files.",
                                      "model_unavailable") from None
            return predict

        for mode, name in (("fast", "cbx"), ("accurate", "tracer")):
            register_profile(registry, mode, detector(name))
        class Pack(LocalDetector):
            def ensure_available(self):
                if not ready(root):
                    raise EngineError("Install the shared Tracer package first.", "model_unavailable")
                self.predict("test", lambda: None)

        pack = Pack("accurate", detector(KEY))
        pack.source = KEY
        registry.register(KEY, "PII-Tracer language preview", pack, Capability.DETECT,
                          languages=("en", "fr", "es"), experimental=True)
        engine = PreviewEngine(store, sessions, registry=registry)
        serve_requests(engine)


if __name__ == "__main__":
    if sys.argv[1] != "serve":
        raise SystemExit(2)
    serve(Path(sys.argv[2]))
