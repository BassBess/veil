#!/usr/bin/env bash
set -uo pipefail
umask 077
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
scratch=$(mktemp -d) || exit 1
trap 'rm -rf -- "$scratch"' EXIT
mkdir -- "$scratch"/{data,config,cache,run,tmp} || exit 1
export XDG_DATA_HOME="$scratch/data" XDG_CONFIG_HOME="$scratch/config" XDG_CACHE_HOME="$scratch/cache"
export XDG_RUNTIME_DIR="$scratch/run" TMPDIR="$scratch/tmp"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$root/engines/python"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2
export CARGO_TARGET_DIR=${CARGO_TARGET_DIR:-"$scratch/target"}
cd "$root" || exit 1

failures=0
run() {
  local name=$1
  shift
  time "$@"
  local status=$?
  printf 'CHECK %s %s\n' "$name" "$status"
  if (( status != 0 )); then failures=1; fi
}
skip() { printf 'CHECK %s SKIP %s\n' "$1" "$2"; }

python_preflight() {
  local python=${VEIL_DEV_PYTHON:-}
  if [[ $python != /* || ! -x $python || ${VEIL_STANZA_DIR:-} != /* || ! -f $VEIL_STANZA_DIR/resources.json ]]; then
    printf '%s\n' 'Set VEIL_DEV_PYTHON to a disposable provisioned interpreter and VEIL_STANZA_DIR to the copied Arabic fixture.' >&2
    return 2
  fi
  if [[ $(uname -s) == Linux && ( ! -x ${VEIL_TEST_BWRAP:-} || ! -r ${FONTCONFIG_FILE:-} ) ]]; then
    printf '%s\n' 'Run test-phase6-1.sh to select the pinned Linux Bubblewrap and font configuration.' >&2
    return 2
  fi
  "$python" -m pip check || return
  "$python" - <<'PY'
from importlib.metadata import version
import sys
from io import BytesIO
import en_core_web_sm, fr_core_news_sm, es_core_news_sm, onnxruntime, stanza, torch, pymupdf
from PIL import Image
from pypdf import PdfReader
from veil_engine.pdf_export import export_pdf

print("Interpreter (including Rust bridge):", sys.executable, sys.version.split()[0])
for package in ("Pillow", "PyMuPDF", "pypdf", "WeasyPrint", "stanza", "torch", "onnxruntime"):
    print(package, version(package))
sample = "Éva ليلى 東京"
assert Image.new("RGB", (1, 1)).size == (1, 1)
data = export_pdf(sample)
assert PdfReader(BytesIO(data), strict=True).pages
with pymupdf.open(stream=data, filetype="pdf") as pdf:
    assert pdf[0].get_text().strip()
PY
}

mode=${1:-}
if [[ -n $mode && $mode != --source-only ]]; then
  printf 'Usage: %s [--source-only]\n' "$0" >&2
  exit 2
fi
if [[ $mode == --source-only ]]; then
  skip python "source-only mode"
  skip rust-tests "source-only mode"
else
  run preflight python_preflight
  if [[ ${VEIL_DEV_PYTHON:-} == /* && -x $VEIL_DEV_PYTHON ]]; then
    run python "$VEIL_DEV_PYTHON" -m unittest discover -s engines/python/tests
    [[ $failures == 0 ]] || printf '%s\n' 'Continuing independent checks after a failed check.'
    export VEIL_DEV_PYTHON
    run rust-tests cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml --locked --lib -- --include-ignored --skip database::benchmark::compare_legacy_and_sqlcipher
    skip sqlcipher-benchmark "run separately with --ignored"
  else
    skip python "missing isolated interpreter"
    skip rust-tests "missing Rust bridge interpreter"
  fi
fi
(
  cd apps/desktop || exit 1
  run node node --test tests/*.test.mjs
  run lint npm run lint
  run frontend-build npm run build
  exit "$failures"
) || failures=1
manifest=apps/desktop/src-tauri/Cargo.toml
run rust-check cargo check --manifest-path "$manifest" --locked --lib
if command -v rustfmt >/dev/null; then
  run rustfmt cargo fmt --manifest-path "$manifest" --all --check
else
  skip rustfmt "toolchain component unavailable"
fi
if command -v cargo-clippy >/dev/null; then
  run clippy cargo clippy --manifest-path "$manifest" --locked --lib --tests
else
  skip clippy "toolchain component unavailable"
fi
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  run whitespace git diff --check
else
  skip whitespace "detached source snapshot; run git diff --check in the checkout"
fi
exit "$failures"
