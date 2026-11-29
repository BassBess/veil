#!/usr/bin/env bash
# Launch a packaged Veil in the current GUI with disposable app data.
set -euo pipefail
umask 077
[[ $# -ge 1 && $# -le 2 ]] || { echo "Usage: $0 INSTALL_PREFIX [DISPOSABLE_VERIFIED_CATALOG]" >&2; exit 2; }
: "${WAYLAND_DISPLAY:?Run from the Wayland session under test.}"
: "${XDG_RUNTIME_DIR:?Wayland session runtime directory is missing.}"
socket=$WAYLAND_DISPLAY
[[ $socket == /* ]] || socket="$XDG_RUNTIME_DIR/$socket"
[[ -S $socket ]]
prefix=$(realpath -- "$1")
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
mkdir -- "$scratch"/{home,data,config,cache,run}
if [[ $# == 2 ]]; then
  mkdir -p -- "$scratch/data/com.tauri.dev"
  cp --reflink=auto -a -- "$(realpath -- "$2")" "$scratch/data/com.tauri.dev/privacy-engine"
fi
cd "$scratch"
env -u DISPLAY -u XAUTHORITY -u DBUS_SESSION_BUS_ADDRESS \
  -u VEIL_DEV_PYTHON -u VEIL_DEV_GLINER_PYTHON \
  HOME="$scratch/home" XDG_DATA_HOME="$scratch/data" XDG_CONFIG_HOME="$scratch/config" \
  XDG_CACHE_HOME="$scratch/cache" XDG_RUNTIME_DIR="$scratch/run" WAYLAND_DISPLAY="$socket" \
  GDK_BACKEND=wayland GSETTINGS_BACKEND=memory "$prefix/bin/veil"
