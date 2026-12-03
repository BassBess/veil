# Phase 6 and 6.1 packaging, isolated tests, and recovery

## NixOS x86_64 install tree

Use the repository's pinned NixOS toolchain and a new destination outside the checkout.

```sh
bash scripts/package-phase6-linux.sh /absolute/path/to/new-veil-install
cd /absolute/path/to/new-veil-install
sha256sum -c share/veil/installed-files.sha256
./bin/veil
```

The optional second argument is a wheelhouse containing the artifacts selected in `engines/python/requirements-linux-x86_64.lock`. The script can fetch the pinned wheels from PyPI. npm and Cargo use checked-in locks in a staged checkout. `VEIL_BUILD_CACHE` can supply a reusable Cargo target directory. The package installs a clean environment and includes the Python modules and JSON catalogs. The executable resolves that runtime relative to its own path. Tauri CLI bundling rejects the existing `com.tauri.dev` identifier, so the script builds the production custom-protocol binary directly with Cargo. [Tauri configuration](https://v2.tauri.app/reference/config/) · [Python virtual environments](https://docs.python.org/3.12/library/venv.html)

Keep the installation prefix and its `runtime-dependencies` Nix store root together. The manifest records input hashes, locks, a runtime closure and installed-file checksums. The install tree uses system dependencies from the pinned Nix store. For updates, install a new prefix and close other versions before reopening the same data. Removing the prefix and its GC root leaves user data independent. Phase 5 cannot read catalog schema 4. Phase 6 and older clients ignore the Phase 6.1 model leases. Close every Veil process and outstanding download before switching versions. Do not delete lock files while cooperating processes use the catalog. Rollback requires a matching backup of the earlier model catalog.

The package includes desktop document, structured and ONNX dependencies. The structured core also uses spaCy's blank tokenizer and Presidio recognizers. Release on NixOS requires unprivileged Bubblewrap namespaces for Python workers. The application launcher uses its pinned Nix runtime, with no development interpreter override. Choose a local owner-controlled prefix with at least 1 GiB free for the default tree plus space for build dependencies and the Nix closure. The prefix contains no model weights.

## Optional GLiNER CPU runtime

Install the optional runtime into the same prefix while Veil is closed. The installer uses the packaged CPython 3.12.15 ABI and separate environment. Allow at least 2.5 GB of free space for the environment and temporary wheels. The optional weights use additional catalog storage. Omit the wheelhouse to fetch hashed dependencies from the explicit PyPI and PyTorch CPU indexes. Supply a verified local wheelhouse for an offline install.

```sh
bash /absolute/path/to/veil-install/share/veil/install-phase6-1-gliner.sh \
  /absolute/path/to/veil-install /absolute/path/to/verified-wheelhouse
cd /absolute/path/to/veil-install
sha256sum -c share/veil/installed-files.sha256
(cd lib/veil/gliner && sha256sum -c installed-files.sha256)
./bin/veil
```

The installer creates the venv at its final path, runs `pip check`, verifies CPU Torch and the pinned imports, and records the lock, package provenance and checksums. Atomic publication of the `lib/veil/gliner` link makes the runtime discoverable. An interrupted installer may leave an unpublished `gliner-cp312` directory. Close Veil and preserve that directory for diagnosis before retrying in a fresh prefix. Keep the same prefix path for installed venvs and retain its Nix GC root. To remove the optional runtime, close Veil, remove the `gliner` link and remove the optional environment directory. The default engine remains available. Optional source models remain explicit downloads/imports.

The GLiNER runtime is a private experimental package with unresolved Transformers advisories. The pinned checkpoint loader uses local verified data and the worker runs offline in a read-only catalog mount. These constraints do not establish advisory clearance. The release package omits the legacy spaCy language bundles and the Stanza Arabic assets. Use the isolated [legacy setup](multilingual-detection.md) for those paths. Out-of-prefix developer overrides are accepted only in debug builds. Public redistribution requires the owner's license and notice decision.

On Windows and macOS, build and test on native runners. The source build uses `npm ci && npm run build` in `apps/desktop` and `cargo build --locked --release --features tauri/custom-protocol --bin app` in `src-tauri`. The resolver expects a trusted runtime in `../lib/veil/engine` relative to the executable, with `Scripts/python.exe` on Windows and `bin/python` on macOS. Native installers must stage that verified runtime or adapt the resolver to signed application resources while preserving app data. Installer, WebView, native authentication, signing and notarization validation remain platform release gates.

## Automated checks

Use the pinned shell and a disposable checkout or source copy with `npm ci` under `apps/desktop`. Provision a new Python 3.12 venv from a verified offline wheelhouse containing both locks. The test overlay adds PyMuPDF for independent PDF inspection, the existing spaCy language bundles, and Stanza with CPU Torch. The release runtime uses the default lock. Keep the copied Arabic fixtures outside the installed model library.

```sh
python -m venv "$test_root/venv"
"$test_root/venv/bin/python" -m pip install --no-index --require-hashes \
  --find-links "$verified_wheelhouse" \
  -r engines/python/requirements-linux-x86_64.lock \
  -r engines/python/requirements-test-linux-x86_64.lock
```

Debug Rust uses the same absolute `VEIL_DEV_PYTHON`. The runner assigns private XDG and temporary roots, selects the pinned fonts, makes Bubblewrap available, and checks package imports and actual rendering. Each check prints its exit status and the other groups continue if one fails. Pass `--source-only` to skip Python and Rust integration tests. The timing benchmark is separate. An optional `CARGO_TARGET_DIR` can point to a reusable disposable directory.

```sh
VEIL_DEV_PYTHON=/isolated/test-venv/bin/python \
VEIL_STANZA_DIR=/isolated/copied-arabic-fixtures \
  nix develop .#nixos-x11 --command bash scripts/test-phase6-1.sh
```

For native smoke, supply `tauri-driver`, `WebKitWebDriver`, `Xvfb` or `weston`, `bwrap`, `ip`, `curl`, `node` and optional `xdotool` on the test PATH. Wayland smoke uses headless Weston with GTK explicitly set to Wayland and checks for actual Wayland protocol activity. The harness removes the checkout from the application's mounted filesystem. The standard harness additionally uses a loopback-only network namespace for the full app. For the mixed profile use the production-worker test mode. It keeps the filesystem mounts and private display but omits the extra root-mapped network namespace, which otherwise prevents the optional worker from creating its nested sandbox on the tested host. The WebDriver servers still bind only loopback. Production workers enforce their own network isolation in both modes. The optional second smoke argument is an authorized disposable copy of a verified model catalog. Use copies or copy-on-write reflinks for weights.

```sh
VEIL_SMOKE_BACKEND=x11 bash scripts/phase6-linux-smoke.sh /absolute/path/to/veil-install
VEIL_SMOKE_BACKEND=wayland bash scripts/phase6-linux-smoke.sh \
  /absolute/path/to/veil-install /private/disposable/verified-catalog
VEIL_SMOKE_BACKEND=wayland VEIL_SMOKE_SCENARIO=mixed VEIL_SMOKE_TEST_PRODUCTION_WORKERS=1 \
  bash scripts/phase6-linux-smoke.sh \
  /absolute/path/to/veil-install /private/disposable/verified-catalog
```

For cohort parity, reuse the source rows, request IDs, recipe, and reference ranges described in the [Phase 5 report](phase5-semantic-correctness.md#reproducibility). Compare request status and ordered start, end and category tuples. Keep individual offsets and cohort rows private.

## Manual GUI smoke

From the current Wayland desktop, the following launcher connects only to the existing Wayland socket and gives the test app separate owner-only data, configuration, cache and runtime directories. Omit the optional catalog for manual review with no installed models.

```sh
bash scripts/phase6-1-wayland-manual.sh /absolute/path/to/veil-install \
  /private/disposable/verified-catalog
```

Check native window sizing, Arabic direction and selection, the open and save dialogues, zero-selection confirmation, cancellation, and output with the commands below. The headless Wayland smoke does not drive native file dialogues.

1. In Anonymize, choose **Review manually**, select a fictional name, add a category, accept the occurrence and process. Use a repeated name to check that the unreviewed occurrence remains visible and appears in the known-value check. Edit the source and verify the old preview becomes unavailable.
2. Save a new TXT, PDF and text-derived DOCX. Inspect the extracted output. Import a fictional Word fixture and verify that formatting-preserving export asks about the retained source package. Cancel a save and verify the destination stays unchanged. If you select the import as the destination, expect Veil to refuse it.
3. Create a disposable passphrase Vault, pseudonymize fictional text, and verify integrity under **Vault & Security**. Lock, try the wrong passphrase, reopen, and compare the exact restored text. Check that a second project has separate mappings and history.
4. After explicit verified model installation into isolated app data, choose Veil Default v1 and run it with the test network disconnected. Cancel a long request and retry a short one.
5. In unlocked document history, select one of two occurrences with the same token and compare the preview with the original and processed texts. Navigate away or lock and verify the preview closes. Check the selector below the Pseudonymization introduction at different window widths.

## Quiescent encrypted backup and recovery

1. Lock and exit every Veil window before copying files. Keep the app closed. Preserve `identities.vault`, the accompanying `identities.sqlcipher` directory and any `identities.vault.legacy-recovery`. If an interrupted run left a journal, preserve the whole structure as found for isolated recovery.
2. Use a private destination with owner-only access. Keep the bootstrap and its UUID-matching encrypted `vault.db` together. A full generation-directory copy preserves orphan evidence. Save the current copy before trying another recovery. Keep passphrases and backups protected.
3. Restore files under the existing app-data identifier in a new isolated directory. Unlock with the original credential, run **Verify Vault integrity**, and compare known history and project mappings. Account/system backups depend on the native account environment. A passphrase change replaces the bootstrap wrapping, so retain matched bootstrap and generation copies with the relevant credential.
4. Preserve damaged and unknown files. Unlock fails closed on a missing or mismatched generation. Reset deliberately replaces saved data. Recovery requires the applicable passphrase or native key. [SQLite corruption guidance](https://sqlite.org/howtocorrupt.html) · [SQLCipher API](https://www.zetetic.net/sqlcipher/sqlcipher-api/)

SQLCipher schema 3 migrates on unlock and adds occurrence history. Keep the matching pre-upgrade encrypted backup for an older binary. Opening the newer schema with the older binary and merging edits across generations are unsupported. Restoration returns canonical text after import normalization. Earlier records retain full restoration without occurrence details.

## Model library recovery

Close all Veil instances before copying the model catalog for diagnosis. Keep the database and its sidecars with the catalog and model directories. Never use an open SQLite file copy as a backup. Reopening with Phase 6.1 checks the staged ownership marker and attempts only nonblocking abandoned-stage cleanup. Unknown objects should be preserved. A failed verified install can be repeated to verify and reuse a complete orphan. For an interrupted repair, unload the model, explicitly authorize repair, and retry the same pinned revision. A committed removal may leave recoverable bytes even when its cleanup was interrupted.

A killed export can leave an owner-only temporary processed file in the chosen destination directory. Verify the destination and review any interrupted output with the app closed. An interrupted first Vault publication can leave an encrypted generation without a bootstrap. Preserve it and its sibling files. Veil refuses to initialize over that recovery state.
