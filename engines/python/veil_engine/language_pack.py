"""Pinned development package. Only the download worker can fetch files."""
import hashlib
import os
from pathlib import Path
import tempfile
from veil_engine.components import EngineError

ASSET = {'repo': 'perplexity-ai/PII-Tracer', 'revision': 'd25c16f2e57e321f6d2527715c01df9112f956f5', 'sha256': {'config.json': '7162c30da7009cfb9c9af6204782177ef6f5d88e2653fd87d6514308d97dcaa7', 'model.safetensors': 'f6204155ec540c9323f706e284110ee848b462f0325dc1ece5c7263fc517bbd0', 'modeling_pii_masking.py': 'c43724b9ac105a9b74d44aea7565e4c43ddc9d203f519324baa342be01269869', 'tokenizer.json': 'cae14d1c8dda080f23792355b0692b826bf1f1da3c86ebc1b37548a391cf6526', 'tokenizer_config.json': 'aa9c1b0a1c9b48c2f70bacdf64f7dab25194be4ffea0c6a6e4da262360a91d0a'}}
SOURCE = "https://huggingface.co/perplexity-ai/PII-Tracer/tree/" + ASSET["revision"]
KEY = "veil-tracer-79"


def ready(root):
    dest = root / KEY
    return dest.is_dir() and not dest.is_symlink() and all(
        (dest / name).is_file() and not (dest / name).is_symlink() for name in ASSET["sha256"])


def install(root, authorized, checkpoint, progress):
    from veil_engine.model_download import Hub
    if authorized is not True or not (root / "preview77.enabled").is_file():
        raise EngineError("Enable the research preview and authorize installation.")
    target = root / KEY
    if target.is_symlink():
        raise EngineError("Invalid package path.")
    cache = Path.home() / ".cache/veil-76-screen/r13" / ASSET["revision"]
    received = 0
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        for name, expected in ASSET["sha256"].items():
            checkpoint()
            src = cache / name
            local = src.is_file() and not src.is_symlink()
            stream = src.open("rb") if local else Hub().open(
                "/" + ASSET["repo"] + "/resolve/" + ASSET["revision"] + "/" + name)
            digest = hashlib.sha256()
            with stream as data, (Path(tmp) / name).open("xb") as out:
                while chunk := data.read(1024 * 1024):
                    checkpoint()
                    received += len(chunk)
                    if received > 1300000000:
                        raise EngineError("Unexpected package size.")
                    digest.update(chunk)
                    out.write(chunk)
                    progress(received, None, ("Copying " if local else "Downloading ") + name)
            if digest.hexdigest() != expected:
                raise EngineError("Tracer file integrity check failed.")
        checkpoint()
        target.mkdir(mode=0o700, exist_ok=True)
        for name in ASSET["sha256"]:
            os.replace(Path(tmp) / name, target / name)
    return {"id": KEY}
