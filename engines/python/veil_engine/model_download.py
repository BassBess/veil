"""Explicit, anonymous downloads of model data. This module receives no documents."""
from contextlib import contextmanager
from http.client import IncompleteRead, RemoteDisconnected
from pathlib import Path
import hashlib
import re
from shutil import disk_usage, rmtree
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from veil_engine.components import EngineError
from veil_engine.model_import import MAX_TOKENIZER, copy_artifacts, open_local, raw_metadata, read_json
from veil_engine.model_configuration import resolved_metadata
from veil_engine.model_library import VERIFIED_MODELS, matching_model, pinned_variant
from veil_engine.model_paths import check_path, lease, open_artifact
from veil_engine.model_store import MAX_BUNDLE, STAGE_NAME
from veil_engine.model_specs import (HASH, MANIFEST, MODEL_SUFFIXES, artifact_path, boundary_package,
                                     bounded_string, package_spec, tokenizer_files)
from veil_engine import semantic_specs

REPO_SEGMENT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}")
REVISION = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")
COMMIT = re.compile(r"[a-f0-9]{40}")
HUB_HOST = "huggingface.co"
# First-party HTTPS download endpoints from the Hub's documentation and meta.json.
# Keep this list local and exact: the published firewall list also covers uploads.
ARTIFACT_HOSTS = frozenset({
    "cdn-lfs.huggingface.co",
    "cdn-lfs.hf.co",
    "cdn-lfs-us-1.hf.co",
    "cdn-lfs-eu-1.hf.co",
    "cas-bridge.xethub.hf.co",
    "transfer.xethub.hf.co",
    "transfer.xethub-eu.hf.co",
    "aws.cdn.hf.co",
    "us.aws.cdn.hf.co",
    "us-east-1.aws.cdn.hf.co",
    "us-west-2.aws.cdn.hf.co",
    "eu-west-3.aws.cdn.hf.co",
    "ap-southeast-1.aws.cdn.hf.co",
    "us.gcp.cdn.hf.co",
    "us-east1.us.gcp.cdn.hf.co",
    "us-central1.us.gcp.cdn.hf.co",
    "us-west4.us.gcp.cdn.hf.co",
    "europe-west4.us.gcp.cdn.hf.co",
    "asia-southeast1.us.gcp.cdn.hf.co",
})


def parse_source(source):
    if not isinstance(source, str) or len(source) > 640 or not source.isascii():
        raise EngineError("Enter a Hugging Face repository ID or URL.")
    value = source.strip()
    revision, selected = "main", None
    if "://" in value:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or parsed.netloc.lower() != HUB_HOST
                or parsed.query not in ("", "download=true") or parsed.fragment):
            raise EngineError("Use an HTTPS huggingface.co model URL.")
        parts = parsed.path.strip("/").split("/")
        if len(parts) >= 4 and parts[2] in ("tree", "resolve", "blob"):
            mode, revision = parts[2:4]
            if mode != "tree" and len(parts) > 4:
                selected = artifact_path("/".join(parts[4:]))
                if Path(selected).suffix.lower() not in MODEL_SUFFIXES:
                    raise EngineError("Choose a model weight file or the repository URL.")
            elif mode != "tree" or len(parts) != 4:
                raise EngineError("Choose a repository, revision, or model weight URL.")
            parts = parts[:2]
    else:
        parts = value.split("/")
    if (len(parts) not in (1, 2) or not all(REPO_SEGMENT.fullmatch(p) for p in parts)
            or not REVISION.fullmatch(revision)):
        raise EngineError("Enter a valid Hugging Face repository ID and revision.")
    return "/".join(parts), revision, selected


class ModelRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        target = urlsplit(newurl)
        host = target.hostname
        if (target.scheme != "https" or (host != HUB_HOST and host not in ARTIFACT_HOSTS)
                or target.netloc.lower() not in (host, f"{host}:443")):
            raise EngineError("Hugging Face returned an unsupported download destination.")
        return super().redirect_request(request, fp, code, message, headers, newurl)


class Hub:
    def __init__(self):
        self.opener = build_opener(ProxyHandler({}), ModelRedirects())

    @contextmanager
    def open(self, path, *, offset=0):
        try:
            headers = {"User-Agent": "Veil Model Library", "Accept-Encoding": "identity"}
            if offset:
                headers["Range"] = f"bytes={offset}-"
            request = Request(f"https://{HUB_HOST}{path}", headers=headers)
            with self.opener.open(request, timeout=15) as response:
                yield response
        except HTTPError as error:
            if error.code in (401, 403, 404):
                raise EngineError("The public Hugging Face repository or model file is unavailable.") from None
            if error.code in (408, 429) or 500 <= error.code < 600:
                raise EngineError(f"Hugging Face returned HTTP {error.code}. Resume the download later.",
                                  "download_interrupted") from None
            raise EngineError(f"Hugging Face returned HTTP {error.code}. Try again later.") from None
        except (URLError, TimeoutError, IncompleteRead, RemoteDisconnected, ConnectionError):
            raise EngineError("The model download was interrupted. Check your connection and resume when ready.",
                              "download_interrupted") from None


