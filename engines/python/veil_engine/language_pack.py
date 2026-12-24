"""Pinned Tracer package. Only the download worker can fetch files."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from veil_engine.components import EngineError
from veil_engine.model_paths import check_object, check_path, lease, open_artifact

ASSET = {'repo': 'perplexity-ai/PII-Tracer', 'revision': 'd25c16f2e57e321f6d2527715c01df9112f956f5', 'sha256': {'config.json': '7162c30da7009cfb9c9af6204782177ef6f5d88e2653fd87d6514308d97dcaa7', 'model.safetensors': 'f6204155ec540c9323f706e284110ee848b462f0325dc1ece5c7263fc517bbd0', 'modeling_pii_masking.py': 'c43724b9ac105a9b74d44aea7565e4c43ddc9d203f519324baa342be01269869', 'tokenizer.json': 'cae14d1c8dda080f23792355b0692b826bf1f1da3c86ebc1b37548a391cf6526', 'tokenizer_config.json': 'aa9c1b0a1c9b48c2f70bacdf64f7dab25194be4ffea0c6a6e4da262360a91d0a'}}
SOURCE = "https://huggingface.co/perplexity-ai/PII-Tracer/tree/" + ASSET["revision"]
KEY = "veil-tracer-79"
SIZES = {"config.json": 2458, "model.safetensors": 1192293777, "modeling_pii_masking.py": 16175,
         "tokenizer.json": 11422936, "tokenizer_config.json": 398}
RECEIPT = ".verified.json"


def fingerprints(directory):
    check_path(directory, directory=True)
    files = {}
    for name, size in SIZES.items():
        info = (directory / name).lstat()
        check_object(info, False)
        if info.st_size != size:
            raise EngineError("A Tracer file does not match its expected size.")
        files[name] = [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    return {"revision": ASSET["revision"], "files": files}


def ready(root):
    """Check the receipt cheaply. The worker still hashes every artifact before use."""
    directory = root / KEY
    try:
        current = fingerprints(directory)
        with open_artifact(directory, Path(RECEIPT), managed=True) as stream:
            return json.loads(stream.read(4096)) == current
    except (OSError, ValueError):
        return False


def matches_artifact(directory, name, checkpoint):
    from veil_engine.model_store import BLOCK_SIZE

    digest = hashlib.sha256()
    try:
        with open_artifact(directory, Path(name), managed=True) as stream:
            if os.fstat(stream.fileno()).st_size != SIZES[name]:
                return False
            while block := stream.read(BLOCK_SIZE):
                checkpoint()
                digest.update(block)
    except FileNotFoundError:
        return False
    return digest.hexdigest() == ASSET["sha256"][name]


def verify_existing(directory, checkpoint):

    try:
        original = fingerprints(directory)
    except (OSError, EngineError):
        return None
    for name in SIZES:
        if not matches_artifact(directory, name, checkpoint):
            return None
    return original if original == fingerprints(directory) else None


def write_receipt(directory, receipt):
    temporary = None
    try:
        with NamedTemporaryFile(dir=directory, prefix=".verify-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(receipt).encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, directory / RECEIPT)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def install(store, authorized, checkpoint, progress, *, job_id=None, hub=None):
    from veil_engine.model_download import Hub, open_artifacts, transfer_stage
    from veil_engine.model_import import copy_artifacts
    from veil_engine.model_store import sync_directory

    if authorized is not True:
        raise EngineError("Authorize the Tracer download first.")
    root = store.root
    target = root / KEY
    cache = Path.home() / ".cache/veil-76-screen/r13" / ASSET["revision"]
    use_cache = (root / "preview77.enabled").is_file()

    def cached(name):
        return use_cache and check_path(cache / name, missing=True, managed=False)

    with lease(store.locks / "tracer-pack", exclusive=True, checkpoint=checkpoint):
        existing = check_path(target, directory=True, missing=True)
        needed = list(SIZES)
        if existing:
            if ready(root):
                return {"id": KEY}
            progress(0, None, "Verifying local Tracer files")
            needed = [name for name in SIZES if not matches_artifact(target, name, checkpoint)]
            if not needed:
                checkpoint()
                refresh_receipt(target, checkpoint)
                return {"id": KEY}

        open_file, resume_file = open_artifacts(hub if hub is not None else Hub(), ASSET["repo"], ASSET["revision"])

        def open_source(name):
            return open_artifact(cache, Path(name)) if cached(name) else open_file(name)

        @contextmanager
        def resume_source(name, offset, size):
            if cached(name):
                with open_artifact(cache, Path(name)) as stream:
                    stream.seek(offset)
                    yield stream, True
            else:
                with resume_file(name, offset, size) as result:
                    yield result

        with transfer_stage(store, job_id, f"{KEY}:{ASSET['revision']}") as stage:
            copy_artifacts(stage, needed, open_source, checkpoint, progress, ASSET["sha256"], SIZES,
                           resume=resume_source if job_id is not None else None, pinned_sizes=True)
            checkpoint()
            if existing:
                for name in needed:
                    os.replace(stage / name, target / name)
            else:
                stage.rename(target)
            if existing:
                refresh_receipt(target, checkpoint)
            else:
                write_receipt(target, fingerprints(target))
            sync_directory(target)
            sync_directory(root)
    return {"id": KEY}


def refresh_receipt(target, checkpoint):
    receipt = verify_existing(target, checkpoint)
    if receipt is None:
        raise EngineError("The local Tracer files changed during verification. Retry setup.")
    write_receipt(target, receipt)
