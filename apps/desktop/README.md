# Veil Desktop

The desktop application uses React and TypeScript with Tauri. Rust owns
document, export, Vault and Office operations. Python handles document
formats and offline detection. See the [development setup](../../README.md)
for native libraries and Python environment setup.

From `apps/desktop`, run `npm ci` followed by `npm exec -- tsc -b`,
`npm run lint`, `node --test tests/*.test.mjs`, and `npm run build`.
`npm run dev:desktop` serves the frontend. Native commands need the Tauri
application or the fictional desktop responses in the test harness.

From the repository root, run `bash scripts/test-desktop-browser.sh` with
Firefox, Node 22 or newer, and the installed npm dependencies. Set
`VEIL_TEST_FIREFOX` to a specific Firefox binary if needed. The harness
starts a temporary Firefox profile and local Vite server and runs both
browser scenarios. `scripts/test-rust-selection.sh publication_preview_tests --locked`
runs the portable Office store fixture and rejects empty test selection.

The [audit implementation report](../../docs/PROJECT_AUDIT_REMAINING_IMPLEMENTATION.md)
records the platform and packaging acceptance steps.
