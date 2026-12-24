"""Private line-delimited IPC for the desktop. Only the download entry point has network access."""
from contextlib import ExitStack
import json
from functools import lru_cache
from importlib import import_module
import os
from pathlib import Path
import sys

from veil_engine.local_only import offline
from veil_engine.catalog import LANGUAGES
from veil_engine.components import Capability, EngineError, algorithms
from veil_engine.controller import Budget
from veil_engine.language_pack import KEY as TRACER_KEY, SIZES as TRACER_SIZES, SOURCE as TRACER_SOURCE, ready as tracer_ready
from veil_engine.preview_profiles import LocalDetector, review_business_numbers
from veil_engine.tracer_runtime import LANGUAGES as TRACER_LANGUAGES, RUNTIME_FOLDER, TracerWorker, installed_runtime
from veil_engine.default_recipe import ADVANCED_RECIPE, NAME, RECIPE, advanced_profile, profile_template, recommended_profile
from veil_engine.entity_taxonomy import CATEGORIES
from veil_engine.model_configuration import (can_reset_mapping, candidates_for, configure,
                                              describe_configuration, preview_mapping_reset, reset_mapping)
from veil_engine.model_import import install_local, read_json
from veil_engine.model_download import matches_file
from veil_engine.model_library import library_entries
from veil_engine.model_specs import boundary_package, ADAPTER_TASKS
from veil_engine.model_store import Store
from veil_engine.pipeline import CORE, CORE_NAME, run_detection
from veil_engine.profiles import DEFAULT_STEPS, Profiles, custom_categories, model_refs
from veil_engine.runtime import ModelSessions
from veil_engine.optional_runtime import status as optional_status

MAX_REQUEST = 5_000_000
MAX_RESPONSE = 16_000_000
PROTOCOL = 1


@lru_cache(maxsize=1)
def onnx_available():
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    try:
        for package in ("onnxruntime", "onnx", "tokenizers"):
            import_module(package)
        return True
    except (ImportError, OSError, RuntimeError):
        return False


def legacy_availability():
    from veil_engine.languages import ModelUnavailable, require_legacy_language

    result = {}
    for language in LANGUAGES:
        try:
            require_legacy_language(language)
            result[language] = True
        except ModelUnavailable:
            result[language] = False
    return result


def artifact_status(store, model):
    for name, expected in model["files"].items():
        try:
            with store.open_model_file(model["id"], name) as stream:
                if os.fstat(stream.fileno()).st_size != expected["size"]:
                    return "corrupt"
        except FileNotFoundError:
            return "missing_artifacts"
        except (EngineError, OSError):
            return "corrupt"
    return None