def transfer_directory(store, job_id):
    if not isinstance(job_id, str) or not STAGE_NAME.fullmatch(job_id):
        raise EngineError("Invalid model download identifier.")
    directory = store.root / ".downloads"
    directory.mkdir(mode=0o700, exist_ok=True)
    check_path(directory, directory=True)
    return directory / job_id


def discard_download(store, job_id):
    stage = transfer_directory(store, job_id)
    with lease(store.locks / f"download-{job_id}", exclusive=True):
        if check_path(stage, directory=True, missing=True):
            store.check_tree(stage)
            rmtree(stage)


@contextmanager
def transfer_stage(store, job_id, source_key):
    if job_id is None:
        with store.stage() as stage:
            yield Path(stage)
        return
    stage = transfer_directory(store, job_id)
    with lease(store.locks / f"download-{job_id}", exclusive=True):
        identity = hashlib.sha256(source_key.encode()).hexdigest().encode()
        key = stage / "revision"
        if check_path(stage, directory=True, missing=True):
            store.check_tree(stage)
            matches = False
            if check_path(key, missing=True):
                with open_artifact(stage, Path("revision"), managed=True) as stream:
                    matches = stream.read(65) == identity
            if not matches:
                rmtree(stage)
        stage.mkdir(mode=0o700, exist_ok=True)
        if not check_path(key, missing=True):
            with key.open("xb") as stream:
                stream.write(identity)
        payload = stage / "payload"
        payload.mkdir(mode=0o700, exist_ok=True)
        check_path(payload, directory=True)
        yield payload


def open_artifacts(hub, repo, revision):
    def open_file(name):
        return hub.open(f"/{repo}/resolve/{revision}/{quote(name, safe='/')}")

    @contextmanager
    def resume_file(name, offset, size):
        with hub.open(f"/{repo}/resolve/{revision}/{quote(name, safe='/')}", offset=offset) as stream:
            if stream.status == 200:
                yield stream, False
            elif stream.status == 206 and stream.headers.get("Content-Range") == f"bytes {offset}-{size - 1}/{size}":
                yield stream, True
            else:
                raise EngineError("The download server returned an invalid byte range. Start the download again.")

    return open_file, resume_file


