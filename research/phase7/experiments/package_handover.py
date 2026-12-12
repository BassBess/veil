"""Package the research overlay, tracked patch, aggregate evidence and SHA-256 inventory."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[3]


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def changed_files():
    paths = set(git("diff", "HEAD", "--name-only", "-z").split(b"\0"))
    paths.update(git("ls-files", "--others", "--exclude-standard", "-z").split(b"\0"))
    paths.discard(b"")
    permitted = ("apps/desktop/", "engines/python/", "docs/phase7-", "research/phase7/")
    denied = {"assets", "artifacts", "node_modules", "models", "upstream", "target", "private-cache",
              "data", "vaults", "handover", ".venv", ".git", "__pycache__"}
    for rel in sorted(os_path.decode() for os_path in paths):
        path = ROOT / rel
        if rel != ".gitignore" and not rel.startswith(permitted):
            continue
        if set(Path(rel).parts) & denied or path.is_symlink() or not path.is_file():
            continue
        if path.stat().st_size > 8 * 1024**2:
            raise ValueError(f"Unexpected large review file: {rel}")
        yield rel, path


def main(args):
    args.output.parent.mkdir(parents=True, exist_ok=True)
    inventory = {}
    base = git("rev-parse", "HEAD").decode().strip()
    with ZipFile(args.output, "w", compression=ZIP_DEFLATED, compresslevel=8) as archive:
        patch = git("diff", "HEAD", "--binary")
        archive.writestr("tracked-changes.patch", patch)
        inventory["tracked-changes.patch"] = sha256(patch).hexdigest()
        for rel, path in changed_files():
            target = "overlay/" + rel
            data = path.read_bytes()
            archive.writestr(target, data)
            inventory[target] = sha256(data).hexdigest()
        readme = (
            "# Veil Phase 7.3 handover\n\n"
            f"The overlay applies to base commit `{base}`. Verify the base, then copy the "
            "contents of `overlay/` to the checkout. It includes both modified and newly added files. "
            "The tracked patch is provided for review.\n\n"
            "Start with the report in `overlay/docs/` and "
            "`overlay/research/phase7/REPRODUCE.md`. The archive contains source, experiment "
            "provenance, aggregate data and test output. Third-party source and assets are reconstructed "
            "from the manifests.\n")
        archive.writestr("README.md", readme)
        inventory["README.md"] = sha256(readme.encode()).hexdigest()
        archive.writestr("sha256.json", json.dumps({"base_commit": base, "entries": inventory}, indent=2) + "\n")
    with ZipFile(args.output) as archive:
        error = archive.testzip()
        if error is not None:
            raise ValueError(f"Archive CRC failed: {error}")
        for name, expected in inventory.items():
            if sha256(archive.read(name)).hexdigest() != expected:
                raise ValueError(f"Archive SHA-256 failed: {name}")
    print(f"{args.output} ({len(inventory)} verified entries)")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path,
                   default=ROOT / "research/phase7/handover/veil-phase7.3-handover.zip")
    main(p.parse_args())
