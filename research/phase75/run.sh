#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$(realpath "${BASH_SOURCE[0]}")")/../.."
export VEIL73_ROOT="$PWD" VEIL73_WORK="$PWD/research/phase7"
export VEIL_DEV_PYTHON="$VEIL73_WORK/.venv/native/bin/python"
export VEIL_PHASE7_TEST_CATALOG="$VEIL73_WORK/assets/v1-catalog"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 ORT_DISABLE_TELEMETRY=1
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 RAYON_NUM_THREADS=2
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
test -x "$VEIL_DEV_PYTHON"
export PYTHONPATH="$PWD/research/phase75:$VEIL73_WORK/.venv/extra:$PWD/engines/python:$VEIL73_WORK/experiments"
if [[ "$#" -eq 0 ]]; then
    set -- research/phase75/checks/resume.py
fi
if [[ -n "${VEIL75_RUNTIME_LAUNCHER:-}" ]]; then
    exec "$VEIL75_RUNTIME_LAUNCHER" "$VEIL_DEV_PYTHON" -u "$@"
fi
exec nix develop --offline -c env PYTHONPATH="$PWD/research/phase75:$VEIL73_WORK/.venv/extra:$PWD/engines/python:$VEIL73_WORK/experiments" "$VEIL_DEV_PYTHON" -u "$@"
