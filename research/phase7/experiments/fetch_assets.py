"""Fetch and verify only public data and models listed in the Phase 7 manifest."""
import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def verify(path, expected):
    return path.is_file() and path.stat().st_size == expected["bytes"] and digest(path) == expected["sha256"]


def link(target, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        destination.symlink_to(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("groups", nargs="+", help="asset groups, or upstream for all pinned checkouts")
    args = parser.parse_args()
    assets = json.loads((ROOT / "manifests/assets.json").read_text())
    upstream = json.loads((ROOT / "manifests/upstream.json").read_text())
    checkouts = set(args.groups) & set(upstream)
    if "upstream" in args.groups:
        checkouts |= set(upstream)
    unknown = set(args.groups) - set(assets) - set(upstream) - {"upstream"}
    if unknown:
        parser.error(f"Unknown research groups: {sorted(unknown)}")
    local = ROOT / "assets"
    local.mkdir(mode=0o700, exist_ok=True)
    with TemporaryDirectory(prefix="veil-public-assets-") as temp:
        env = {"PATH": os.environ["PATH"], "HOME": temp, "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}
        for name in sorted(checkouts):
            spec = upstream[name]
            target = ROOT / "upstream" / name
            target.parent.mkdir(mode=0o700, exist_ok=True)
            if not target.exists():
                target.mkdir()
                def git(*arguments):
                    return subprocess.check_output(["git", "-c", "core.hooksPath=/dev/null",
                                                    "-c", "credential.helper=", "-C", str(target),
                                                    *arguments], env=env, text=True).strip()
                git("init", "--quiet")
                git("fetch", "--quiet", "--depth=1", spec["url"], spec["commit"])
                git("checkout", "--quiet", "--detach", "FETCH_HEAD")
            actual = subprocess.check_output(["git", "-C", str(target), "rev-parse", "HEAD"],
                                             env=env, text=True).strip()
            if actual != spec["commit"]:
                raise ValueError(f"Existing {name} checkout differs from the manifest")
            for key, expected in assets.get(name, {}).get("checkout_files", {}).items():
                if digest(target / key) != expected:
                    raise ValueError(f"{name} file differs from the recorded checksum: {key}")
            print(name, actual, flush=True)
        for group in args.groups:
            for spec in assets.get(group, {}).get("files", []):
                target = local / spec["path"]
                if verify(target, spec):
                    continue
                if target.exists():
                    raise ValueError(f"Existing asset differs from the manifest: {spec['path']}")
                target.parent.mkdir(parents=True, exist_ok=True)
                partial = target.with_suffix(target.suffix + ".part")
                subprocess.run(["curl", "-q", "--fail", "--silent", "--show-error", "--location",
                                "--proto", "=https", "--retry", "2", "--max-time", "900",
                                "--output", str(partial), spec["url"]], env=env, check=True)
                if not verify(partial, spec):
                    raise ValueError(f"Downloaded asset differs from the manifest: {spec['path']}")
                partial.replace(target)
                print(group, spec["path"], flush=True)
    if "tab" in checkouts:
        link(Path("../upstream/tab"), local / "tab-pinned")
    if "spia" in checkouts:
        for family in ("entity", "spia"):
            basename = f"{family}_panorama_151.jsonl"
            link(Path(f"../../upstream/spia/data/{family}/{basename}"), local / "spia" / basename)
    if "meddocan" in args.groups:
        link(Path("assets/meddocan.zip"), ROOT / "phase7-meddocan.zip")


if __name__ == "__main__":
    main()
