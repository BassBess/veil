"""Install the CPU runtime into the standard Veil Python build."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "engines/python"))
from veil_engine.tracer_runtime import RUNTIME_FOLDER, TORCH, TRANSFORMERS

TRANSFORMERS_WHEEL = (
    "https://files.pythonhosted.org/packages/07/b3/"
    "ddfec4c96dec0665e71b5d3df9137959e934888d392fa491532b90e8ba12/"
    "transformers-5.27.1-py3-none-any.whl"
    "#sha256=fa82934c056b7cbec8f5db14b2a9ed6ea80ca9e61594f35e434ce208ed5f3ca8"
)
PROBE = """
from pathlib import Path
import sys
folder = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(folder))
import torch
import torch._dynamo
import transformers
assert Path(torch.__file__).resolve().is_relative_to(folder)
assert Path(transformers.__file__).resolve().is_relative_to(folder)
assert torch.__version__ == sys.argv[2] and torch.version.cuda is None
assert transformers.__version__ == sys.argv[3]
sys.stdout.write("Tracer CPU runtime ready\\n")
"""


def probe(python, folder, *, quiet=False):
    return subprocess.run([str(python), "-I", "-B", "-c", PROBE,
                           str(folder), TORCH, TRANSFORMERS],
                          stdout=subprocess.DEVNULL if quiet else None,
                          stderr=subprocess.DEVNULL if quiet else None,
                          check=False).returncode == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine-python", type=Path, default=Path(sys.executable))
    parser.add_argument("--wheelhouse", type=Path, help="Install from the supplied offline wheel directory")
    args = parser.parse_args()
    engine = args.engine_python.absolute()
    platform, machine, version, prefix = subprocess.check_output(
        [str(engine), "-I", "-c",
         'import platform, sys; print(sys.platform, platform.machine(), '
         '".".join(map(str, sys.version_info[:2])), sys.prefix, sep="\\n")'],
        text=True,
    ).splitlines()
    if platform not in ("linux", "win32") or machine.lower() not in ("amd64", "x86_64") or version != "3.12":
        print("This Tracer build targets Linux and Windows x64 with Python 3.12.")
        return
    destination = Path(prefix) / RUNTIME_FOLDER
    if destination.is_dir() and probe(engine, destination, quiet=True):
        return
    if destination.exists():
        raise SystemExit(f"The Tracer runtime at {destination} failed its import check. "
                         "Move that folder aside and rerun setup.")
    environment = {**os.environ, "PIP_CONFIG_FILE": os.devnull}
    source = ["--index-url", "https://pypi.org/simple", "--extra-index-url",
              "https://download.pytorch.org/whl/cpu"]
    transformers_wheel = TRANSFORMERS_WHEEL
    if args.wheelhouse is not None:
        wheels = args.wheelhouse.absolute()
        source = ["--no-index", "--find-links", str(wheels)]
        transformers_wheel = (wheels / "transformers-5.27.1-py3-none-any.whl").as_uri() + "#" + TRANSFORMERS_WHEEL.split("#", 1)[1]
    with tempfile.TemporaryDirectory(prefix=".tracer-setup-", dir=destination.parent) as folder:
        stage = Path(folder) / "runtime"
        subprocess.run(
            [sys.executable, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
             "install", "--target", str(stage), "--only-binary=:all:", "--no-compile",
             "--ignore-installed", *source,
             f"torch=={TORCH}", transformers_wheel, "numpy>=2,<3"],
            env=environment, check=True,
        )
        if not probe(engine, stage):
            raise SystemExit("The installed Tracer wheels failed their import check.")
        try:
            stage.rename(destination)
        except OSError:
            if not destination.is_dir() or not probe(engine, destination, quiet=True):
                raise


if __name__ == "__main__":
    main()
