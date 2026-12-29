"""Allowlisted runtime diagnostics. No names, paths, rules or document data."""
from dataclasses import asdict
from importlib.metadata import PackageNotFoundError, version
import platform
import re
import sys

from veil_engine import language_pack
from veil_engine.catalog import LANGUAGES
from veil_engine.components import Capability, EngineError, algorithms
from veil_engine.controller import Budget
from veil_engine.model_paths import lease
from veil_engine.pipeline import CORE, RECONCILE, run_detection
from veil_engine.profiles import DEFAULT_STEPS
from veil_engine.token_decoding import TokenDecoding

PACKAGES = ("numpy", "onnx", "onnxruntime", "tokenizers", "spacy", "stanza", "torch",
            "presidio-analyzer", "phonenumbers", "lxml", "pandas", "openpyxl", "python-docx",
            "pypdf", "WeasyPrint", "PyMuPDF", "pymupdf-lite", "en-core-web-sm", "fr-core-news-sm", "es-core-news-sm")
OUTCOMES = {"complete", "running", "cancelled", "timeout", "memory_budget", "invocation_budget",
            "incomplete", "model_unavailable", "invalid_model", "unsupported_input", "operation_failed"}


# Derive the allowlist from a clean factory, never the mutable engine registry.
BUILTINS = frozenset(algorithms().components) | {
    CORE.component, RECONCILE.component, language_pack.KEY, "veil-fast-preview", "veil-accurate-preview",
}
PROVIDERS = {"CPUExecutionProvider", "CUDAExecutionProvider", "DmlExecutionProvider",
             "CoreMLExecutionProvider", "AzureExecutionProvider", "OpenVINOExecutionProvider",
             "TensorrtExecutionProvider", "ROCMExecutionProvider", "QNNExecutionProvider"}


def component_identity(step, variants):
    component = step["component"]
    capability = step["capability"]
    item = {"capability": capability if capability in set(Capability) else "unknown",
            "component": component if component in BUILTINS else "custom"}
    if component.startswith("model:"):
        item["component"] = "model"
        item["model"] = variants.get(component.removeprefix("model:"), "custom")
    return item


def providers():
    try:
        import onnxruntime
        return sorted(PROVIDERS.intersection(onnxruntime.get_available_providers()))
    except (ImportError, OSError, RuntimeError, AttributeError):
        return []


def tracer_integrity(engine, ready, verify):
    if not verify:
        return "receipt_checked" if ready else "missing_or_unverified"
    try:
        directory = engine.store.root / language_pack.KEY
        with lease(engine.store.locks / "tracer-pack", exclusive=False):
            if not directory.exists():
                return "missing"
            valid = language_pack.verify_existing(directory, lambda: None)
            return "verified" if valid else "verification_failed"
    except (EngineError, OSError):
        return "verification_failed"


def versions():
    result = {}
    for package in PACKAGES:
        try:
            # Omit local build metadata, which may contain a machine name.
            release = version(package).split("+", 1)[0]
            result[package] = release if re.fullmatch(r"[0-9]+(?:[.][0-9]+)*(?:(?:[.]?dev|[.]?post|rc|a|b)[0-9]+)?", release) else "unknown"
        except PackageNotFoundError:
            result[package] = None
    return result


def pdf_probe():
    """No user file, path, exception message, or locally supplied version suffix."""
    try:
        import pymupdf
        release = str(pymupdf.VersionBind).split("+", 1)[0]
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", release):
            release = "unknown"
        with pymupdf.open() as source:
            source.new_page().insert_text((40, 60), "Fictional")
            with pymupdf.open(stream=source.tobytes(), filetype="pdf") as check:
                if check[0].get_text().strip() != "Fictional":
                    return {"status": "failed"}
        return {"status": "passed", "binding": release}
    except ImportError:
        return {"status": "unavailable"}
    except Exception:
        return {"status": "failed"}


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
    available = providers() if runtime["onnx"]["usable"] else []
    tools = {"onnx_cpu": "CPUExecutionProvider" in available, "onnx_providers": available,
             "gliner": runtime["gliner"]["usable"],
             "tracer_revision": language_pack.ASSET["revision"],
             "tracer_integrity": tracer_integrity(engine, status["tracer_pack"]["ready"], verify),
             "legacy_languages": runtime["legacy"]["languages"],
             "tracer": status["tracer_pack"].get("runtime_ready"),
             "tracer_model": status["tracer_pack"]["ready"],
             "isolation": ("linux_namespaces" if runtime["worker_isolation"] == "linux_namespaces"
                           else "python_audit")}
    last = status["last_run"] or {}
    result = {"python": platform.python_version(), "python_arch": platform.machine(),
              "python_platform": sys.platform, "os_release": platform.release(),
              "packages": versions(), "runtime": tools,
              "profile": "advanced" if status.get("advanced_profile", {}).get("active") else
                         "default" if active and active == status["recommended_profile"]["saved_id"]
                         else "custom" if profile else "none",
              "fallback": "legacy_only_no_active_profile" if not profile else "none",
              "custom_model_count": sum(entry["active"] for key, entry in models.items() if key not in variants),
              "models": catalog,
              "last_detection": last.get("status") if last.get("status") in OUTCOMES else
                                "unknown" if last else "not_run"}
    result["core"] = CORE.component
    if last:
        result["last_language"] = last.get("language") if last.get("language") in LANGUAGES else None
        decisions = {"run", "declined", "failed", "skipped_language", "skipped_categories"}
        result["last_components"] = [
            {**component_identity(metric, variants),
             "decision": metric["decision"] if metric["decision"] in decisions else "unknown",
             "model_called": metric["model_calls"] > 0}
            for metric in last.get("metrics", ())
        ]
    if profile:
        steps = []
        for step in profile["steps"]:
            item = component_identity(step, variants)
            if type(step.get("max_candidates")) is int:
                item["max_candidates"] = step["max_candidates"]
            if "decoder" in step:
                item["decoder"] = asdict(TokenDecoding.parse(step["decoder"]))
            steps.append(item)
        result["settings"] = {
            "languages": [key for key in profile["languages"] if key in LANGUAGES],
            "legacy_nlp": profile["legacy_nlp"] is True,
            "budget": asdict(Budget.parse(profile["budget"])), "steps": steps,
        }
    else:
        result["settings"] = {
            "languages": list(LANGUAGES), "legacy_nlp": True, "budget": asdict(Budget()),
            "steps": [{"component": step.component, "capability": step.capability} for step in DEFAULT_STEPS],
        }
    if smoke:
        result["pdf_binding_probe"] = pdf_probe()
        try:
            result["fictional_core_detection"] = detector_probe()
        except Exception:
            result["fictional_core_detection"] = "failed"
    return result