def download(store, source, authorized, checkpoint, progress, hub=None, *, job_id=None):
    if authorized is not True:
        raise EngineError("Authorize the model download first.")
    try:
        repo, revision, selected = parse_source(source)
    except ValueError as error:
        if isinstance(error, EngineError):
            raise
        raise EngineError("Enter a valid Hugging Face URL.") from None
    hub = hub if hub is not None else Hub()
    checkpoint()
    pinned = pinned_variant(repo, revision, selected)
    if pinned and (installed := matching_model(pinned, store.installed())) is not None:
        model_id = installed["id"]
        with store.model_lease(model_id, checkpoint=checkpoint):
            if store.contains(model_id):
                current = store.model(model_id)
                if matching_model(pinned, [current]) is not None:
                    store.verify_orphan(store.models / model_id, current["files"], checkpoint)
                    return current
    progress(0, None, "Resolving revision")
    with hub.open(f"/api/models/{repo}/revision/{quote(revision)}?blobs=true") as stream:
        info = read_json(stream)
    commit = info.get("sha") if isinstance(info, dict) else None
    if (not isinstance(commit, str) or not COMMIT.fullmatch(commit)
            or (COMMIT.fullmatch(revision) and commit != revision)):
        raise EngineError("Hugging Face did not provide a valid model revision.")
    source_key = f"{repo.casefold()}@{commit}:{selected or ''}"
    if pinned:
        source_key = "verified:" + source_key
    checkpoint()
    cached = store.receipt(source_key)
    if cached:
        if pinned:
            raise EngineError("The verified variant has local mapping changes. Review its installed label settings.")
        model_id = cached["id"]
        with store.model_lease(model_id, checkpoint=checkpoint):
            current = store.receipt(source_key)
            if current and current["id"] == model_id:
                store.verify_orphan(store.models / model_id, current["files"], checkpoint)
                return current

    open_file, resume_file = open_artifacts(hub, repo, commit)
    entries = hub_entries(info)
    sizes = {name: item.get("size") if type(item.get("size")) is int else None
             for name, item in entries.items()}
    card = info.get("cardData")
    card = card if isinstance(card, dict) else {}
    compatibility_note = None
    with transfer_stage(store, job_id, source_key) as directory:
        if pinned:
            metadata, hashes = package_spec(pinned["manifest"])
            names = list(hashes)
            if (card.get("license") != metadata["license"]
                    or any(sizes.get(name) != pinned["sizes"][name] for name in names)):
                raise EngineError("The pinned model metadata no longer matches the verified variant.")
        elif MANIFEST in sizes and selected is None:
            with open_file(MANIFEST) as stream:
                metadata, hashes = package_spec(read_json(stream))
            if not hashes.keys() <= sizes.keys():
                raise EngineError("The Hugging Face model package is incomplete.")
            names = list(hashes)
        else:
            weights = sorted(name for name in sizes if Path(name).suffix.lower() in MODEL_SUFFIXES)
            preferred = next((name for name in ("model.onnx", "onnx/model.onnx") if name in weights), None)
            if selected and selected not in weights:
                raise EngineError("The requested model file was not found at this revision.")
            otherwise = selected or preferred or (weights[0] if len(weights) == 1 else None)
            if weights and otherwise is None:
                raise EngineError("Choose a Hugging Face weight file URL to select a model variant.")
            sidecars = ["config.json", "tokenizer.json", "README.md", "LICENSE", "LICENSE.txt"]
            tokenizer_size = sizes.get("tokenizer.json")
            if tokenizer_size is not None and tokenizer_size > MAX_TOKENIZER:
                sidecars.remove("tokenizer.json")
                compatibility_note = f"The tokenizer exceeds Veil's {MAX_TOKENIZER // 1024**2} MiB limit and was omitted."
            names = ([otherwise] if otherwise else []) + [name for name in sidecars if name in sizes]
            hashes = None
        if not names:
            raise EngineError("The repository has no supported model artifacts or inspectable metadata.")
        checkpoint()
        verified_hashes = hub_hashes(entries, names, hashes or {})
        check_transfer_space(directory, names, sizes, verified_hashes, job_id)
        files = copy_artifacts(directory, names, open_file, checkpoint, progress,
                               verified_hashes, {name: sizes[name] for name in names},
                               tokenizers=tokenizer_files(metadata) if hashes is not None else (),
                               packaged=hashes is not None, boundary=hashes is not None and boundary_package(metadata),
                               resume=resume_file if job_id is not None else None)
        if hashes is None:
            license_name = card.get("license")
            try:
                license_name = bounded_string(license_name, "model license")
            except EngineError:
                license_name = "Unspecified"
            metadata = raw_metadata(repo, commit, license_name, directory, files, otherwise, card.get("language", ()))
            if compatibility_note:
                metadata["compatibility_note"] = compatibility_note
        metadata["source"] = {"repository": repo, "revision": commit,
                              "kind": "raw" if hashes is None else "package"}
        return store.publish(directory, metadata, files, source_key, checkpoint)


def hub_entries(info):
    siblings = info.get("siblings")
    if not isinstance(siblings, list):
        raise EngineError("Hugging Face did not provide a model file list.")
    return {entry["rfilename"]: entry for entry in siblings
            if isinstance(entry, dict) and isinstance(entry.get("rfilename"), str)}


def hub_hashes(entries, names, expected):
    hashes = dict(expected)
    for name in names:
        lfs = entries[name].get("lfs")
        if lfs is None:
            continue
        digest = lfs.get("sha256") if isinstance(lfs, dict) else None
        if not isinstance(digest, str) or not HASH.fullmatch(digest):
            raise EngineError("Hugging Face returned an invalid file checksum.")
        if name in hashes and hashes[name] != digest:
            raise EngineError("The Veil manifest and Hugging Face disagree on a file checksum.")
        hashes[name] = digest
    return hashes


def check_transfer_space(directory, names, sizes, hashes, job_id):
    remaining = 0
    for name in names:
        artifact_path(name)
        required = sizes[name] or 0
        if job_id is not None and name in hashes and check_path(directory / name, missing=True):
            required = max(0, required - (directory / name).stat().st_size)
        remaining += required
    if remaining > disk_usage(directory).free:
        raise EngineError("Free local storage before resuming this model download.", "download_interrupted")


