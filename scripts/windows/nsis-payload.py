"""Derive the installed app digest from the unpatched, unsigned Cargo output.

Tauri CLI 2.12.4 patches its main binary in place while building NSIS, then
restores the original. Keep this transform in sync with tauri-bundler's
patch_binary when updating the pinned CLI. The installed file is never input.
"""
import argparse
import hashlib
from pathlib import Path


UNPATCHED = b"__TAURI_BUNDLE_TYPE_VAR_UNK"
NSIS = b"__TAURI_BUNDLE_TYPE_VAR_NSS"


def installed_digest(binary: bytes) -> str:
    if binary.count(UNPATCHED) != 1:
        raise ValueError("Expected one unpatched Tauri bundle marker in the build output.")
    return hashlib.sha256(binary.replace(UNPATCHED, NSIS, 1)).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    args = parser.parse_args()
    try:
        print(installed_digest(args.executable.read_bytes()))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
