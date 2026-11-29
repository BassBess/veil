# Phase 6 packaging, isolated tests, and recovery

## NixOS x86_64 install tree

Use the repository's pinned NixOS toolchain and a new destination outside the checkout.

```sh
bash scripts/package-phase6-linux.sh /absolute/path/to/new-veil-install
cd /absolute/path/to/new-veil-install
sha256sum -c share/veil/installed-files.sha256
./bin/veil
```

The optional second argument is a wheelhouse containing the artifacts selected in `engines/python/requirements-linux-x86_64.lock`. The script can fetch the pinned wheels from PyPI. npm and Cargo use checked-in locks in a staged checkout. `VEIL_BUILD_CACHE` can supply a reusable Cargo target directory. The package installs a clean environment and includes the Python modules and JSON catalogs. The executable resolves that runtime relative to its own path. Tauri CLI bundling rejects the existing `com.tauri.dev` identifier, so the script builds the production custom-protocol binary directly with Cargo. [Tauri configuration](https://v2.tauri.app/reference/config/) · [Python virtual environments](https://docs.python.org/3.12/library/venv.html)

Keep the installation prefix and its `runtime-dependencies` Nix store root together. The manifest records input hashes, locks, a runtime closure and installed-file checksums. The install tree uses system dependencies from the pinned Nix store. For updates, install a new prefix and close other versions before reopening the same data. Removing the prefix and its GC root leaves user data independent. Phase 5 cannot read catalog schema 4. Rollback requires a matching backup of the earlier model catalog.

The package includes desktop document, structured and ONNX dependencies. The structured core also uses spaCy's blank tokenizer and Presidio recognizers. Legacy neural assets, PyTorch, Stanza and GLiNER remain optional in development. ONNX requires tokenizer 0.23.3 and GLiNER pins 0.22.2. A co-installable optional release runtime remains open. Use an isolated development runtime and the existing [multilingual setup](multilingual-detection.md) and [model integration](phase4-model-integration.md) guides for those profiles. Release licensing and notices require a decision before redistribution. Model weights remain explicit downloads/imports.

On Windows and macOS, build and test on native runners. The source build uses `npm ci && npm run build` in `apps/desktop` and `cargo build --locked --release --features tauri/custom-protocol --bin app` in `src-tauri`. The resolver expects a trusted runtime in `../lib/veil/engine` relative to the executable, with `Scripts/python.exe` on Windows and `bin/python` on macOS. Native installers must stage that verified runtime or adapt the resolver to signed application resources while preserving app data. Installer, WebView, native authentication, signing and notarization validation remain platform release gates.

## Automated checks

Install the repository development requirements and WeasyPrint's system libraries. Debug builds accept an absolute `VEIL_DEV_PYTHON` for a trusted isolated test environment. Legacy integration tests require the existing legacy language fixtures. The test script creates separate XDG data, cache and configuration roots.

```sh
nix develop .#nixos-x11 --command bash scripts/test-phase6.sh
```

For native smoke, supply `tauri-driver`, `WebKitWebDriver`, `Xvfb`, `bwrap`, `ip`, `curl`, `node` and optional `xdotool` on the test PATH. The application runs in a filesystem with the checkout absent and a loopback-only network namespace. The test driver uses loopback. The optional second smoke argument is an authorized disposable copy of a verified model catalog. Use copies or copy-on-write reflinks for weights.

```sh
bash scripts/phase6-linux-smoke.sh /absolute/path/to/veil-install
bash scripts/phase6-linux-smoke.sh /absolute/path/to/veil-install /private/disposable/verified-catalog
```

For cohort parity, reuse the source rows, request IDs, recipe, and reference ranges described in the [Phase 5 report](phase5-semantic-correctness.md#reproducibility). Compare request status and ordered start, end and category tuples. Keep individual offsets and cohort rows private.

## Manual GUI smoke

Set XDG configuration, data and cache to new owner-only temporary directories.

1. In Anonymize, choose **Review manually**, select a fictional name, add a category, accept the occurrence and process. Use a repeated name to check that the unreviewed occurrence remains visible and appears in the known-value check. Edit the source and verify the old preview becomes unavailable.
2. Save a new TXT, PDF and text-derived DOCX. Inspect the extracted output. Import a fictional Word fixture and verify that formatting-preserving export asks about the retained source package. Cancel a save and verify the destination stays unchanged. If you select the import as the destination, expect Veil to refuse it.
3. Create a disposable passphrase Vault, pseudonymize fictional text, and verify integrity under **Vault & Security**. Lock, try the wrong passphrase, reopen, and compare the exact restored text. Check that a second project has separate mappings and history.
4. After explicit verified model installation into isolated app data, choose Veil Default v1 and run it with the test network disconnected. Cancel a long request and retry a short one.

## Quiescent encrypted backup and recovery

1. Lock and exit every Veil window before copying files. Keep the app closed. Preserve `identities.vault`, the accompanying `identities.sqlcipher` directory and any `identities.vault.legacy-recovery`. If an interrupted run left a journal, preserve the whole structure as found for isolated recovery.
2. Use a private destination with owner-only access. Keep the bootstrap and its UUID-matching encrypted `vault.db` together. A full generation-directory copy preserves orphan evidence. Save the current copy before trying another recovery. Keep passphrases and backups protected.
3. Restore files under the existing app-data identifier in a new isolated directory. Unlock with the original credential, run **Verify Vault integrity**, and compare known history and project mappings. Account/system backups depend on the native account environment. A passphrase change replaces the bootstrap wrapping, so retain matched bootstrap and generation copies with the relevant credential.
4. Preserve damaged and unknown files. Unlock fails closed on a missing or mismatched generation. Reset deliberately replaces saved data. Recovery requires the applicable passphrase or native key. [SQLite corruption guidance](https://sqlite.org/howtocorrupt.html) · [SQLCipher API](https://www.zetetic.net/sqlcipher/sqlcipher-api/)
