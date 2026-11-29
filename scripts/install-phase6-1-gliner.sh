#!/usr/bin/env bash
# Install the pinned CPU-only optional runtime into a Phase 6.1 NixOS tree.
set -euo pipefail
umask 077
if [[ $# -lt 1 || $# -gt 2 || $(uname -sm) != 'Linux x86_64' ]]; then
  echo "Usage on NixOS x86_64: $0 INSTALL_PREFIX [VERIFIED_WHEELHOUSE]" >&2
  exit 2
fi
prefix=$(realpath -- "$1")
lock="$prefix/share/veil/requirements-gliner-linux-x86_64.lock"
launcher="$prefix/runtime-dependencies/bin/veil-run"
runtime="$prefix/lib/veil/gliner-cp312"
[[ -f $lock && -x $launcher && -x $prefix/bin/veil-bin ]]

scratch=$(mktemp -d)
prepared=0
publish=0
cleanup() {
  if [[ $prepared == 1 && $publish == 0 ]]; then rm -rf -- "$runtime"; fi
  rm -rf -- "$scratch"
}
trap cleanup EXIT
[[ ! -e $prefix/lib/veil/gliner && ! -L $prefix/lib/veil/gliner ]]
# Atomic directory reservation prevents concurrent installers from sharing a venv.
mkdir -m 700 -- "$runtime"
prepared=1
if (( $(df -PB1 -- "$prefix" | awk 'NR==2 { print $4 }') < 2500000000 )); then
  echo "Allow 2.5 GB free for the optional runtime and wheels." >&2
  exit 2
fi

run() { "$launcher" "$@"; }
unset PYTHONPATH PYTHONHOME
export PIP_CONFIG_FILE=/dev/null
python="$prefix/lib/veil/engine/bin/python"
run "$python" -I --version | grep -Fx "Python 3.12.15"
run "$python" -I -m venv --without-pip "$runtime"
run "$python" -I -m venv "$scratch/installer"
pip="$scratch/installer/bin/python"
if [[ $# == 2 ]]; then
  wheels=$(realpath -- "$2")
  [[ -d $wheels ]]
else
  wheels="$scratch/wheels"
  mkdir -- "$wheels"
  grep '^torch==' "$lock" > "$scratch/torch.lock"
  grep -v '^torch==' "$lock" > "$scratch/pypi.lock"
  run "$pip" -I -m pip --isolated download --disable-pip-version-check --only-binary=:all: \
    --require-hashes --no-deps --index-url https://download.pytorch.org/whl/cpu --dest "$wheels" -r "$scratch/torch.lock"
  run "$pip" -I -m pip --isolated download --disable-pip-version-check --only-binary=:all: \
    --require-hashes --no-deps --index-url https://pypi.org/simple --dest "$wheels" -r "$scratch/pypi.lock"
fi
run "$pip" -I -m pip --python "$runtime/bin/python" --isolated install --disable-pip-version-check \
  --no-index --find-links "$wheels" --require-hashes --only-binary=:all: --no-compile -r "$lock"
run "$pip" -I -m pip --python "$runtime/bin/python" --isolated check
run "$runtime/bin/python" -I -B - <<'PY' > "$runtime/runtime.json"
import importlib.metadata as md
import json
import sys
import torch
import gliner2
import tokenizers
import transformers

assert torch.version.cuda is None and torch.__version__ == "2.15.0+cpu"
assert (md.version("gliner2"), tokenizers.__version__, transformers.__version__) == ("2.2.0", "0.22.2", "4.57.6")
rows = []
for dist in md.distributions():
    name = dist.metadata["Name"]
    rows.append({"name": name, "version": dist.version,
                 "index": "https://download.pytorch.org/whl/cpu" if name == "torch" else "https://pypi.org/simple",
                 "license": dist.metadata.get("License-Expression") or dist.metadata.get("License")
                     or dist.metadata.get_all("Classifier", [])})
print(json.dumps({"python": sys.version.split()[0], "runtime": "gliner-cpu", "packages": rows}, indent=2))
PY
cp -- "$lock" "$runtime/wheels.lock"
rm -f -- "$runtime"/bin/activate* "$runtime"/bin/Activate.ps1
(
  cd "$runtime"
  find . -type f ! -name installed-files.sha256 -print0 | sort -z | xargs -0 sha256sum > installed-files.sha256
  sha256sum -c --quiet installed-files.sha256
)
# Discovery sees only a fully verified environment. A killed installer can leave
# an unpublished directory for review, while the default runtime remains usable.
ln -s -- gliner-cp312 "$prefix/lib/veil/gliner"
publish=1
echo "Optional GLiNER CPU runtime installed. Restart Veil to refresh runtime status."