class Engine:
    def __init__(self, store, sessions=None, *, registry=None):
        self.store = store
        self.sessions = sessions if sessions is not None else ModelSessions()
        self.registry = algorithms() if registry is None else registry
        self.tracer = None
        if registry is None:
            self.tracer = TracerWorker(store.root)
            tracer = LocalDetector("accurate", self.tracer)
            tracer.source = TRACER_KEY
            tracer.ensure_available = self.tracer.load
            self.registry.register(TRACER_KEY, "PII-Tracer", tracer, Capability.DETECT,
                                   languages=TRACER_LANGUAGES)
        self.profiles = Profiles(store, self.registry, self.sessions)
        self.last_run = None
        self.runtime_cache = None

    def tracer_active(self, profile):
        return bool(self.tracer is not None and profile and
                    any(step["component"] == TRACER_KEY for step in profile["steps"]))

    def enforce_detection_latency(self, profile):
        return (not self.tracer_active(profile)
                or profile["budget"]["max_latency_ms"] < Budget().max_latency_ms)

    def activate_profile(self, profile_id):
        previous_id = self.profiles.active_id()
        previous = self.profiles.get(previous_id) if previous_id else None
        try:
            activated = self.profiles.activate(profile_id)
        except Exception:
            if self.tracer is not None and not self.tracer_active(previous):
                self.tracer.close()
            raise
        active = self.profiles.get(profile_id) if profile_id else None
        if self.tracer is not None and not self.tracer_active(active):
            self.tracer.close()
        return activated

    def recommended_downloads(self):
        if not onnx_available():
            raise EngineError("The standard detection runtime is unavailable.", "model_unavailable")
        _, entries = recommended_profile(list(library_entries(self.store.installed())), DEFAULT_STEPS)
        downloads = []
        for entry in entries:
            model_id = entry["installed_id"]
            if not model_id:
                downloads.append({"source": entry["source"], "size": entry["size"]})
                continue
            with self.store.model_lease(model_id):
                model = self.store.model(model_id)
                directory = self.store.models / model_id
                damaged = sum(expected["size"] for name, expected in model["files"].items()
                              if not matches_file(directory, name, expected, lambda: None))
            if damaged:
                downloads.append({"modelId": model_id, "size": damaged})
        return downloads

    def dispatch(self, request):
        match request["action"]:
            case "recommended_downloads":
                return self.recommended_downloads()
            case "prepare_standard_repair":
                active = self.profiles.active_id()
                if active:
                    profile = self.profiles.get(active)
                    if (profile.get("recipe") in (RECIPE, ADVANCED_RECIPE) and request["id"] in model_refs(profile)
                            and any(task.get("modelId") == request["id"] for task in self.recommended_downloads())):
                        self.activate_profile(None)
                return None
            case "status":
                from veil_engine.tracer_provision import runtime_option

                core = {"id": CORE.component, "name": CORE_NAME, "capabilities": [CORE.capability], "mandatory": True}
                active = self.profiles.active_id()
                profile = self.profiles.get(active) if active else None
                if (self.runtime_cache is None or
                        (not self.runtime_cache["installed"] and self.sessions.optional_python
                         and self.sessions.optional_python.is_file())):
                    self.runtime_cache = optional_status(self.sessions.optional_python, self.sessions.in_process_boundary)
                optional = self.runtime_cache
                models = []
                for model in self.store.installed():
                    visible = {key: value for key, value in model.items() if key != "adapter_candidates"}
                    configurable = any(spec["adapter"] in ADAPTER_TASKS for spec in candidates_for(model))
                    boundary = boundary_package(model)
                    missing_runtime = not optional["usable"] if boundary else configurable and not onnx_available()
                    artifacts = artifact_status(self.store, model)
                    adapters = any(spec["capability"] for spec in model["adapters"])
                    if missing_runtime and adapters:
                        execution = "runtime_unusable" if boundary and optional["installed"] else "missing_runtime"
                    else:
                        execution = "compatible" if adapters else "needs_configuration" if configurable else "incompatible"
                    models.append({**visible, "loaded": self.sessions.is_loaded(model),
                                   "configurable": configurable,
                                   "active": bool(profile and model["id"] in model_refs(profile)),
                                   "artifact_status": artifacts or "present",
                                   "adapter_available": adapters,
                                   "applicable_languages": sorted({language for spec in model["adapters"]
                                                                  for language in spec.get("languages", ())}),
                                   "execution_status": artifacts or execution,
                                   "runtime": "Optional GLiNER CPU runtime" if boundary else
                                   "ONNX CPU" if configurable else None})
                catalog = list(library_entries(models))
                profiles = self.profiles.listing()
                recommended, required = recommended_profile(catalog, DEFAULT_STEPS)
                saved = next((doc["id"] for doc in profiles
                              if {k: v for k, v in doc.items() if k != "id"} == recommended), None)
                pack_ready = tracer_ready(self.store.root)
                runtime_ready = installed_runtime(self.store.root)
                runtime_download = runtime_option()
                compatible = {model["id"] for model in models if model["execution_status"] == "compatible"}
                standard_artifacts = all(entry["installed_id"] in compatible for entry in required)
                return {"models": models, "catalog": catalog,
                        "profile_template": profile_template(DEFAULT_STEPS),
                        "tracer_pack": {"source": TRACER_SOURCE, "ready": pack_ready,
                                        "runtime_ready": runtime_ready,
                                        "size": sum(TRACER_SIZES.values()),
                                        "removable": any((self.store.root / name).is_dir()
                                                         for name in (TRACER_KEY, RUNTIME_FOLDER)),
                                        "active": self.tracer_active(profile),
                                        "runtime_download": runtime_download},
                        "recommended_profile": {**RECIPE, "name": NAME, "saved_id": saved, "models": required},
                        "advanced_profile": {
                            "available": bool(standard_artifacts and pack_ready and runtime_ready and runtime_download),
                            "active": bool(profile and profile.get("recipe") == ADVANCED_RECIPE),
                        },
                        "profiles": profiles, "active_profile": active,
                        "runtime_status": {"onnx": onnx_available(), "gliner": optional["usable"]},
                        "runtime_capabilities": {"onnx": {"usable": onnx_available()}, "gliner": optional,
                                                 "legacy": {"languages": legacy_availability()},
                                                 "worker_isolation": os.environ.get("VEIL_WORKER_ISOLATION", "python_audit")},
                        "stage_recovery": self.store.stage_recovery,
                        "custom_categories": sorted(custom_categories(profile, self.store)),
                        "algorithms": [core, *(item.describe() for item in self.registry.components.values())],
                        "last_run": self.last_run}
            case "diagnostics":
                from veil_engine.diagnostics import snapshot
                return snapshot(self, verify=request.get("verify") is True, smoke=request.get("smoke") is True)
            case "detection_policy":
                profile_id = self.profiles.active_id()
                profile = self.profiles.get(profile_id) if profile_id else None
                return {"wait_for_completion": not self.enforce_detection_latency(profile)}
            case "detect":
                profile_id = self.profiles.active_id()
                metrics = []
                self.last_run = {"profile_id": profile_id, "language": request.get("language", "en"),
                                 "complete": False, "status": "running",
                                 "metrics": metrics}
                try:
                    profile = self.profiles.get(profile_id) if profile_id else None
                    cancel = Path(request["cancel_path"]).exists if request.get("cancel_path") else lambda: False
                    def checkpoint():
                        if cancel():
                            raise EngineError("Detection was cancelled.", "cancelled")

                    with ExitStack() as leases:
                        if profile:
                            for model_id in sorted(model_refs(profile)):
                                leases.enter_context(self.store.model_lease(model_id, checkpoint=checkpoint))
                            profile = self.profiles.validate(profile)
                        result = run_detection(request["text"], request.get("entities"), request.get("language", "en"),
                                               request.get("rules"), request.get("options"),
                                               profile=profile, store=self.store, sessions=self.sessions,
                                               metrics=metrics, cancelled=cancel, registry=self.registry,
                                               structure=request.get("structure"),
                                               enforce_latency=self.enforce_detection_latency(profile))
                except EngineError as error:
                    self.last_run["status"] = error.code
                    raise
                if self.tracer_active(profile) and request.get("language", "en") == "en":
                    result["detections"] = review_business_numbers(request["text"], result["detections"])
                self.last_run.update(complete=True, status="complete")
                if "adjudication" in result:
                    self.last_run["adjudication"] = result["adjudication"]
                return result
            case "model_import":
                return install_local(self.store, request["path"])
            case "model_configuration":
                model_id = request["id"]
                model = self.store.model(model_id)
                return {"adapters": describe_configuration(model, self.store.label_approvals(exclude_model=model_id)),
                        "categories": sorted(CATEGORIES), "can_reset": can_reset_mapping(model)}
            case "model_configure":
                self.store.require_inactive(request["id"])
                self.sessions.unload(request["id"])
                updated = configure(self.store, request["id"], request.get("mappings"))
                return describe_configuration(updated, self.store.label_approvals(exclude_model=updated["id"]))
            case "model_label_reset_preview":
                return preview_mapping_reset(self.store, request["id"])
            case "model_label_reset":
                self.store.require_inactive(request["id"])
                self.sessions.unload(request["id"])
                reset_mapping(self.store, request["id"], request.get("reset_token"))
            case "model_load":
                self.sessions.load(self.store, request["id"])
            case "model_unload":
                self.store.model(request["id"])
                self.sessions.unload(request["id"])
            case "model_remove":
                model_id = request["id"]
                self.store.require_inactive(model_id)
                self.sessions.unload(model_id)
                self.store.remove(model_id)
            case "tracer_remove":
                from veil_engine.tracer_provision import remove_addon

                active = self.profiles.active_id()
                if active and self.tracer_active(self.profiles.get(active)):
                    raise EngineError("Switch to Standard detection before removing the optional add-on.")
                if self.tracer is not None:
                    self.tracer.close()
                return remove_addon(self.store)
            case "profile_save":
                return self.profiles.save(request["profile"], request.get("id"))
            case "profile_save_recommended" | "profile_activate_recommended" | "profile_activate_advanced":
                catalog = list(library_entries(self.store.installed()))
                if request["action"] == "profile_activate_advanced":
                    profile = advanced_profile(catalog, DEFAULT_STEPS)
                else:
                    profile, _ = recommended_profile(catalog, DEFAULT_STEPS)
                if profile is None:
                    raise EngineError("Install the verified models listed for Veil Default first.", "model_unavailable")
                existing = next((doc for doc in self.profiles.listing()
                                 if {k: v for k, v in doc.items() if k != "id"} == profile), None)
                saved = existing if existing is not None else self.profiles.save(profile)
                if request["action"] == "profile_save_recommended":
                    return saved
                return self.activate_profile(saved["id"])
            case "profile_activate":
                return self.activate_profile(request["id"])
            case "profile_delete":
                self.profiles.delete(request["id"])
            case "profile_export":
                return self.profiles.get(request["id"])
            case "profile_import":
                try:
                    path = Path(request["path"])
                    if path.is_symlink() or not path.is_file():
                        raise EngineError("Choose a local profile JSON file.")
                    with path.open("rb") as stream:
                        profile = read_json(stream)
                except OSError:
                    raise EngineError("Could not open the selected profile.") from None
                return self.profiles.save(profile)
            case _:
                raise EngineError("Unsupported local engine action.")


