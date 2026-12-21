"""Allowlisted runtime diagnostics. No names, paths, rules or document data."""
from dataclasses import asdict
from importlib.metadata import PackageNotFoundError, version
import platform
import sys

from veil_engine.components import EngineError
from veil_engine.pipeline import run_detection
from veil_engine.profiles import DEFAULT_STEPS
from veil_engine.token_decoding import TokenDecoding

PACKAGES = ("numpy", "onnx", "onnxruntime", "tokenizers", "spacy", "stanza", "torch",
            "presidio-analyzer", "phonenumbers", "lxml", "pandas", "openpyxl", "python-docx",
            "pypdf", "WeasyPrint", "PyMuPDF", "en-core-web-sm", "fr-core-news-sm", "es-core-news-sm")
OUTCOMES = {"complete", "running", "cancelled", "timeout", "memory_budget", "invocation_budget",
            "incomplete", "model_unavailable", "invalid_model", "unsupported_input", "operation_failed"}


def versions():
    result = {}
    for package in PACKAGES:
        try:
            result[package] = version(package)
        except PackageNotFoundError:
            result[package] = None
    return result


def detector_probe():
    profile = {"name": "Fictional diagnostic", "legacy_nlp": False, "languages": ["en"],
               "budget": {}, "steps": [{"component": step.component, "capability": step.capability}
                                       for step in DEFAULT_STEPS]}
    source = "Fictional address morgan@example.org."
    result = run_detection(source, ["EMAIL_ADDRESS"], "en", profile=profile)
    match = any(item["entity_type"] == "EMAIL_ADDRESS" and source[item["start"]:item["end"]] == "morgan@example.org"
                for item in result["detections"])
    return "passed" if match else "failed"


def snapshot(engine, *, verify=False, smoke=False):
    status = engine.dispatch({"action": "status"})
    active = status["active_profile"]
    profile = next((entry for entry in status["profiles"] if entry["id"] == active), None)
    models = {entry["id"]: entry for entry in status["models"]}
    variants = {entry["installed_id"]: entry["id"] for entry in status["catalog"] if entry["installed_id"]}
    catalog = []
    for variant in status["catalog"]:
        model = models.get(variant["installed_id"])
        integrity = model["artifact_status"] if model else "missing"
        # Status size checks differ from a full digest check. Verify only
        # known, registered variants when specifically requested.
        if verify and model and integrity == "present":
            try:
                with engine.store.model_lease(model["id"]):
                    engine.store.verify_orphan(engine.store.models / model["id"], model["files"], lambda: None)
                integrity = "verified"
            except (EngineError, OSError):
                integrity = "verification_failed"
        catalog.append({"variant": variant["id"], "revision": variant["revision"],
                        "active": bool(model and model["active"]),
                        "loaded": bool(model and model["loaded"]),
                        "integrity": "size_checked" if integrity == "present" else integrity,
                        "execution": model["execution_status"] if model else "missing"})
    runtime = status["runtime_capabilities"]
    tools = {"onnx_cpu": runtime["onnx"]["usable"], "gliner": runtime["gliner"]["usable"],
             "legacy_languages": runtime["legacy"]["languages"],
             "tracer": status["tracer_pack"].get("runtime_ready"),
             "tracer_model": status["tracer_pack"]["ready"],
             "isolation": ("linux_namespaces" if runtime["worker_isolation"] == "linux_namespaces"
                           else "python_audit")}
    last = status["last_run"] or {}
    result = {"python": platform.python_version(), "python_arch": platform.machine(),
              "python_platform": sys.platform, "os_release": platform.release(),
              "packages": versions(), "runtime": tools,
              "profile": "default" if active and active == status["recommended_profile"]["saved_id"]
                         else "custom" if profile else "none",
              "fallback": "legacy_only_no_active_profile" if not profile else "none",
              "custom_model_count": sum(entry["active"] for key, entry in models.items() if key not in variants),
              "models": catalog,
              "last_detection": last.get("status") if last.get("status") in OUTCOMES else
                                "unknown" if last else "not_run"}
    if profile:
        steps = []
        for step in profile["steps"]:
            component = step["component"]
            item = {"capability": step["capability"]}
            if component.startswith("model:"):
                item["model"] = variants.get(component.removeprefix("model:"), "custom")
            if "max_candidates" in step:
                item["max_candidates"] = step["max_candidates"]
            if "decoder" in step:
                item["decoder"] = asdict(TokenDecoding.parse(step["decoder"]))
            steps.append(item)
        result["settings"] = {
            "languages": profile["languages"], "legacy_nlp": profile["legacy_nlp"],
            "budget": profile["budget"], "steps": steps,
        }
    if smoke:
        try:
            result["fictional_core_detection"] = detector_probe()
        except Exception:
            result["fictional_core_detection"] = "failed"
    return result
