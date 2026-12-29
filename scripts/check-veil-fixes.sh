#!/usr/bin/env bash
# From a clean test worktree on Linux x86_64 use
# nix develop --command bash scripts/check-veil-fixes.sh
set -euo pipefail
cd "$(dirname -- "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 ORT_DISABLE_TELEMETRY=1
export VEIL_DEV_PYTHON="$PWD/engines/python/.venv/bin/python"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1

# Reuse the normal pinned bootstrap, including Cargo tests and the frontend.
bash scripts/setup/bootstrap.sh
# Keep original-layout support installed for manual tauri dev checks afterwards.
pin=$(mktemp)
trap 'rm -f -- "$pin"' EXIT
grep '^pymupdf==' engines/python/requirements-test-linux-x86_64.lock > "$pin"
"$VEIL_DEV_PYTHON" -m pip install --only-binary=:all: --require-hashes -r "$pin"
"$VEIL_DEV_PYTHON" -m pip check
(
    cd engines/python
    export PYTHONPATH=.:tests
    "$VEIL_DEV_PYTHON" -m unittest -v test_audit_regressions test_diagnostics test_runtime_pins.RuntimePinTests
    "$VEIL_DEV_PYTHON" ../../scripts/test-export-formats.py base
    "$VEIL_DEV_PYTHON" ../../scripts/test-export-formats.py pdf-layout
)
if command -v "${VEIL_TEST_FIREFOX:-firefox}" >/dev/null; then
    bash scripts/test-desktop-browser.sh
else
    echo 'Firefox scenarios skipped. Set VEIL_TEST_FIREFOX and run bash scripts/test-desktop-browser.sh.' >&2
fi
git diff --cached --check
echo 'Local checks completed. Run native installation and manual document checks before releasing.'
