#!/usr/bin/env bash
set -euo pipefail
umask 077
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
export XDG_DATA_HOME="$scratch/data" XDG_CONFIG_HOME="$scratch/config" XDG_CACHE_HOME="$scratch/cache"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export PYTHONPATH="$root/engines/python"
python=${VEIL_DEV_PYTHON:-"$root/engines/python/.venv/bin/python"}
cd "$root"
time "$python" -m unittest discover -s engines/python/tests
(
  cd apps/desktop/src-tauri
  time cargo test --locked --lib -- --include-ignored --skip database::benchmark::compare_legacy_and_sqlcipher
)
(
  cd apps/desktop
  time node --test tests/*.test.mjs
  npm run lint
  npm run build
)
git diff --check
