#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
python3 - <<'PY'
from pathlib import Path
import json,hashlib,subprocess
paths=subprocess.check_output(['git','ls-files','-z']).decode().strip('\0').split('\0')
for name in paths:
    p=Path(name)
    if name.startswith('research/') and set(p.parts)&{'assets','.venv','private-cache','artifacts','upstream'}:
        raise SystemExit('Private path in index '+name)
    if p.suffix=='.py': compile(p.read_bytes(),name,'exec')
    if p.suffix=='.json' and name.startswith('research/'):json.loads(p.read_bytes())
a=json.loads(Path('research/phase75/aggregate.json').read_bytes())
assert a['frozen_manifest_sha256']==hashlib.sha256(Path('research/phase75/frozen-manifest.json').read_bytes()).hexdigest()
print('Checked indexed sources and historical manifest link')
PY
node --test apps/desktop/tests/*.test.mjs
