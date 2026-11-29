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
    args = parser.parse_args()
    manifests = args.install / "share" / "veil"
    site = args.install / "lib" / "veil" / "engine" / "lib" / "python3.12" / "site-packages"
    python = sorted([
        {"name": item.metadata["Name"], "version": item.version, "declared_license": license_name(item.metadata),
         "includes_license_files": bool(item.metadata.get_all("License-File", []))}
        for item in distributions(path=[str(site)])
    ], key=lambda item: item["name"].casefold())
    cargo_metadata = json.loads(args.cargo_metadata.read_text())
    rust = sorted([
        {"name": item["name"], "version": item["version"], "declared_license": item["license"]}
        for item in cargo_metadata["packages"]
    ], key=lambda item: (item["name"], item["version"]))
    lock = json.loads((manifests / "package-lock.json").read_text())
    npm = sorted([
        {"name": path.rsplit("node_modules/", 1)[-1], "version": item["version"],
         "build_only": item.get("dev", False), "declared_license": item.get("license")}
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
    print(json.dumps({"python": python, "rust": rust, "npm": npm, "bundled_fonts": bundled_fonts,
                      "external_fonts": external_fonts, "bundled_model_weights": 0}, indent=2))


if __name__ == "__main__":
    main()