def matches_file(directory, name, entry, checkpoint):
    try:
        with open_local(directory, name, managed=True) as stream:
            digest = hashlib.sha256()
            remaining = entry["size"]
            while remaining:
                checkpoint()
                block = stream.read(min(1024**2, remaining))
                if not block:
                    return False
                digest.update(block)
                remaining -= len(block)
            return not stream.read(1) and digest.hexdigest() == entry["sha256"]
    except OSError:
        return False
    except EngineError:
        # A missing file is repairable. Propagate cancellation and unsafe symlink errors.
        if not (directory / name).exists() and not (directory / name).is_symlink():
            checkpoint()
            return False
        raise


def repair(store, model_id, authorized, checkpoint, progress, hub=None, *, job_id=None):
    if authorized is not True:
        raise EngineError("Authorize the model repair download first.")
    with store.model_lease(model_id, exclusive=True, checkpoint=checkpoint):
        return repair_locked(store, model_id, checkpoint, progress, hub, job_id)


def repair_locked(store, model_id, checkpoint, progress, hub, job_id):
    old = store.model(model_id)
    store.require_inactive(model_id)
    source = old.get("source", {})
    repo, revision = source.get("repository", ""), source.get("revision", "")
    if not repo:
        pinned = next((entry for entry in VERIFIED_MODELS.values() if matching_model(entry, [old])), None)
        if pinned:
            repo, revision = pinned["repository"], pinned["manifest"]["version"]
    if (not repo or not isinstance(revision, str) or not COMMIT.fullmatch(revision)
            or parse_source(repo) != (repo, "main", None)):
        raise EngineError("This model has no pinned Hugging Face source for repair.")
    checkpoint()
    progress(0, None, "Checking installed files")
    hub = hub if hub is not None else Hub()
    with hub.open(f"/api/models/{repo}/revision/{revision}?blobs=true") as stream:
        info = read_json(stream)
    if not isinstance(info, dict) or info.get("sha") != revision:
        raise EngineError("Hugging Face did not return the installed model revision.")
    entries = hub_entries(info)
    current = old["files"]
    root = store.models / model_id
    weights = [name for name in current if name.endswith(".onnx")]
    raw = source.get("kind") == "raw" or (source.get("kind") is None and not old["adapters"] and len(weights) == 1)
    names = list(current)
    if raw and weights and "tokenizer.json" in entries and "tokenizer.json" not in current:
        names.append("tokenizer.json")
    if not set(names) <= entries.keys():
        raise EngineError("The installed artifact list does not match the pinned revision.")
    sizes = {name: entries[name].get("size") if type(entries[name].get("size")) is int else None for name in names}
    for name, entry in current.items():
        if sizes[name] is not None and sizes[name] != entry["size"]:
            raise EngineError("The pinned revision disagrees with an installed file size.")
        sizes[name] = entry["size"]
    boundary = boundary_package(old)
    total_limit = semantic_specs.TOTAL if boundary else MAX_BUNDLE
    if len(names) > 32 or sum(size for size in sizes.values() if size is not None) > total_limit:
        raise EngineError("The repair exceeds the model installation size limit.")
    expected = hub_hashes(entries, names, {name: entry["sha256"] for name, entry in current.items()})
    missing = [name for name in names if name not in current or not matches_file(root, name, current[name], checkpoint)]
    checkpoint()

    open_file, resume_file = open_artifacts(hub, repo, revision)
    with transfer_stage(store, job_id, f"repair:{model_id}:{revision}:{old.get('generation', 0)}") as staged:
        check_transfer_space(staged, missing, sizes, expected, job_id)
        restored = (copy_artifacts(staged, missing, open_file, checkpoint, progress, expected,
                                   {name: sizes[name] for name in missing}, tokenizers=tokenizer_files(old),
                                   packaged=source.get("kind") == "package", boundary=boundary,
                                   resume=resume_file if job_id is not None else None)
                    if missing else {})
        files = {**current, **restored}
        size = sum(entry["size"] for entry in files.values())
        if size > total_limit:
            raise EngineError("The repair exceeds the model installation size limit.")
        updated = {**old, "files": files, "size": size}
        if "tokenizer.json" in files:
            updated.pop("compatibility_note", None)
        approved = store.label_approvals(exclude_model=model_id)
        if "adapter_candidates" in old:
            updated.update(resolved_metadata(old, old["adapter_candidates"], files, approved))
        elif raw and len(weights) == 1:
            card = info.get("cardData")
            languages = card.get("language", ()) if isinstance(card, dict) else ()
            inferred = raw_metadata(old["name"], revision, old["license"],
                                    staged if "config.json" in restored else root, files, weights[0], languages)
            updated.update(inferred)
            if "adapter_candidates" in inferred:
                updated.update(resolved_metadata(old, inferred["adapter_candidates"], files, approved))
        return store.update(old, updated, checkpoint, staging=staged, staged_files=missing, locked=True)
