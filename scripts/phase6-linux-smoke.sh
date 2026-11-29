#!/usr/bin/env bash
# Run production WebKit in an isolated X11 display and a loopback-only network namespace.
set -euo pipefail
umask 077
if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo "Usage: $0 INSTALLED_PREFIX [ISOLATED_VERIFIED_CATALOG]" >&2
  exit 2
fi
for tool in bash bwrap curl ip node unshare Xvfb WebKitWebDriver tauri-driver; do
  command -v "$tool" >/dev/null || { echo "Required smoke tool is missing: $tool" >&2; exit 2; }
done
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
prefix=$(realpath -- "$1")
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
mkdir -m 700 -- "$stage/home" "$stage/run" "$stage/cache" "$stage/config" "$stage/data" "$stage/fixtures"
cp -- "$repo/scripts/phase6-native-smoke.mjs" "$stage/smoke.mjs"
printf 'Fictional Morgan Example\n' > "$stage/fixtures/input.txt"
scenario=manual
if [[ $# == 2 ]]; then
  catalog=$(realpath -- "$2")
  mkdir -p -- "$stage/data/com.tauri.dev"
  cp --reflink=auto -a -- "$catalog" "$stage/data/com.tauri.dev/privacy-engine"
  scenario=verified
fi

cat > "$stage/launch" <<LAUNCHER
#!/bin/sh
exec "$(command -v bwrap)" --unshare-pid --die-with-parent \
  --ro-bind /nix/store /nix/store --ro-bind /run/current-system /run/current-system \
  --ro-bind /bin /bin --ro-bind /etc /etc --ro-bind "$prefix" "$prefix" \
  --bind "$stage" "$stage" --ro-bind /tmp/.X11-unix /tmp/.X11-unix \
  --dev /dev --proc /proc --tmpfs /dev/shm --chdir "$stage" --setenv PATH /no-dev-tools \
  "$prefix/bin/veil" >"$stage/app.log" 2>&1
LAUNCHER
chmod 0700 "$stage/launch"

env -u DBUS_SESSION_BUS_ADDRESS -u WAYLAND_DISPLAY \
  HOME="$stage/home" XDG_DATA_HOME="$stage/data" XDG_CONFIG_HOME="$stage/config" \
  XDG_CACHE_HOME="$stage/cache" XDG_RUNTIME_DIR="$stage/run" GDK_BACKEND=x11 GSETTINGS_BACKEND=memory \
  WEBKIT_DISABLE_DMABUF_RENDERER=1 VEIL_WEBDRIVER=http://127.0.0.1:4444 \
  VEIL_XDOTOOL="$(command -v xdotool || true)" \
  unshare --user --map-root-user --net -- bash -euc '
    ip link set lo up
    test "$(ip -o link show | wc -l)" -eq 1
    test -z "$(ip route show default)"
    stage=$1
    Xvfb -displayfd 3 -screen 0 1400x940x24 -nolisten tcp -ac 3>"$stage/display" >"$stage/xvfb.log" 2>&1 &
    display_pid=$!
    driver_pid=
    trap '"'"'kill "$display_pid" ${driver_pid:+"$driver_pid"} 2>/dev/null || true'"'"' EXIT
    for i in {1..100}; do [[ -s $stage/display ]] && break; sleep .1; done
    export DISPLAY=":$(cat "$stage/display")"
    if [[ -n $VEIL_XDOTOOL ]]; then export VEIL_SMOKE_FIXTURES="$stage/fixtures"; fi
    tauri-driver --native-driver "$(command -v WebKitWebDriver)" >"$stage/driver.log" 2>&1 &
    driver_pid=$!
    for i in {1..100}; do curl -fsS "$VEIL_WEBDRIVER/status" >/dev/null 2>&1 && break; sleep .1; done
    if ! node "$stage/smoke.mjs" "$stage/launch" "$2"; then
      cat "$stage/driver.log" >&2
      if [[ -f $stage/app.log ]]; then cat "$stage/app.log" >&2; fi
      exit 1
    fi
  ' phase6-smoke "$stage" "$scenario"