def respond(payload, request_id=None):
    if request_id is not None:
        payload = {**payload, "request_id": request_id, "protocol": PROTOCOL}
    frame = json.dumps(payload, allow_nan=False, ensure_ascii=True, separators=(",", ":"))
    if len(frame) >= MAX_RESPONSE:
        return respond({"error": "The local engine response exceeded the size limit.",
                        "code": "response_too_large"}, request_id)
    print(frame, flush=True)


def request_from_stdin():
    line = sys.stdin.buffer.readline(MAX_REQUEST + 1)
    if len(line) > MAX_REQUEST:
        raise EngineError("The local engine request exceeded the size limit.")
    if not line:
        return None
    if not line.endswith(b"\n"):
        raise EngineError("Incomplete local engine request.")
    request = json.loads(line)
    if not isinstance(request, dict):
        raise EngineError("Invalid local engine request.")
    return request


def serve(root, optional_python=None, *, in_process_boundary=True):
    offline()
    try:
        engine = Engine(Store(root), ModelSessions(
            optional_python=optional_python, in_process_boundary=in_process_boundary))
        with engine.store, engine.sessions, ExitStack() as workers:
            if engine.tracer is not None:
                workers.callback(engine.tracer.close)
            serve_requests(engine)
    except EngineError as error:
        respond({"error": str(error)})
        return
    except Exception:
        respond({"error": "Could not open the local model and profile library."})
        return
