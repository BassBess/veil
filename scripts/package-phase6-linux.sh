#!/usr/bin/env bash
# Validate and install Veil into a new private Linux x86_64 NixOS prefix.
set -euo pipefail
umask 077

if [[ $# -lt 1 || $# -gt 2 || $(uname -m) != x86_64 || $(uname -s) != Linux ]]; then
  echo "Usage on NixOS x86_64: $0 NEW_INSTALL_DIRECTORY [VERIFIED_WHEELHOUSE]" >&2
  exit 2
fi
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
prefix=$(realpath -m -- "$1")
if [[ -e $prefix || -L $prefix || $prefix == "$repo" || $prefix == "$repo/"* ]]; then
  echo "Choose a new installation directory outside the source checkout." >&2
  exit 2
fi
wheelhouse=""
if [[ $# == 2 ]]; then
  wheelhouse=$(realpath -- "$2")
  [[ -d $wheelhouse ]]
fi

scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
cd "$repo"
export VEIL_BUILD_REVISION=$(git rev-parse HEAD)
source_tree="$scratch/source"
mkdir -- "$source_tree"
git ls-files -z --cached --others --exclude-standard -- apps/desktop engines/python/veil_engine |
  sort -zu | tar --null -T - -cf - | tar -xf - -C "$source_tree"
target=${VEIL_BUILD_CACHE:-"$scratch/target"}
target=$(realpath -m -- "$target")

nix develop .#nixos-x11 --command bash -euc '
  cd "$1/apps/desktop"
  npm ci --no-audit --no-fund
  npm run build
  cd src-tauri
  CARGO_TARGET_DIR="$2" cargo build --locked --release --features tauri/custom-protocol --bin app
' build-phase6 "$source_tree" "$target"

mkdir -m 700 -- "$prefix"
mkdir -p -- "$prefix/bin" "$prefix/lib/veil" "$prefix/share/veil"
nix build .#desktop-runtime --out-link "$prefix/runtime-dependencies"
install -m 0755 "$target/release/app" "$prefix/bin/veil-bin"
cat > "$prefix/bin/veil" <<'LAUNCHER'
#!/bin/sh
set -eu
case "$0" in
  /*) launcher=$0 ;;
  *) launcher=$PWD/$0 ;;
esac
prefix=$(CDPATH='' cd -- "${launcher%/*}/.." && pwd -P)
exec "$prefix/runtime-dependencies/bin/veil-run" "$prefix/bin/veil-bin" "$@"
LAUNCHER
chmod 0755 "$prefix/bin/veil"

nix develop .#nixos-x11 --command bash -euc '
  prefix=$1
  repo=$2
  wheels=$3
  lock="$repo/engines/python/requirements-linux-x86_64.lock"
  engine="$prefix/lib/veil/engine"
  export PIP_CONFIG_FILE=/dev/null
  python --version | grep -Fx "Python 3.12.15"
  python -m venv --without-pip "$engine"
  python -m venv "$4/installer"
  installer="$4/installer/bin/python"
  if [[ -z $wheels ]]; then
    wheels="$4/wheels"
    "$installer" -m pip --isolated download --disable-pip-version-check \
      --index-url https://pypi.org/simple --only-binary=:all: --require-hashes --dest "$wheels" -r "$lock"
  fi
  "$installer" -m pip --python "$engine/bin/python" --isolated install --disable-pip-version-check \
    --no-index --find-links "$wheels" --require-hashes --only-binary=:all: --no-compile -r "$lock"
  "$installer" -m pip --python "$engine/bin/python" --isolated check
  if [[ -n $3 ]]; then
    "$installer" "$repo/scripts/setup/tracer-runtime.py" --engine-python "$engine/bin/python" --wheelhouse "$wheels"
  else
    "$installer" "$repo/scripts/setup/tracer-runtime.py" --engine-python "$engine/bin/python"
  fi
  site="$engine/lib/python3.12/site-packages"
  mkdir -- "$site/veil_engine"
  install -m 0644 "$repo"/engines/python/veil_engine/{*.py,*.json} "$site/veil_engine/"
  rm -- "$engine"/bin/activate* "$engine"/bin/Activate.ps1
  "$prefix/runtime-dependencies/bin/veil-run" "$engine/bin/python" -I -B -c "
import onnx, onnxruntime, tokenizers, weasyprint, lxml, openpyxl, pandas, pypdf, spacy
from veil_engine.fresh_docx import export_fresh_docx
from veil_engine.pdf_export import export_pdf
assert export_fresh_docx(\"Veil package fixture\").startswith(b\"PK\")
assert export_pdf(\"Veil package fixture\").startswith(b\"%PDF\")
"
' install-phase6 "$prefix" "$repo" "$wheelhouse" "$scratch"


install -m 0644 engines/python/requirements-linux-x86_64.lock "$prefix/share/veil/"
install -m 0644 engines/python/requirements-gliner-linux-x86_64.lock "$prefix/share/veil/"
install -m 0755 scripts/install-phase6-1-gliner.sh "$prefix/share/veil/"
install -m 0644 apps/desktop/src/assets/fonts/*-OFL.txt "$prefix/share/veil/"
install -m 0644 flake.lock apps/desktop/package-lock.json apps/desktop/src-tauri/Cargo.lock "$prefix/share/veil/"
printf '%s\n' "$VEIL_BUILD_REVISION" > "$prefix/share/veil/source-revision"
git ls-files -z --cached --others --exclude-standard -- apps engines scripts flake.nix flake.lock |
  sort -zu | xargs -0 sha256sum > "$prefix/share/veil/source-checksums.sha256"
nix path-info -r "$prefix/runtime-dependencies" > "$prefix/share/veil/nix-runtime-closure"
(
  cd "$prefix"
  find bin lib share -type f ! -name installed-files.sha256 -print0 |
    sort -z | xargs -0 sha256sum > share/veil/installed-files.sha256
)
echo "Veil installed. Launch with bin/veil inside the installation prefix."
