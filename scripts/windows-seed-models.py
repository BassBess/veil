"""Verify the portable package and provision the standard Windows model store."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from uuid import UUID


class SetupError(Exception):
    pass


EXTRACT = "Extract the entire ZIP again to a short local folder, such as C:\\Veil."


def verify_runtime(prefix):
    try:
        manifest = json.loads((prefix / "runtime.json").read_text(encoding="utf-8"))
        for name, size in manifest.items():
            path = prefix / name
            if path.stat().st_size != size:
                raise OSError
    except (OSError, ValueError, TypeError):
        raise SetupError(f"VEIL-PACKAGE: Files are missing or incomplete. {EXTRACT}") from None

    native = prefix / "py" / "native"
    os.environ["WEASYPRINT_DLL_DIRECTORIES"] = str(native)
    os.environ["FONTCONFIG_FILE"] = "fonts.conf"
    os.environ["FONTCONFIG_PATH"] = str(native)
    try:
        import lxml.etree
        import tokenizers
        import weasyprint.text.ffi
        from veil_engine import contextual, learned_fusion
        from veil_engine.linear import load_linear
        from veil_engine.service import onnx_available
        for kind, classifier in (("contextual", contextual), ("fusion", learned_fusion)):
            load_linear(classifier.ARTIFACT, classifier.DIGEST, kind, classifier.FEATURES)
        if not onnx_available():
            raise ImportError
    except Exception:
        raise SetupError(f"VEIL-RUNTIME: The packaged engine could not start. {EXTRACT} Use Windows x64.") from None


def roaming_app_data():
    # Match Tauri's RoamingAppData Known Folder, including Windows redirection.
    from ctypes import wintypes
    folder_id = UUID("3eb685db-65f9-4cf6-a03a-e3ef65729f3d")
    guid = ctypes.create_string_buffer(folder_id.bytes_le)
    value = ctypes.c_wchar_p()
    get_folder = ctypes.windll.shell32.SHGetKnownFolderPath
    get_folder.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
    try:
        if get_folder(guid, 0, None, ctypes.byref(value)) or not value.value:
            raise OSError
        return Path(value.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(value, ctypes.c_void_p))


def pinned_metadata(entry):
    from veil_engine.model_specs import package_spec

    metadata, hashes = package_spec(entry["manifest"])
    revision = metadata["version"]
    repo = entry["repository"]
    metadata["source"] = {"repository": repo, "revision": revision, "kind": "package"}
    graph = entry["manifest"]["adapters"][0]["model"]
    receipt = f"verified:{repo.casefold()}@{revision}:{graph}"
    files = {name: {"size": entry["sizes"][name], "sha256": digest} for name, digest in hashes.items()}
    return metadata, files, receipt


def verify_bundle(prefix, key, files):
    from veil_engine.model_paths import open_artifact

    source = prefix / key
    try:
        for name, file in files.items():
            with open_artifact(source, Path(name)) as stream:
                if (os.fstat(stream.fileno()).st_size != file["size"]
                        or hashlib.file_digest(stream, "sha256").hexdigest() != file["sha256"]):
                    raise ValueError
    except (OSError, ValueError):
        raise SetupError(f"VEIL-MODELS: Bundled {key} is missing or damaged. {EXTRACT}") from None
    return source


def copy_pinned(source, stage, metadata, files):
    from veil_engine.model_import import copy_artifacts
    from veil_engine.model_paths import open_artifact
    from veil_engine.model_specs import tokenizer_files

    copy_artifacts(stage, files, lambda name: open_artifact(source, Path(name)), lambda: None, lambda *_: None,
                   {name: item["sha256"] for name, item in files.items()},
                   {name: item["size"] for name, item in files.items()},
                   tokenizers=tokenizer_files(metadata), packaged=True)


def restore_bytes(store, model_id, source, metadata, files):
    """Repair only pinned bytes, keeping model IDs, mappings and profile references."""
    from veil_engine.model_download import matches_file
    from veil_engine.model_paths import check_path
    from veil_engine.model_store import sync_directory

    target = store.models / model_id

    def damaged_files():
        if store.contains(model_id) and store.model(model_id)["files"] != files:
            raise SetupError("VEIL-CATALOG: A model record changed during setup. Close other Veil windows and retry.")
        if check_path(target, directory=True, missing=True):
            store.check_tree(target, files)
        return {name: item for name, item in files.items()
                if not matches_file(target, name, item, lambda: None)}

    with store.model_lease(model_id):
        if not damaged_files():
            return
    with store.model_lease(model_id, exclusive=True):
        damaged = damaged_files()
        if damaged:
            with store.stage() as directory:
                stage = Path(directory)
                copy_pinned(source, stage, metadata, damaged)
                for name in damaged:
                    destination = target / name
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(stage / name, destination)
                    parent = destination.parent
                    while parent != store.models:
                        sync_directory(parent)
                        parent = parent.parent


def provision(bundle, target):
    from veil_engine.default_recipe import MODELS, recommended_profile
    from veil_engine.model_library import VERIFIED_MODELS, library_entries
    from veil_engine.model_paths import check_path, lease
    from veil_engine.model_store import Store, model_identity
    from veil_engine.profiles import DEFAULT_STEPS
    from veil_engine.runtime import ModelSessions
    from veil_engine.service import Engine

    verified = []
    for key in MODELS:
        metadata, files, receipt = pinned_metadata(VERIFIED_MODELS[key])
        verified.append((verify_bundle(bundle, key, files), metadata, files, receipt))

    with (Store(target) as store, lease(store.locks / "windows-setup", exclusive=True, timeout=120),
          ModelSessions() as sessions):
        initialized = store.locks / "windows-initialized"
        first_setup = not check_path(initialized, missing=True)
        previous_models = store.installed()
        stock_ids = set()
        for source, metadata, files, receipt in verified:
            model_id = model_identity(metadata, files)
            stock_ids.add(model_id)
            existing = [item for item in store.installed()
                        if item["files"] == files and item["version"] == metadata["version"]
                        and item["license"].casefold() == metadata["license"].casefold()]
            if existing:
                for model in existing:
                    restore_bytes(store, model["id"], source, metadata, files)
                continue
            if (store.models / model_id).exists():
                restore_bytes(store, model_id, source, metadata, files)
            with store.stage() as directory:
                stage = Path(directory)
                if not (store.models / model_id).exists():
                    copy_pinned(source, stage, metadata, files)
                store.publish(stage, metadata, files, receipt, lambda: None)

        engine = Engine(store, sessions)
        recipe, _ = recommended_profile(list(library_entries(store.installed())), DEFAULT_STEPS)
        if recipe is None:
            print("Existing model mappings were kept. Review the verified variants in Settings to use Veil Default.")
            return
        activate = (first_setup and all(model["id"] in stock_ids for model in previous_models)
                    and not engine.profiles.listing())
        if activate:
            engine.profiles.save(recipe, activate_if_first=True)
        else:
            engine.dispatch({"action": "profile_save_recommended"})
        if first_setup:
            initialized.touch(mode=0o600, exist_ok=False)
        print("Veil's bundled models are ready.")


def main():
    prefix = Path(__file__).resolve().parent
    verify_runtime(prefix)
    from veil_engine.components import EngineError
    from veil_engine.local_only import offline
    from veil_engine.model_paths import check_path

    offline()
    app_id = (prefix / "app-id.txt").read_text(encoding="ascii").strip()
    target = roaming_app_data() / app_id / "privacy-engine"
    try:
        check_path(target.parent, directory=True, missing=True)
        provision(prefix / "m", target)
    except EngineError as error:
        if error.code == "model_busy":
            raise SetupError("VEIL-CATALOG-BUSY: Close other Veil windows, then launch again.") from None
        if error.code == "invalid_model_path":
            raise SetupError("VEIL-CATALOG-PATH: An existing catalog path could not be used. Keep the application data and contact support.") from None
        raise SetupError("VEIL-CATALOG: Model initialization failed. Keep the application data and contact support.") from None
    except sqlite3.Error:
        raise SetupError("VEIL-CATALOG: Windows could not open the model catalog. Keep the application data and contact support.") from None
    except OSError:
        raise SetupError("VEIL-STORAGE: Check available space and write access to your Windows user profile, then retry.") from None


if __name__ == "__main__":
    try:
        main()
    except SetupError as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
    except Exception:
        print("VEIL-SETUP: Setup could not finish. Keep the application data and contact support.", file=sys.stderr)
        sys.exit(1)