def serve_requests(engine):
    while True:
        try:
            request = request_from_stdin()
        except Exception:
            respond({"error": "Invalid local engine request."})
            return
        if request is None:
            return
        request_id = request.get("request_id")
        if request_id is not None and (type(request_id) is not int or not 1 <= request_id < 2**64):
            respond({"error": "Invalid local engine request.", "code": "invalid_request"})
            return
        try:
            if request.get("action") == "hello":
                result = {"protocol": PROTOCOL}
            else:
                result = engine.dispatch(request)
            respond({"result": result}, request_id)
        except EngineError as error:
            respond({"error": str(error), "code": error.code}, request_id)
        except (KeyError, TypeError):
            respond({"error": "Invalid local engine request.", "code": "invalid_request"}, request_id)
        except Exception:
            respond({"error": "The local engine could not complete the requested action.",
                     "code": "operation_failed"}, request_id)
        finally:
            del request


def download_job(root):
    from veil_engine.model_download import discard_download, download, repair
    from veil_engine.language_pack import SOURCE, install
    from veil_engine.tracer_provision import SOURCE as RUNTIME_SOURCE, install_runtime

    try:
        request = request_from_stdin()
        job_id = request.get("job_id")
        cancel = Path(request["cancel_path"]) if request.get("cancel_path") else None

        def checkpoint():
            if cancel is not None and cancel.exists():
                raise EngineError("The model download was paused.", "download_interrupted")

        def progress(received, total, file):
            respond({"progress": {"received": received, "total": total, "file": file}})

        with Store(root) as store:
            if request.get("discard") is True:
                discard_download(store, job_id)
                result = job_id
            else:
                if request.get("model_id") is not None:
                    model = repair(store, request["model_id"], request["authorized"], checkpoint, progress, job_id=job_id)
                elif request.get("source") == RUNTIME_SOURCE:
                    model = install_runtime(store, request["authorized"], checkpoint, progress, job_id=job_id)
                elif request.get("source") == SOURCE:
                    if not installed_runtime(store.root) and not (store.root / "preview77.enabled").is_file():
                        raise EngineError("The optional Tracer runtime is missing. Open Language profiles for setup.",
                                          "model_unavailable")
                    model = install(store, request["authorized"], checkpoint, progress, job_id=job_id)
                else:
                    model = download(store, request["source"], request["authorized"], checkpoint, progress, job_id=job_id)
                if job_id is not None:
                    discard_download(store, job_id)
                result = model["id"]
        respond({"result": result})
    except EngineError as error:
        respond({"error": str(error), "code": error.code})
    except OSError:
        respond({"error": "The model download could not write to local storage. Check free space and try again.",
                 "code": "download_interrupted"})
    except Exception:
        respond({"error": "The model download could not complete. Check the connection and local storage."})


if __name__ == "__main__":
    mode, root, *options = sys.argv[1:]
    if mode == "serve":
        serve(root, Path(options[0]) if options else None, in_process_boundary=not options)
    elif mode == "download":
        download_job(root)
    elif mode == "download_cleanup":
        offline()
        download_job(root)
    elif mode == "import":
        offline()
        try:
            data = sys.stdin.buffer.read(MAX_REQUEST + 1)
            if len(data) > MAX_REQUEST:
                raise EngineError("The local engine request exceeded the size limit.")
            request = json.loads(data)
            if request.get("action") not in {"model_import", "profile_import"}:
                raise EngineError("Unsupported local import action.")
            with Store(root) as store, ModelSessions() as sessions:
                respond({"result": Engine(store, sessions).dispatch(request)})
        except EngineError as error:
            respond({"error": str(error), "code": error.code})
        except Exception:
            respond({"error": "The local import could not complete."})
