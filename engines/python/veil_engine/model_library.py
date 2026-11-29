"""Locally verified variants offered through the existing model library."""
import json
from pathlib import Path

from veil_engine.model_specs import package_spec
from veil_engine import semantic_specs

VERIFIED_MODELS = json.loads(Path(__file__).with_name("verified-models.json").read_text(encoding="utf-8"))
VERIFIED_MODELS[semantic_specs.ADAPTER] = {"repository": semantic_specs.REPOSITORY,
                                         "manifest": semantic_specs.MANIFEST, "sizes": semantic_specs.SIZES}


def source_url(entry):
    repo = entry["repository"]
    manifest = entry["manifest"]
    graph = manifest["adapters"][0]["model"]
    return f"https://huggingface.co/{repo}/resolve/{manifest['version']}/{graph}"


def pinned_variant(repo, revision, selected):
    return next((entry for entry in VERIFIED_MODELS.values()
                 if entry["repository"].casefold() == repo.casefold()
                 and entry["manifest"]["version"] == revision
                 and entry["manifest"]["adapters"][0]["model"] == selected), None)


def matching_model(entry, installed):
    metadata, hashes = package_spec(entry["manifest"])
    return next((model for model in installed
                 if model["version"] == metadata["version"]
                 and model["license"].lower() == metadata["license"].lower()
                 and all(model["files"].get(path) == {"size": entry["sizes"][path], "sha256": digest}
                         for path, digest in hashes.items())
                 and model["adapters"] == metadata["adapters"]), None)


def library_entries(installed):
    for ident, entry in VERIFIED_MODELS.items():
        manifest = entry["manifest"]
        model = matching_model(entry, installed)
        yield {"id": ident, "name": manifest["name"], "revision": manifest["version"],
               "license": manifest["license"], "size": sum(entry["sizes"].values()),
               "languages": manifest["adapters"][0]["languages"], "source": source_url(entry),
               "installed_id": model["id"] if model else None,
               "capability": "span_detection",
               "runtime": "Optional GLiNER CPU runtime" if ident == semantic_specs.ADAPTER else "ONNX CPU",
               "experimental": ident == semantic_specs.ADAPTER}
