#!/usr/bin/env python3
"""Generate a content-free inventory from a package and Cargo metadata."""
import argparse
from importlib.metadata import distributions
import json
from pathlib import Path


def license_name(metadata):
    expressions = metadata.get_all("License-Expression", [])
    classifiers = [item.rsplit(" :: ", 1)[-1] for item in metadata.get_all("Classifier", [])
                   if item.startswith("License ::")]
    license_field = metadata.get("License", "")
    fallback = [license_field] if license_field and len(license_field) < 160 else []
    return expressions or classifiers or fallback


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--cargo-metadata", type=Path, required=True)
    parser.add_argument("--native-metadata", type=Path)
    args = parser.parse_args()
    manifests = args.install / "share" / "veil"
    python = {}
    for name in ("engine", "gliner"):
        site = args.install / "lib" / "veil" / name / "lib" / "python3.12" / "site-packages"
        if not site.is_dir():
            continue
        python[name] = sorted([
            {"name": item.metadata["Name"], "version": item.version, "declared_license": license_name(item.metadata),
             "wheel_index": "https://download.pytorch.org/whl/cpu" if item.metadata["Name"] == "torch"
             else "https://pypi.org/simple",
             "includes_license_files": bool(item.metadata.get_all("License-File", []))}
            for item in distributions(path=[str(site)])
        ], key=lambda item: item["name"].casefold())
    cargo_metadata = json.loads(args.cargo_metadata.read_text())
    packages = {item["id"]: item for item in cargo_metadata["packages"]}
    resolution = cargo_metadata["resolve"]
    nodes = {item["id"]: item for item in resolution["nodes"]}
    runtime = set()
    pending = [resolution["root"]]
    while pending:
        ident = pending.pop()
        if ident in runtime or any("proc-macro" in target["kind"] for target in packages[ident]["targets"]):
            continue
        runtime.add(ident)
        pending.extend(edge["pkg"] for edge in nodes[ident]["deps"] if any(
            kind["kind"] is None for kind in edge["dep_kinds"]))
    rust = sorted([
        {"name": item["name"], "version": item["version"], "declared_license": item["license"],
         "source": item["source"], "scope": "runtime" if ident in runtime else "build_or_dev"}
        for ident, item in packages.items() if ident in nodes
    ], key=lambda item: (item["name"], item["version"]))
    lock = json.loads((manifests / "package-lock.json").read_text())
    npm = sorted([
        {"name": path.rsplit("node_modules/", 1)[-1], "version": item["version"],
         "package_manager_dev": item.get("dev", False), "declared_license": item.get("license"),
         "source": item.get("resolved"), "integrity": item.get("integrity")}
        for path, item in lock["packages"].items() if path and "version" in item
    ], key=lambda item: (item["name"], item["version"]))
    bundled_fonts = [
        {"name": "Archivo Black", "declared_license": "OFL-1.1"},
        {"name": "Archivo Narrow", "declared_license": "OFL-1.1"},
    ]
    external_fonts = [
        {"name": "DejaVu", "provider": "Nix closure"},
        {"name": "Noto Fonts", "declared_license": "OFL-1.1", "provider": "Nix closure"},
        {"name": "Noto Fonts CJK Sans", "declared_license": "OFL-1.1", "provider": "Nix closure"},
        {"name": "Noto Color Emoji", "declared_license": "OFL-1.1", "provider": "Nix closure"},
    ]
    native = [Path(path).name for path in (manifests / "nix-runtime-closure").read_text().splitlines()]
    native_metadata = json.loads(args.native_metadata.read_text()) if args.native_metadata else {}
    models = [
        {"name": "Horizon Small", "license_declared_by_upstream": "Apache-2.0"},
        {"name": "Nym Small", "license_declared_by_upstream": "MIT"},
        {"name": "GLiNER2.5 Multi", "license_declared_by_upstream": "Apache-2.0"},
        {"name": "Legacy language assets", "license_declared_by_upstream": None},
    ]
    print(json.dumps({"python": python, "rust": rust, "npm": npm, "bundled_fonts": bundled_fonts,
                      "external_fonts": external_fonts, "bundled_model_weights": 0,
                      "separately_acquired_models": models,
                      "nix_runtime_store_entries": native, "selected_nix_packages": native_metadata},
                     indent=2))


if __name__ == "__main__":
    main()
