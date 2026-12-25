"""Build the Full ZIP from the native executable and runtime staged by PowerShell."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.metadata
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from time import gmtime
from urllib.parse import quote
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from veil_engine.default_recipe import MODELS
from veil_engine.model_download import download, Hub
from veil_engine.model_library import VERIFIED_MODELS, source_url
from veil_engine.model_store import Store

SOURCE = Path("scripts/windows")
MSYS = "https://repo.msys2.org/mingw"


def get_checked(url, destination, expected):
    with urlopen(url, timeout=90) as response, destination.open("wb") as output:
        shutil.copyfileobj(response, output)
    if hash_file(destination) != expected:
        raise ValueError(f"Checksum mismatch: {destination.name}")


def hash_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def copy_licenses(source, destination):
    for path in source.iterdir():
        if path.is_file() and path.name.lower().startswith(("license", "copying", "notice", "copyright")):
            destination.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)


def add_application_notices(notices, *, offline=False):
    cargo = json.loads(subprocess.check_output([
        "cargo", "metadata", "--locked", "--format-version=1", "--filter-platform", "x86_64-pc-windows-msvc",
        "--manifest-path", "apps/desktop/src-tauri/Cargo.toml",
        *(["--offline"] if offline else []),
    ]))
    resolved = {node["id"] for node in cargo["resolve"]["nodes"]}
    inventory = []
    for package in cargo["packages"]:
        if package["id"] in resolved and package["source"]:
            name = f"{package['name']}-{package['version']}"
            inventory.append(f"{name}\t{package['license'] or ''}\t{package['repository'] or package['source']}")
            root = Path(package["manifest_path"]).parent
            copy_licenses(root, notices / "rust" / name)
            for native in ("openssl", "sqlcipher"):
                if (root / native).is_dir():
                    copy_licenses(root / native, notices / "rust" / name / native)
    (notices / "rust-dependencies.tsv").write_text("\n".join(sorted(inventory)) + "\n", encoding="utf-8")

    frontend = Path("apps/desktop")
    lock = json.loads((frontend / "package-lock.json").read_text(encoding="utf-8"))
    for name, node in lock["packages"].items():
        if name and not node.get("dev"):
            copy_licenses(frontend / name, notices / "frontend" / name.removeprefix("node_modules/"))

    wheel_licenses = []
    for dist in importlib.metadata.distributions():
        metadata = dist.metadata
        declaration = metadata.get("License-Expression") or metadata.get("License") or ""
        wheel_licenses.append(f"{metadata['Name']}\t{dist.version}\t{' '.join(declaration.split())}")
    (notices / "python-dependencies.tsv").write_text("\n".join(sorted(wheel_licenses)) + "\n", encoding="utf-8")


def add_pdf(prefix, work, out):
    lock = Path("scripts/windows-pdf.lock")
    shutil.copy2(lock, prefix / "notices")
    sources = out / "Native-Sources"
    sources.mkdir()
    packages = work / "msys-packages"
    packages.mkdir()
    downloads = []
    for line in lock.read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        name, digest = line.split()
        folder, destination = ("sources", sources) if ".src." in name else ("ucrt64", packages)
        downloads.append((f"{MSYS}/{folder}/{quote(name)}", destination / name, digest))

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda arguments: get_checked(*arguments), downloads))
    native = prefix / "py" / "native"
    native.mkdir()
    shutil.copy2(SOURCE / "fonts.conf", native)
    for archive in sorted(packages.iterdir()):
        with tempfile.TemporaryDirectory(dir=work) as unpacked:
            listing = subprocess.check_output(["tar.exe", "-tf", str(archive)], text=True).splitlines()
            def archive_path(name):
                return name.removeprefix("./").removeprefix("ucrt64/")

            dlls = [
                name for name in listing
                if archive_path(name).startswith("bin/")
                and name.lower().endswith(".dll")
            ]
            licenses = [
                name for name in listing
                if archive_path(name).startswith("share/licenses/")
                and not name.endswith("/")
            ]
            print(f"{archive.name}: {len(dlls)} DLLs, {len(licenses)} license files", flush=True)
            if dlls or licenses:
                subprocess.run(["tar.exe", "-xf", str(archive), "-C", unpacked, *dlls, *licenses], check=True)
            for name in dlls:
                path = Path(unpacked) / name
                if (native / path.name).exists():
                    if hash_file(path) != hash_file(native / path.name):
                        raise ValueError(f"Conflicting native PDF DLL: {path.name}")
                else:
                    shutil.copy2(path, native)
            for name in licenses:
                destination = prefix / "notices" / "native" / Path(archive_path(name)).relative_to("share/licenses")
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(Path(unpacked) / name, destination)


    required = (
        "libgobject-2.0-0.dll",
        "libglib-2.0-0.dll",
        "libpango-1.0-0.dll",
        "libpangoft2-1.0-0.dll",
        "libharfbuzz-0.dll",
        "libfontconfig-1.dll",
    )
    missing = [name for name in required if not (native / name).is_file()]
    if missing:
        raise RuntimeError(f"Missing required native PDF DLLs: {missing}")
    print(f"Staged {len(list(native.glob('*.dll')))} native PDF DLLs.", flush=True)


def add_models(prefix, work):
    bundle = prefix / "m"
    bundle.mkdir()
    with Store(work / "model-catalog") as store:
        for key in MODELS:
            entry = VERIFIED_MODELS[key]
            print(f"Downloading pinned {key}", flush=True)
            model = download(store, source_url(entry), True, lambda: None, lambda *_: None)
            shutil.move(store.models / model["id"], bundle / key)
            notices = prefix / "notices" / "models" / key
            notices.mkdir(parents=True)
            (notices / "provenance.json").write_text(json.dumps(entry, indent=2), encoding="utf-8")
            revision = entry["manifest"]["version"]
            if key == "horizon-small":
                base = f"/{entry['repository']}/resolve/{revision}"
                with Hub().open(f"{base}/NOTICE") as stream:
                    notice = stream.read(2048)
                if hashlib.sha256(notice).hexdigest() != "bc4a62da658ff78c5ed14ec4bce6932f4029c9114548195a232ec2b8e76aab7a":
                    raise ValueError("Horizon NOTICE changed")
                (notices / "NOTICE").write_bytes(notice)
            else:
                shutil.copy2(SOURCE / "mmBERT-LICENSE.txt", notices)


def archive_tree(prefix, archive, timestamp):
    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=6) as bundle:
        for path in sorted(prefix.rglob("*")):
            if path.is_file():
                entry = ZipInfo(path.relative_to(prefix).as_posix(), date_time=timestamp)
                entry.compress_type = ZIP_DEFLATED
                entry.external_attr = 0o100644 << 16
                with path.open("rb") as source, bundle.open(entry, "w") as output:
                    shutil.copyfileobj(source, output)


def main(prefix, work, out):
    notices = prefix / "notices"
    stamp = int(subprocess.check_output(["git", "show", "-s", "--format=%ct", "HEAD"]))
    add_application_notices(notices)
    add_pdf(prefix, work, out)
    add_models(prefix, work)
    sizes = {path.relative_to(prefix).as_posix(): path.stat().st_size
             for path in sorted(prefix.rglob("*"))
             if path.is_file() and path.relative_to(prefix).parts[0] not in {"m", "notices"}}
    (prefix / "runtime.json").write_text(json.dumps(sizes, separators=(",", ":")), encoding="utf-8")
    longest = max(len(path.relative_to(prefix).as_posix()) for path in prefix.rglob("*"))
    print(f"Longest archive entry: {longest} characters")
    package = out / "Veil-Preview-Windows-Full.zip"
    archive_tree(prefix, package, gmtime(stamp)[:6])
    (out / "SHA256SUMS.txt").write_text(f"{hash_file(package)}  {package.name}\n", encoding="ascii")
    shutil.copyfile(notices / "source-revision.txt", out / "source-revision.txt")
    shutil.copyfile(SOURCE / "INSTALL.txt", out / "INSTALL.txt")
    (out / "archive-layout.txt").write_text(
        f"Longest archive entry: {longest} characters\n"
        f"ZIP size: {package.stat().st_size} bytes\n", encoding="ascii")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--notices-only":
        add_application_notices(Path(sys.argv[2]).resolve(), offline=True)
    else:
        main(*(Path(path).resolve() for path in sys.argv[1:]))
