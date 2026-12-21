#!/usr/bin/env bash
# Run a required Rust fixture and fail when its selector matches zero tests.
set -euo pipefail
if [[ $# -eq 0 ]]; then
  echo "Usage: $0 RUST_TEST_FILTER [CARGO_OPTIONS...]" >&2
  exit 2
fi
filter=$1
shift
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
log=$(mktemp)
trap 'rm -f -- "$log"' EXIT
cargo test --manifest-path "$repo/apps/desktop/src-tauri/Cargo.toml" --lib "$@" "$filter" | tee "$log"
if ! grep -Eq '^test result: ok\. [1-9][0-9]* passed;' "$log"; then
  echo "Required Rust fixture did not execute a passing test: $filter" >&2
  exit 1
fi
