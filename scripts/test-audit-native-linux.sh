#!/usr/bin/env bash
# Run the fictional audit acceptance in native Linux WebKit and X11 dialogs.
set -euo pipefail
umask 077
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo"
application=$(realpath -- "${1:?Supply the debug app built with tauri/custom-protocol}")
export VEIL_DEV_PYTHON=${VEIL_DEV_PYTHON:-"$repo/engines/python/.venv/bin/python"}
stage=$(mktemp -d)
display_pid=
driver_pid=
cleanup() {
  [[ -z $driver_pid ]] || kill "$driver_pid" 2>/dev/null || true
  [[ -z $display_pid ]] || kill "$display_pid" 2>/dev/null || true
  rm -rf -- "$stage"
}
trap cleanup EXIT
mkdir -- "$stage"/{data,config,cache,run,tmp,fixtures,bin}
export XDG_DATA_HOME="$stage/data" XDG_CONFIG_HOME="$stage/config" XDG_CACHE_HOME="$stage/cache"
export XDG_RUNTIME_DIR="$stage/run" TMPDIR="$stage/tmp"
export GDK_BACKEND=x11 WEBKIT_DISABLE_DMABUF_RENDERER=1 GSETTINGS_BACKEND=memory
export VEIL_SMOKE_FIXTURES="$stage/fixtures" VEIL_XDOTOOL=$(command -v xdotool)
export VEIL_AUDIT_FAILING_OPENER=1
driver_port=${VEIL_AUDIT_DRIVER_PORT:-19444}
native_port=${VEIL_AUDIT_NATIVE_PORT:-19445}
export VEIL_WEBDRIVER="http://127.0.0.1:$driver_port"
printf '🧪 [PERSON_001] met Mira Vale.' >"$stage/fixtures/processed.txt"
printf '#!/bin/sh\nexit 1\n' >"$stage/bin/xdg-open"
chmod 700 "$stage/bin/xdg-open"
export PATH="$stage/bin:$PATH"
if [[ ${VEIL_AUDIT_ENABLE_PDF:-0} == 1 ]]; then
  export VEIL_AUDIT_LAYOUT_PDF="$stage/fixtures/source.pdf" VEIL_AUDIT_LAYOUT_OUTPUT="$stage/fixtures/processed.pdf"
  "$VEIL_DEV_PYTHON" -B - "$VEIL_AUDIT_LAYOUT_PDF" <<'PY'
import sys
import pymupdf
with pymupdf.open() as doc:
    doc.new_page().insert_text((55, 90), "Fictional Morgan Example")
    doc.new_page().insert_text((55, 90), "Fictional second page")
    doc.save(sys.argv[1])
PY
fi
if [[ ${VEIL_AUDIT_ENABLE_TABLE_FORMATS:-0} == 1 ]]; then
  "$VEIL_DEV_PYTHON" -B scripts/audit-format-fixtures.py create "$stage/fixtures"
fi
unset WAYLAND_DISPLAY DISPLAY XAUTHORITY
export DBUS_SESSION_BUS_ADDRESS="unix:path=$stage/no-bus" GIO_USE_VFS=local GTK_USE_PORTAL=0
Xvfb -displayfd 3 -screen 0 1400x940x24 -nolisten tcp -ac 3>"$stage/display" >"$stage/xvfb.log" 2>&1 &
display_pid=$!
for _ in {1..100}; do
  [[ ! -s $stage/display ]] || break
  kill -0 "$display_pid"
  sleep .1
done
export DISPLAY=":$(cat "$stage/display")"
tauri-driver --port "$driver_port" --native-port "$native_port" --native-host 127.0.0.1 \
  --native-driver "$(command -v WebKitWebDriver)" >"$stage/driver.log" 2>&1 &
driver_pid=$!
for _ in {1..100}; do
  curl -fsS "$VEIL_WEBDRIVER/status" >/dev/null 2>&1 && break
  kill -0 "$driver_pid"
  sleep .1
done
if ! timeout 120 node scripts/audit-native-acceptance.mjs "$application"; then
  cat "$stage/driver.log" "$stage/xvfb.log" >&2
  exit 1
fi
if [[ ${VEIL_AUDIT_ENABLE_PDF:-0} == 1 ]]; then
  "$VEIL_DEV_PYTHON" -B - "$stage/fixtures" <<'PY'
from pathlib import Path
import sys
import pymupdf
folder = Path(sys.argv[1])
with pymupdf.open(folder / "source.pdf") as original, pymupdf.open(folder / "processed.pdf") as saved:
    assert len(saved) == 2 and "Morgan Example" in original[0].get_text()
    assert "[ANON: PERSON_001]" in saved[0].get_text()
    assert all("Morgan Example" not in page.get_text() for page in saved)
    for n, page in enumerate(saved, 1):
        scale = min(2.0, 1200 / max(page.rect.width, page.rect.height))
        png = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).tobytes("png")
        assert png == (folder / f"preview-{n}.png").read_bytes()
print("Saved PDF independently reopened and both pages matched the preview PNGs")
PY
fi
if [[ ${VEIL_AUDIT_ENABLE_TABLE_FORMATS:-0} == 1 ]]; then
  "$VEIL_DEV_PYTHON" -B scripts/audit-format-fixtures.py verify "$stage/fixtures"
fi
