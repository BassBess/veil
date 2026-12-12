#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
python3 -c 'import platform,sys; assert sys.version_info[:2]==(3,12) and platform.machine()=="x86_64" and sys.platform=="linux", "Run in nix develop on Linux x86_64"'
p=engines/python
if [[ ! -e $p/.venv ]]; then python3 -m venv "$p/.venv"; fi
py="$p/.venv/bin/python"
"$py" -m pip install --require-hashes -r "$p/requirements-linux-x86_64.lock"
"$py" -m pip check
npm ci --prefix apps/desktop
npm --prefix apps/desktop run lint
npm --prefix apps/desktop run build
node --test apps/desktop/tests/*.test.mjs
export VEIL_DEV_PYTHON="$PWD/$py"
cargo test --locked --jobs 2 --manifest-path apps/desktop/src-tauri/Cargo.toml --lib -- --test-threads=2
