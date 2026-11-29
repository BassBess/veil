#!/usr/bin/env bash
# Run from the pinned NixOS shell with an isolated, provisioned test interpreter.
set -euo pipefail
umask 077
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
: "${VEIL_DEV_PYTHON:?Point VEIL_DEV_PYTHON at the isolated Phase 6.1 test venv.}"
: "${VEIL_STANZA_DIR:?Point VEIL_STANZA_DIR at a disposable copy of the existing Arabic test assets.}"
[[ $VEIL_DEV_PYTHON == /* && $VEIL_STANZA_DIR == /* ]]
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
mkdir -- "$scratch"/{data,config,cache,run,tmp}
export XDG_DATA_HOME="$scratch/data" XDG_CONFIG_HOME="$scratch/config"
export XDG_CACHE_HOME="$scratch/cache" XDG_RUNTIME_DIR="$scratch/run" TMPDIR="$scratch/tmp"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2
runtime=$(nix build .#desktop-runtime --no-link --print-out-paths)
export VEIL_TEST_BWRAP="$runtime/bin/bwrap"
export FONTCONFIG_FILE=$(sed -n 's/^export FONTCONFIG_FILE="\(.*\)"$/\1/p' "$runtime/bin/veil-run")
timeout 20m bash "$root/scripts/test-phase6.sh"
