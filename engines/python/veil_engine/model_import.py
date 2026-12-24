"""Bounded, data-only imports. Network access lives in model_download.py."""
from contextlib import contextmanager
import hashlib
import io
import json
import os
import stat
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from veil_engine.catalog import LANGUAGES
from veil_engine.components import EngineError
from veil_engine.model_specs import (MANIFEST, MAX_JSON, MODEL_SUFFIXES, adapter_metadata, adapter_spec,
                                     artifact_path, boundary_package, bounded_string, package_spec, tokenizer_files)
from veil_engine.model_paths import check_path, open_artifact
from veil_engine.model_store import BLOCK_SIZE, MAX_BUNDLE, artifact_size_limit
from veil_engine import semantic_specs

TOKENIZER_LIMITS = {"BPE": 64 * 1024**2, "Unigram": 64 * 1024**2,
                    "WordPiece": 32 * 1024**2, "WordLevel": 32 * 1024**2}
MAX_TOKENIZER = max(TOKENIZER_LIMITS.values())
LEGACY_TOKENIZER_LIMIT = min(TOKENIZER_LIMITS.values())


def read_json(stream, limit=MAX_JSON):
    def unique(pairs):
        values = dict(pairs)
        if len(pairs) != len(values):
            raise EngineError("JSON metadata contains duplicate keys.")
        return values

    try:
        payload = stream.read(limit + 1)
        if len(payload) > limit:
            raise EngineError("JSON metadata exceeds the size limit.")
        return json.loads(payload, object_pairs_hook=unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise EngineError("Could not read valid model metadata.") from None


@contextmanager
def open_local(root, name, *, managed=False):
    try:
        with open_artifact(root, Path(artifact_path(name)), managed=managed) as stream:
            yield stream
    except OSError:
        raise EngineError("A selected model file is missing or is not a safe regular file.") from None


def validate_tokenizer(data):
    try:
        config = read_json(io.BytesIO(data), MAX_TOKENIZER)
        model = config["model"]
        kind = model["type"]
        limit = TOKENIZER_LIMITS[kind]
    except (EngineError, KeyError, TypeError):
        raise EngineError("Use a supported Hugging Face JSON tokenizer.") from None
    if len(data) > limit:
        raise EngineError("The tokenizer exceeds the size limit for its format.")
    vocab = model.get("vocab")
    expected = list if kind == "Unigram" else dict
    if not isinstance(vocab, expected) or not 1 <= len(vocab) <= 1_000_000:
        raise EngineError("The tokenizer vocabulary is missing or exceeds the supported size.")
    if kind == "BPE":
        merges = model.get("merges")
        if not isinstance(merges, list) or len(merges) > 1_000_000:
            raise EngineError("The BPE merge table is missing or exceeds the supported size.")


def raw_metadata(name, version, license_name, directory, files, model_name, languages=()):
    result = {"name": bounded_string(name, "model name"), "version": version, "license": license_name,
              "adapters": []}
    if not model_name or model_name not in files or not model_name.endswith(".onnx") or "config.json" not in files:
        return result
    try:
        with open_local(directory, "config.json") as stream:
            config = read_json(stream)
        if not isinstance(config, dict):
            return result
        architectures = config.get("architectures")
        if (not isinstance(architectures, list) or not any(
                isinstance(value, str) and value.endswith("ForTokenClassification") for value in architectures)):
            return result
        labels = config.get("id2label")
        if not isinstance(labels, dict) or not 2 <= len(labels) <= 256:
            return result
        names = [labels[str(index)] for index in range(len(labels))]
        declared = config.get("language", languages)
        if isinstance(declared, str):
            declared = [declared]
        if not isinstance(declared, (list, tuple)):
            return result
        spec = {"adapter": "onnx-token-v1", "model": model_name, "tokenizer": "tokenizer.json",
                "labels": names, "languages": [lang for lang in LANGUAGES if lang in declared],
                "max_length": min(config.get("max_position_embeddings", 512), 512)}
        if (config.get("type_vocab_size") or 0) > 1:
            spec["inputs"] = {name: name for name in ("input_ids", "attention_mask", "token_type_ids")}
        # Validate the descriptor even when the optional tokenizer has yet to be restored.
        adapter_spec(spec, {*files, "tokenizer.json"}, allow_unresolved=True)
        result.update(adapter_metadata([spec], files))
    except (EngineError, KeyError, TypeError, ValueError):
        pass
    return result


def copy_artifacts(directory, paths, opener, checkpoint, progress, expected_hashes=None, sizes=None,
                   *, tokenizers=(), packaged=False, boundary=False, resume=None, pinned_sizes=False,
                   pinned_wheels=False):
    total_bytes = 0
    files = {}
    if not 1 <= len(paths) <= 32 or len({name.casefold() for name in paths}) != len(paths):
        raise EngineError("Choose 1–32 distinct model files.")
    reported_total = sum(sizes[name] for name in paths) if sizes and all(sizes.get(name) is not None for name in paths) else None
    if pinned_sizes and (reported_total is None or not expected_hashes or not all(expected_hashes.get(name) for name in paths)):
        raise EngineError("Pinned downloads require exact sizes and checksums.")
    total_limit = reported_total if pinned_sizes else semantic_specs.TOTAL if boundary else MAX_BUNDLE
    if reported_total is not None and reported_total > total_limit:
        raise EngineError("The model exceeds the installation size limit.")
    for name in paths:
        # Only the explicitly size- and hash-pinned Tracer pack may carry this file.
        if pinned_wheels:
            from packaging.utils import InvalidWheelFilename, parse_wheel_filename

            if not pinned_sizes or Path(name).name != name or "\\" in name or not name.isascii():
                raise EngineError("Runtime wheels require pinned sizes and checksums.")
            try:
                parse_wheel_filename(name)
            except InvalidWheelFilename:
                raise EngineError("The runtime wheel filename is invalid.") from None
        elif not (pinned_sizes and name == "modeling_pii_masking.py"):
            artifact_path(name)
        checkpoint()
        is_tokenizer = name == "tokenizer.json" or name in tokenizers
        if pinned_sizes:
            limit, limit_error = sizes[name], "A pinned model file exceeded its exact size."
        elif boundary:
            limit, limit_error = semantic_specs.SIZES[name], "A pinned GLiNER artifact exceeds its exact size."
        elif is_tokenizer:
            limit, limit_error = MAX_TOKENIZER, "The tokenizer exceeds the installation size limit."
        elif name.endswith(".json"):
            limit, limit_error = MAX_JSON, "Model JSON metadata exceeds the size limit."
        else:
            limit, limit_error = artifact_size_limit(name, packaged=packaged), "A model file exceeds the installation size limit."
        expected_size = sizes.get(name) if sizes else None
        if expected_size is not None:
            if expected_size <= 0:
                raise EngineError("A model file is empty.")
            if expected_size > limit:
                raise EngineError(limit_error)
        path = directory / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        expected_hash = expected_hashes.get(name) if expected_hashes else None
        size = 0
        digest = hashlib.sha256()
        if resume is not None and check_path(path, missing=True):
            with open_artifact(directory, Path(name), managed=True) as saved:
                size = os.fstat(saved.fileno()).st_size
                if expected_hash and expected_size is not None and 0 < size <= expected_size:
                    while block := saved.read(BLOCK_SIZE):
                        checkpoint()
                        digest.update(block)
            if (not expected_hash or expected_size is None or not 0 < size <= expected_size
                    or (size == expected_size and digest.hexdigest() != expected_hash)):
                path.unlink()
                size, digest = 0, hashlib.sha256()
            elif size == expected_size:
                with open_artifact(directory, Path(name), managed=True, append=True) as saved:
                    os.fsync(saved.fileno())
        if not size or size != expected_size:
            if size:
                progress(total_bytes + size, reported_total, name)
                source = resume(name, size, expected_size)
            else:
                source = unresumed(opener, name)
            with source as (stream, append):
                if size and not append:
                    path.unlink()
                    size, digest = 0, hashlib.sha256()
                target = (open_artifact(directory, Path(name), managed=True, append=True)
                          if append else path.open("xb"))
                with target as output:
                    while block := stream.read(BLOCK_SIZE):
                        checkpoint()
                        size += len(block)
                        if size > limit or (expected_size is not None and size > expected_size):
                            raise EngineError(limit_error if size > limit else "The download exceeded the expected file size.")
                        if total_bytes + size > total_limit:
                            raise EngineError("The model exceeds the installation size limit.")
                        output.write(block)
                        digest.update(block)
                        if resume is not None:
                            output.flush()
                        progress(total_bytes + size, reported_total, name)
                    output.flush()
                    os.fsync(output.fileno())
        sha = digest.hexdigest()
        if resume is not None and expected_size is not None and size < expected_size:
            raise EngineError("The download ended early. Resume when your connection is ready.", "download_interrupted")
        if (not size or (expected_size is not None and size != expected_size)
                or (expected_hash is not None and sha != expected_hash)):
            raise EngineError("A model file is empty, incomplete, or has an incorrect checksum.")
        if is_tokenizer and size > LEGACY_TOKENIZER_LIMIT:
            validate_tokenizer(path.read_bytes())
            checkpoint()
        total_bytes += size
        if total_bytes > total_limit:
            raise EngineError("The model exceeds the installation size limit.")
        progress(total_bytes, reported_total, name)
        files[name] = {"size": size, "sha256": sha}
    return files


@contextmanager
def unresumed(opener, name):
    with opener(name) as stream:
        yield stream, False


def install_local(store, path):
    path = Path(path)
    if path.is_symlink() or not path.exists():
        raise EngineError("Choose a local model file, directory, or Veil model package.")
    checkpoint = lambda: None
    progress = lambda *_: None
    try:
        with store.stage() as stage:
            directory = Path(stage)
            if path.is_file() and path.suffix.lower() == ".veilmodel":
                if path.stat().st_size > semantic_specs.TOTAL + MAX_JSON * 2:
                    raise EngineError("The Veil model archive exceeds the installation size limit.")
                with open_artifact(path.parent, Path(path.name)) as source, ZipFile(source) as archive:
                    entries = archive.infolist()
                    if not 2 <= len(entries) <= 33:
                        raise EngineError("A Veil package must contain a manifest and 1–32 files.")
                    seen = {}
                    for entry in entries:
                        name = artifact_path(entry.filename)
                        mode = stat.S_IFMT(entry.external_attr >> 16)
                        if (name.casefold() in seen or mode not in (0, stat.S_IFREG)
                                or entry.flag_bits & 1 or not 0 < entry.file_size):
                            raise EngineError("The Veil model archive contains an unsafe or duplicate entry.")
                        seen[name.casefold()] = entry
                    if MANIFEST not in archive.namelist():
                        raise EngineError("The Veil archive is missing its model manifest.")
                    with archive.open(MANIFEST) as stream:
                        metadata, hashes = package_spec(read_json(stream))
                    boundary = boundary_package(metadata)
                    if (not boundary and path.stat().st_size > MAX_BUNDLE + MAX_JSON * 2
                            or any(entry.file_size > artifact_size_limit(entry.filename, packaged=True, boundary=boundary)
                                   for entry in entries)):
                        raise EngineError("The Veil model archive exceeds the installation size limit.")
                    if set(archive.namelist()) != {*hashes, MANIFEST}:
                        raise EngineError("Veil package contents must match the manifest.")
                    files = copy_artifacts(directory, hashes, archive.open, checkpoint, progress,
                                           hashes, {entry.filename: entry.file_size for entry in entries},
                                           tokenizers=tokenizer_files(metadata), packaged=True, boundary=boundary)
            else:
                root = path if path.is_dir() else path.parent
                descriptor = path.name == MANIFEST and path.is_file() or path.is_dir() and (root / MANIFEST).exists()
                if descriptor:
                    with open_local(root, MANIFEST) as stream:
                        metadata, hashes = package_spec(read_json(stream))
                    files = copy_artifacts(directory, hashes, lambda name: open_local(root, name),
                                           checkpoint, progress, hashes, tokenizers=tokenizer_files(metadata),
                                           packaged=True, boundary=boundary_package(metadata))
                else:
                    if path.is_dir():
                        weights = sorted(filter(lambda name: (root / name).is_file(),
                                                ("model.onnx", "onnx/model.onnx")))
                        if not weights:
                            weights = sorted(item.name for item in root.iterdir()
                                             if item.is_file() and item.suffix.lower() in MODEL_SUFFIXES)
                        if not weights:
                            raise EngineError("Choose a directory containing model weights or a Veil manifest.")
                        if len(weights) > 1:
                            raise EngineError("Choose a model file or provide a Veil manifest to resolve multiple weights.")
                        model_name = weights[0]
                    elif path.is_file() and path.suffix.lower() in MODEL_SUFFIXES:
                        model_name = path.name
                    else:
                        raise EngineError("Choose ONNX, GGUF, SafeTensors, a model directory, or a .veilmodel package.")
                    sidecars = ["config.json", "tokenizer.json", "README.md", "LICENSE", "LICENSE.txt"]
                    names = [model_name, *(name for name in sidecars if (root / name).is_file())]
                    files = copy_artifacts(directory, names, lambda name: open_local(root, name), checkpoint, progress)
                    metadata = raw_metadata(path.stem, "Unspecified", "Unspecified", directory, files, model_name)
            return store.publish(directory, metadata, files, None, checkpoint)
    except (BadZipFile, OSError, RuntimeError, NotImplementedError):
        raise EngineError("The local model could not be imported. Check its files and available storage.") from None
