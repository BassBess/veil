"""Check the staged base interpreter before it enters an Office installer."""
from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
from pathlib import Path
import sys
from sysconfig import get_platform


def main(lock):
    if sys.version_info[:2] != (3, 12) or get_platform() != "win-amd64":
        print("Veil's Windows base release runtime needs Python 3.12 x64.", file=sys.stderr)
        return 1
    if any(find_spec(module) is not None for module in ("pymupdf", "fitz")):
        print("Use a base runtime without the optional PyMuPDF backend.", file=sys.stderr)
        return 1
    mismatches = []
    for line in lock.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        package, expected = line.split()[0].split("==")
        try:
            actual = version(package)
        except PackageNotFoundError:
            actual = "missing"
        if actual != expected:
            mismatches.append(f"{package} needs {expected} (staged: {actual})")
    if mismatches:
        print("\n".join(mismatches), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
