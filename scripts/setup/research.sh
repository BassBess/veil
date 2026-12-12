#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
python3 -c 'import sys; assert sys.version_info[:2]==(3,12)'
v="$PWD/research/phase7/.venv"
if [[ ! -e "$v/native" ]]; then python3 -m venv "$v/native"; fi
py="$v/native/bin/python"
"$py" -m pip install --require-hashes -r engines/python/requirements-linux-x86_64.lock
if [[ ! -e "$v/extra" ]]; then
    temp=$(mktemp -d "$v/new-extra.XXXXXXXX")
    "$py" -m pip install --only-binary=:all: --target "$temp" scikit-learn==1.9.0 scipy==1.18.1 Faker==40.21.0 intervaltree==3.2.1 sortedcontainers==2.4.0 numpy==2.4.6
    mv -T "$temp" "$v/extra"
fi
export PYTHONPATH="$PWD/research/phase75:$v/extra:$PWD/engines/python:$PWD/research/phase7/experiments"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 ORT_DISABLE_TELEMETRY=1
"$py" -m unittest test_phase75 test_phase75_campaign -v
