#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo/apps/desktop"
stage=$(mktemp -d)
vite=
browser=
cleanup() {
  [[ -z $vite ]] || kill "$vite" 2>/dev/null || true
  [[ -z $browser ]] || kill "$browser" 2>/dev/null || true
  rm -rf -- "$stage"
}
trap cleanup EXIT
browser_bin=${VEIL_TEST_FIREFOX:-firefox}
vite_port=${VEIL_TEST_VITE_PORT:-5178}
browser_port=${VEIL_TEST_BIDI_PORT:-9423}
export VEIL_BROWSER_TEST_URL="http://127.0.0.1:$vite_port"
export VEIL_BROWSER_TEST_BIDI="ws://127.0.0.1:$browser_port/session"
./node_modules/.bin/vite --host 127.0.0.1 --port "$vite_port" --strictPort >"$stage/vite.log" 2>&1 &
vite=$!
mkdir -- "$stage/profile"
"$browser_bin" --headless --no-remote --profile "$stage/profile" --remote-debugging-port "$browser_port" about:blank >"$stage/firefox.log" 2>&1 &
browser=$!
ready=false
for _ in {1..100}; do
  if ! kill -0 "$browser" "$vite" 2>/dev/null; then break; fi
  if curl -fs "$VEIL_BROWSER_TEST_URL/" >/dev/null && (exec 3<>"/dev/tcp/127.0.0.1/$browser_port") 2>/dev/null; then
    ready=true
    break
  fi
  sleep 0.2
done
if [[ $ready != true ]]; then
  cat "$stage/vite.log" "$stage/firefox.log" >&2
  exit 1
fi
timeout 160 node --test --test-concurrency=1 "tests/settings.browser.mjs" "tests/documentWorkspace.browser.mjs"
