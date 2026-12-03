#!/usr/bin/env bash
# Run inside the pinned Nix shell with an isolated, provisioned test interpreter.
set -euo pipefail
umask 077
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
if runtime=$(nix build .#desktop-runtime --no-link --print-out-paths); then
  export VEIL_TEST_BWRAP="$runtime/bin/bwrap"
  export FONTCONFIG_FILE=$(sed -n 's/^export FONTCONFIG_FILE="\(.*\)"$/\1/p' "$runtime/bin/veil-run")
  printf 'CHECK nix-runtime 0\n'
  exec timeout 30m bash "$root/scripts/test-phase6.sh" "$@"
else
  printf 'CHECK nix-runtime 1\n' >&2
  # Continue independent source checks if the pinned runtime is unavailable.
  timeout 30m bash "$root/scripts/test-phase6.sh" --source-only
  exit 1
fi
