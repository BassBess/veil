#!/usr/bin/env bash
# Run production WebKit on a disposable X11 or native Wayland display.
set -euo pipefail
umask 077
if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo "Usage: $0 INSTALLED_PREFIX [ISOLATED_VERIFIED_CATALOG]" >&2
  exit 2
fi
backend=${VEIL_SMOKE_BACKEND:-x11}
case "$backend" in
  x11) compositor=Xvfb ;;
  wayland) compositor=weston ;;
  *) echo "Choose x11 or wayland for VEIL_SMOKE_BACKEND." >&2; exit 2 ;;
esac
for tool in bash bwrap curl ip node unshare "$compositor" WebKitWebDriver tauri-driver; do
  command -v "$tool" >/dev/null || { echo "Required smoke tool is missing: $tool" >&2; exit 2; }
done
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
prefix=$(realpath -- "$1")
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
mkdir -m 700 -- "$stage/home" "$stage/run" "$stage/cache" "$stage/config" "$stage/data" "$stage/fixtures"
cp -- "$repo/scripts/phase6-native-smoke.mjs" "$stage/smoke.mjs"
printf 'Fictional Morgan Example\n' > "$stage/fixtures/input.txt"
printf 'Synthetic unsupported data artifact\n' > "$stage/fixtures/fixture.gguf"
cat > "$stage/fixtures/profile.json" <<'JSON'
{"schema":1,"name":"Fictional imported profile","policy":"static","legacy_nlp":false,"languages":["en"],"steps":[{"component":"exact-span","capability":"detection_fusion"},{"component":"veil-ranking","capability":"entity_ranking"}],"budget":{}}
JSON
scenario=${VEIL_SMOKE_SCENARIO:-manual}
if [[ $# == 2 ]]; then
  catalog=$(realpath -- "$2")
  mkdir -p -- "$stage/data/com.tauri.dev"
  cp --reflink=auto -a -- "$catalog" "$stage/data/com.tauri.dev/privacy-engine"
  scenario=${VEIL_SMOKE_SCENARIO:-verified}
fi

cat > "$stage/launch" <<LAUNCHER
#!/bin/sh
printf '%s\n' "\$\$" >"$stage/app-launcher.pid"
exec "$(command -v bwrap)" --unshare-pid --die-with-parent \
  --ro-bind /nix/store /nix/store --ro-bind /run/current-system /run/current-system \
  --ro-bind /bin /bin --ro-bind /etc /etc --ro-bind "$prefix" "$prefix" \
  --bind "$stage" "$stage" --ro-bind /tmp/.X11-unix /tmp/.X11-unix \
  --dev /dev --proc /proc --tmpfs /dev/shm --chdir "$stage" --setenv PATH /no-dev-tools \
  "$prefix/bin/veil" >"$stage/app.log" 2>&1
LAUNCHER
chmod 0700 "$stage/launch"

# The ordinary host-mode smoke still filesystem-isolates the app and tests its
# production worker isolation. It avoids one extra root-mapped user namespace.
network=(unshare --user --map-root-user --net --)
driver_port=4444
native_port=4445
if [[ ${VEIL_SMOKE_TEST_PRODUCTION_WORKERS:-0} == 1 ]]; then
  network=()
  driver_port=${VEIL_SMOKE_DRIVER_PORT:-14444}
  native_port=${VEIL_SMOKE_NATIVE_PORT:-14445}
fi

env -u DBUS_SESSION_BUS_ADDRESS -u WAYLAND_DISPLAY -u DISPLAY -u XAUTHORITY \
  HOME="$stage/home" XDG_DATA_HOME="$stage/data" XDG_CONFIG_HOME="$stage/config" \
  XDG_CACHE_HOME="$stage/cache" XDG_RUNTIME_DIR="$stage/run" GDK_BACKEND="$backend" GSETTINGS_BACKEND=memory \
  WEBKIT_DISABLE_DMABUF_RENDERER=1 VEIL_WEBDRIVER="http://127.0.0.1:$driver_port" \
  VEIL_SMOKE_DRIVER_PORT="$driver_port" VEIL_SMOKE_NATIVE_PORT="$native_port" \
  VEIL_SMOKE_TEST_PRODUCTION_WORKERS="${VEIL_SMOKE_TEST_PRODUCTION_WORKERS:-0}" \
  VEIL_SMOKE_RUNTIME_PROFILE="${VEIL_SMOKE_RUNTIME_PROFILE:-default}" \
  VEIL_SMOKE_BINARY="$prefix/bin/veil-bin" VEIL_SMOKE_STAGE="$stage" \
  VEIL_XDOTOOL="$(command -v xdotool || true)" \
  "${network[@]}" bash -euc '
    if [[ $VEIL_SMOKE_TEST_PRODUCTION_WORKERS != 1 ]]; then
      ip link set lo up
      test "$(ip -o link show | wc -l)" -eq 1
      test -z "$(ip route show default)"
    fi
    stage=$1
    if [[ $GDK_BACKEND == wayland ]]; then
      weston --backend=headless --no-config --renderer=pixman --width=1400 --height=940 \
        --socket=veil-smoke --log="$stage/weston.log" >"$stage/compositor.log" 2>&1 &
      display_pid=$!
      export WAYLAND_DISPLAY=veil-smoke WAYLAND_DEBUG=client
    else
      Xvfb -displayfd 3 -screen 0 1400x940x24 -nolisten tcp -ac 3>"$stage/display" >"$stage/xvfb.log" 2>&1 &
      display_pid=$!
      if [[ -n $VEIL_XDOTOOL ]]; then export VEIL_SMOKE_FIXTURES="$stage/fixtures"; fi
    fi
    driver_pid=
    trap '"'"'kill "$display_pid" ${driver_pid:+"$driver_pid"} 2>/dev/null || true'"'"' EXIT
    for i in {1..100}; do
      [[ -S $XDG_RUNTIME_DIR/veil-smoke || -s $stage/display ]] && break
      kill -0 "$display_pid" || exit 1
      sleep .1
    done
    if [[ $GDK_BACKEND == x11 ]]; then export DISPLAY=":$(cat "$stage/display")"; fi
    tauri-driver --port "$VEIL_SMOKE_DRIVER_PORT" --native-port "$VEIL_SMOKE_NATIVE_PORT" \
      --native-host 127.0.0.1 --native-driver "$(command -v WebKitWebDriver)" >"$stage/driver.log" 2>&1 &
    driver_pid=$!
    for i in {1..100}; do
      kill -0 "$driver_pid" || exit 1
      curl -fsS "$VEIL_WEBDRIVER/status" >/dev/null 2>&1 && break
      sleep .1
    done
    if ! node "$stage/smoke.mjs" "$stage/launch" "$2"; then
      cat "$stage/driver.log" >&2
      if [[ -f $stage/app.log ]]; then cat "$stage/app.log" >&2; fi
      exit 1
    fi
    if [[ $GDK_BACKEND == wayland ]]; then
      if ! grep -Eq "wl_display[@#][0-9]+" "$stage/app.log"; then
        echo "No Wayland protocol activity was observed." >&2
        exit 1
      fi
      printf "%s\n" "Native Wayland protocol activity verified"
    fi
    if [[ -n ${VEIL_SMOKE_KEEP:-} ]]; then cp -a "$stage/fixtures/input.txt" "$stage/fixtures"/reviewed.* "$VEIL_SMOKE_KEEP/"; fi
  ' phase6-smoke "$stage" "$scenario"
