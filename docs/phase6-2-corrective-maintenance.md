# Phase 6.2 corrective maintenance

## Summary

Veil uses a single engine status snapshot across the desktop. Newly saved pseudonymized documents have an encrypted occurrence ledger and support selective restoration previews. Existing Vault history still supports full restoration. The document reference rule recognizes additional labeled document and contract references in all four supported languages. PDF extraction applies earlier work limits and inspects image metadata. Fresh bidirectional PDF export verifies ordered visual text against layout from the canonical source.

The work started on `fix/realworld-detection-hardening` at `a3c700819498b1cb3c6e1f63d29ddb10a3a99e51`. The staging area was empty. The checkout contained the owner's unstaged `App.tsx` and `App.css` toolbar edits and six untracked prompts. The existing score grid and toolbar placement were preserved. HEAD and the staging area remain as they started. The live Vault, installed models, active user profile, live venv and research worktree were outside the test setup. All profiles used for verification belonged to disposable catalogs.

## Test environment and audit baseline

The pre-Phase 7 archive checksum verified. The archive recorded six missing-environment PDF errors. The unchanged source passed those cases with the pinned dependencies. All five named Python cases and the Rust `native_export_bridge_returns_a_real_pdf` case passed in the provisioned baseline. The warning and missing-glyph assertions retained their original behavior.

The Nix shell selected Nixpkgs `02c087f3fe673c9e317f206a627cb6b910336dbe`, CPython 3.12.15, Rust 1.99.0, and Node 22.23.3. The default Python lock supplied Pillow 13.0.0, WeasyPrint 70.0, pypdf 6.21.4, and ONNX Runtime 1.32.0. PyMuPDF 1.26.7 and legacy language dependencies came from the test overlay. The interpreter used by the Rust bridge was the same isolated interpreter used for Python. The preflight checked imports, pip consistency and rendering with the pinned Nix fonts. The opt-in GLiNER environment used the separate hashed lock.

| Unmodified baseline check | Result |
| --- | --- |
| Python | 203 passed, exit 0 |
| Rust | 98 passed, exit 0. SQLCipher timing benchmark filtered |
| Node | 29 passed, exit 0 |
| ESLint, TypeScript and Vite build | Each exit 0 |
| Dependency and renderer preflight | Exit 0 |
| Archived replay | 763 matched core requests and 59 matched fictional requests, exit 0 |

The earlier sanitized Phase 6 and Phase 6.1 evidence remains historical. Current raw logs, disposable build and model fixtures, and the initial git diff are private. The separate verification archive contains aggregate counts and findings with document contents, private paths and individual offsets omitted.

## Implementation by package

| Area | Changed files and decisions |
| --- | --- |
| Desktop status and review | `App.tsx`, `EnginePanel.tsx`, `engineStatus.ts`, `useEngineStatus.ts` share a status snapshot and bounded retry schedule. A generation invalidates older reads around mutations and detection. The UI guards new detection against stale configuration and leaves manual review and in-progress cancellation available. Download progress continues off-screen while a job runs and completion requests one status refresh. `engine.rs` adds a typed contended read while retaining the existing worker lock, deadlines and configuration API. |
| Encrypted history | `database/migrations/002_occurrence_ledger.sql`, `connection.rs`, `repository.rs`, `legacy_migration.rs` and `occurrences.rs` add schema 3. The rendered plan and actual allocation produce source and output scalar ranges, exact spelling, token, category, link-group representative and historical mapping ID. The complete ledger commits alongside history and counters. `protection.rs` and `lib.rs` register authenticated commands. |
| History UI | `HistoryRestoration.tsx` and `App.tsx` show up to 25 source occurrences per page. A selected ordinal restores a single occurrence even when its token is reused. Closing, lock, project changes and navigation discard the view. The read-only preview has no protected export authorization. |
| Rules and identity | `document_references.py` extends explicit EN, FR, ES and AR cues and supports a schema of short series plus year plus serial. Public citations, dimensions, versions and unsupported shapes continue through the normal exclusions. `identity_links.rs` deduplicates equivalent organization spellings, recognizes a nearby uniquely matching reviewed given name, and preserves ambiguity and confirmed-split guards. The review UI explains proposal reasons and pending decisions. |
| PDF | `document_parser.py` applies pypdf configuration in a bounded extraction scope. A page/Form traversal checks invoked resources and detects image metadata without pixel decoding. Attachments remain outside extracted text. Parser recovery warnings are content-free. `pdf_export.py` compares visual clusters per laid-out box/page to text objects decoded from the PDF. Logical box text is checked separately against the canonical source. |
| Tools and inventory | `flake.nix`, `scripts/test-phase6{,-1}.sh`, the test overlay lock, desktop npm lock, smoke and replay scripts, and `phase6-2-runtime-probe.py` make preflight, independent checks and runtime measurements reproducible. The only production-related dependency edit was to the desktop development lock for cross-spawn. |

Status currently distinguishes initial load, advertised detection or model work, waiting for a read, stale status, real errors and readiness. The UI performs at most five attempts per refresh. An overlapping refresh waits behind the in-flight read and discards the earlier generation on completion. There is one backend worker lock for both detection and model operations. The status read returns a typed busy result for transient contention and leaves real errors visible. A private IPC client can still request the original configuration status action.

Association data is historical. A grouped alias can use a different approved category from its representative, and every row stores the category it was actually processed under. Mapping deletion leaves the group and token recorded. A separately allocated occurrence keeps its token without a live mapping. Older records have no ordinal history. Full restore uses the saved canonical string, including its saved line breaks. Source file bytes, hidden parts and original formatting are outside that contract.

PDF bounds include 32 MiB for declared and selected decoded streams, 100 MiB cumulative decoded page/Form bytes, 500,000 traversed operations, 500 pages, and Form depth and invocation limits. pypdf can allocate metadata, font structures and decoder intermediates outside those counters. Its filter limits and the existing Linux document worker address-space, CPU and wall-time limits continue to apply. Fresh export elides whitespace used for layout and directional controls during verification. Ordered verification is bound to the pinned renderer and extractor. Other PDF viewers can return a different logical copy order. If the visual sequence cannot be verified, export recommends TXT or text-derived DOCX. The renderer and parser changes preserve the existing fresh/formatting-preserving Word distinction.

## Detection evidence

Before and after both matched 822/822 archived request statuses and 822/822 ordered offset and category sequences. The archive has ranges and categories without confidence values. The optional parity fixture separately matched 8 requests and 23 spans, including confidence with maximum absolute difference 0 at tolerance 0.000001. It forced optional-worker termination and verified a retry. Its elapsed times include that recovery and cannot isolate normal routing overhead.

Eight of thirteen authored rule cases changed. Each new document or contract fixture gained one ID_NUMBER span, with 8 or 13 scalar positions for the Latin examples and 10 or 13 for Arabic. The existing case reference and four incompatible-context controls kept their prior coverage. The changes added 86 covered scalars with no removals. These are rule regressions and matched replay, with scientific generalization left for independent evaluation.

## Dependency and release findings

| Context | Finding and decision |
| --- | --- |
| npm development | ESLint's cross-spawn range `^7.0.6` now resolves to 7.1.2. GHSA-ghv9-86vm-4v8m affects Windows batch-file spawns before 7.1.0 on this branch. The narrow lock update removed that audit finding. Desktop development still reports nine moderate entries in the minimatch chain. Patched minimatch 11.0.8 falls outside the callers' installed ranges. The deployed WebView bundle has no dependency on these CLI tools. Limit development to trusted source and glob configuration until compatible tooling updates are validated. [Cross-spawn advisory](https://github.com/advisories/GHSA-ghv9-86vm-4v8m) · [Minimatch resource advisory](https://github.com/advisories/GHSA-g3hv-75wg-m249) · [Minimatch escape advisory](https://github.com/advisories/GHSA-c859-jr93-m5j4) |
| npm runtime | The root and desktop production audit commands exited 0 with zero reported findings. |
| Rust / Linux desktop | RustSec found zero matched vulnerability entries and reported `glib 0.18.5` unsoundness, maintenance reports for `chrono 0.4.45` and `proc-macro-error 1.0.4`, and yanked `pin-project-lite 0.2.17`. The GLib binding is used by the GTK3/Tauri chain. The fix requires a newer binding series than the installed GTK3 stack exposes. Veil has no direct `VariantStrIter` call. Transitive reachability remains unverified. Keep the native binding audit and supported upstream or backport qualification open for release. [RustSec GLib advisory](https://rustsec.org/advisories/RUSTSEC-2024-0429.html) |
| Python default and tests | The PyPI-based scan reported zero findings in the 84 default entries. The test overlay scan lacked coverage for all model and CPU-wheel variants. PyMuPDF is test-only. Existing model wheels were selected by verified hashes. |
| Python optional | The PyPI scanner returned eight Transformers 4.57.6 records, including duplicate entries for some IDs. Fixed versions reported for individual advisories range from 5.0 to 5.10, with several entries lacking a fix in that feed. GLiNER2 2.2.0, local verified safetensors, native encoder construction, and offline isolated routing remain pinned. Public optional release stays blocked until a compatible fixed stack has been reviewed and matched. PyTorch 2.15.0+cpu is skipped by the exact-version scan. The public 2.15.0 query reported zero findings and covers only the public version. [Transformers advisory list](https://github.com/huggingface/transformers/security/advisories) |
| Nix | The inventory records the 190-entry pinned runtime closure and identifies GTK3, GLib, WebKitGTK, Pango, HarfBuzz, fontconfig, OpenSSL and Bubblewrap versions. Standalone advisory scanner provisioning was interrupted during disk pressure. Native closure advisory coverage remains incomplete. |
| IPC and content | The new read commands enforce project scope on the Rust side and require unlocked SQLCipher. The UI uses escaped React text nodes and keeps history originals out of Web Storage. Browser and native tests cover source-looking markup, navigation denial, locked/wrong-project restoration and stale export guard behavior. No capability or CSP expansion was needed. |

Licensing and notices remain release work. Redistributing Veil or its native and optional dependencies requires an owner decision. G4 runtime, G6 security and G7 distribution remain partial.

## Keep, simplify, or defer

| Path | Decision |
| --- | --- |
| `EnginePanel.tsx`, `App.tsx` | Remove duplicate status state/effects and move restoration state into its on-demand view. Keep native dialogs, model controls, manual edits and existing responsive layout. |
| `database/repository.rs`, `database/occurrences.rs` | Keep one allocator and renderer. Reuse normalized mapping results during a transaction and index the scoped group reference for cascading deletion. |
| `runtime.py`, `model_store.py`, `optional_runtime.py`, `process.rs` | Keep pipeline routing, model ownership and leases. Session policy changes require reproducible pressure evidence. |
| Historical profiles, optional adapters, Stanza, contextual linear, learned fusion and ranking | Keep. Saved profiles and registries still reference them. Model-related pruning belongs to Phase 7. |

## Reproduction and recovery

Run the locked install and preflight using the isolated paths in the [packaging guide](phase6-packaging-and-recovery.md). The test runner prints individual results. Use `cargo test --locked --lib database::benchmark::compare_legacy_and_sqlcipher -- --ignored` separately inside the pinned shell. Run `scripts/phase6-replay-parity.py` with the authorized local cohort and archive files, plus a disposable catalog, under the pinned interpreter. The additional flags and input fingerprints are described in the script. `scripts/phase6-2-runtime-probe.py` accepts a disposable verified catalog and the optional interpreter. The probe emits activation, first-run, repeated short, long-run and RSS/FD/session samples.

Back up the closed Vault's encrypted bootstrap and matching generation together before upgrading. Open a backup only in an isolated data root with the matching credential. Older binaries require a matching pre-upgrade backup. For troubleshooting, preserve files and compare known texts with **Verify Vault integrity**. The physical-seat checklist is in the packaging guide. Use only isolated XDG paths for manual verification.

## Phase 7 handoff

Keep Veil Default v1 with Horizon Small, Nym Small, the current fusion and ranking, and the shared structured layer as the comparison baseline. Evaluate GLiNER and Arabic specialist contribution by language and domain. Ablate traditional NER, contextual linear, reconciliation and ranking independently before replacing any component. Candidate coverage, contextual verification and multilingual calibration need separate measurements. Add indirect identification cases and an independently annotated natural-document holdout before considering default promotion.

Trace generated candidates, reconciled spans, review policy, approved replacement plans and saved reconstruction separately. Report exact range/category and character coverage, precision risk, exposure of direct identifiers, per-language uncertainty, and latency/memory. Keep high-risk language/domain failures visible. Public release additionally needs the advisory, licensing, installer/authentication and platform work above.

## Verification results

| Check | Result |
| --- | --- |
| Python | 208 passed. The pinned suite includes the original PDF cases and the added regressions. |
| Rust | 105 passed, exit 0, one timing benchmark filtered. This includes the 500 seeded Unicode documents, encrypted rollback and crash fixtures, typed engine contention, scoped link and occurrence checks and native bridge tests. |
| Rust timing benchmark | Separate exit 0 with all three synthetic populations of 25, 250 and 1,000 mappings. It ran on a contended host using an intermediate ledger index. The archive preserves its timings and size counts without making a throughput comparison. |
| Node, ESLint and frontend build | 34 Node tests passed. ESLint and TypeScript/Vite build exited 0. The Firefox test passed at 850 px and 1180 px with delayed status, failed and successful activation, off-screen download completion/cancel and restoration state cleanup. It also checked the score label on a pending row and translated long project text. |
| Rust compilation and tooling | Locked check, Clippy, debug build and packaged release build exited 0. Clippy reported warnings in both snapshots. Matching rustfmt reported differences in both snapshots, including existing formatting debt in touched files. The implementation adds no whole-file formatting pass. |
| Repository and packaging | Stage remained empty. Whitespace check passed. The final NixOS package built outside the checkout and its installed-file checksum manifest verified. Native X11 tested a fresh passphrase Vault, scoped restoration, stale preview rejection, CSP and the native open/save routes. |
| Native startup and cancellation | Three debug X11 startups ran successful detection. Four packaged X11 manual runs passed. Wayland protocol activity was confirmed for default and mixed profiles, including cancellation and retry. Four early five-second readiness checks timed out during load with no busy banner recorded. The final smoke allowed up to 40 seconds and passed. Wayland physical-seat dialogue tests remain open. |
| PDF hardening | The targeted PDF subprocess checks passed the small declared-length, nested Form/image/attachment and recursive Form cases. A negative PDF with the same character multiset and reordered numeric text failed verification. A pinned-font mixed Arabic/Latin PDF was extracted with PyMuPDF and visually checked after rasterization. The three-case subprocess took about 1.02 seconds with 141,520 KiB peak child RSS. This is a small fixture measurement. |
| Maximal ledger fixture | The 500,000-byte / 20,000-occurrence test restored all selected ordinals and cleared history. The initial cascade scanned far more rows than necessary. Query-plan inspection showed the single-column group index lets SQLite use the implicitly appended record key. The final SQLCipher fixture took 10.31 seconds in the debug test, including Vault setup and history operations. |

### Runtime sample

The serial CPU sample ran on Linux 6.18.57, x86_64, Intel i5-1335U, with two OMP threads and one OpenBLAS thread. Each row used the same fictional 50-scalar request, a first request followed by 12 warm requests, and a 2,448-scalar request. It sampled the broker and descendants after operations. RSS can count shared pages more than once and can miss transient peaks. This is one host and one workload order. Activation reflects sessions already available from the preceding row. Horizon Small revision `a20835db`, Nym Small `4348999c`, and GLiNER2.5 Multi `7b005274` were copied from verified fixtures.

| Mode in run order | Activation s | First short s | Warm median s | Long s | Peak sampled tree MiB | FDs / processes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Default | 3.9314 | 1.8095 | 0.0955 | 1.0652 | 1354 | 7 / 1 |
| Optional | 10.9665 | 0.3285 | 0.2999 | 1.9177 | 2407 | 22 / 4 |
| Mixed | 3.1929 | 0.4412 | 0.5643 | 2.9198 | 3216 | 24 / 4 |
| Default reactivated | 0.0135 | 0.1063 | 0.0983 | 0.9166 | 1431 | 7 / 1 |

Repeated output matched within every mode. Returning to default shed the optional child and its handles. Deactivation ended at zero sessions, five FDs and 655 MiB sampled RSS. All exercised model leases could be acquired exclusively afterward. The code retains deliberately loaded models until unload or an activation that no longer needs them. A failed activation unloads newly opened sessions. No eviction or lease policy change was warranted by the sample. Old and new Python runtime locks and model code stayed unchanged.

The Rust subprocess tests covered blocked reads and writes, a forked descendant, released leases and local network denial. Native packaged parent-death probes killed the exact fixture application during idle, default loaded, default detection, optional loaded and mixed loaded. Tracked descendants stopped and checked locks became available within each bounded observation. The first processing probe raced detection startup and failed to observe an in-flight operation. A delayed, typed busy check corrected the harness and the retry passed. The optional-loaded and mixed-loaded probes each checked nine tracked processes and three locks. The timed optional parity fixture killed and reloaded an optional worker separately. Long-duration soak, forced OOM, developer-mode parent death with loaded or processing models, and Windows/macOS remain open.

## Acceptance

| Gate | Result | Evidence and remaining work |
| --- | --- | --- |
| C1 | PASS | Pinned environment, hash-resolved test overlay, all six audited PDF cases passing, independent tool outcomes captured. |
| C2 | PASS | Shared single-flight reads in Node and Firefox, repeated native idle startup, typed contention, cancellation and retry on Linux. |
| C3 | PASS | Fresh, version-1/version-2 and legacy history checks, exact scalar restoration, wrong-project and lock denial, encrypted journal and original preservation, disk and commit fault injection, killed subprocess and maximal ledger coverage. |
| C4 | PASS | All four languages, ambiguity and split fixtures, unchanged default recipe, matched 822 archived requests and explained authored deltas. |
| C5 | PASS | Pinned parser limits and traversal, ordered PDF runs with equal-multiset negative, independent extraction and raster check, and fresh-export authorization retained. |
| C6 | PARTIAL | Resource sample, lease release, optional-worker failure recovery, and part of the Linux parent-death matrix verified. Full dev/packaged mode and pressure matrix is outstanding. |
| C7 | PARTIAL | Cross-spawn patched. Remaining Rust and development-tool findings, optional advisories and native-closure coverage limit public release. |
| C8 | PARTIAL | Owner edits preserved. Linux browser and native package verified at tested sizes. Real-seat Wayland dialogue and Windows/macOS checks remain. |
| C9 | PASS | Reproducible engineering baseline with unchanged model and profile infrastructure. The public release gates remain open. |

The archive is named `Veil-Phase6-2-Sanitized-Results.zip`, with a companion `.sha256` file. Run `sha256sum -c Veil-Phase6-2-Sanitized-Results.zip.sha256` from their directory. Extract `documentation.sha256` and run `sha256sum -c` against it from the checkout to match the reports. Each aggregate check in the ZIP has its corresponding private checkpoint by name.

## Worktree record

Starting status:

```text
## fix/realworld-detection-hardening
 M apps/desktop/src/App.css
 M apps/desktop/src/App.tsx
?? Veil_Phase4_Codex_Integration_Prompt.md
?? Veil_Phase5_Codex_Prompt.md
?? Veil_Phase6_1_Codex_Prompt.md
?? Veil_Phase6_2_Codex_Prompt.md
?? Veil_Phase6_Codex_Prompt.md
?? Veil_Realworld_Codex_Research_Prompt.md
```

Ending status:

```text
## fix/realworld-detection-hardening
 M README.md
 M apps/desktop/package-lock.json
 M apps/desktop/src-tauri/src/database/connection.rs
 M apps/desktop/src-tauri/src/database/legacy_migration.rs
 M apps/desktop/src-tauri/src/database/mod.rs
 M apps/desktop/src-tauri/src/database/repository.rs
 M apps/desktop/src-tauri/src/database/tests.rs
 M apps/desktop/src-tauri/src/engine.rs
 M apps/desktop/src-tauri/src/identity_links.rs
 M apps/desktop/src-tauri/src/lib.rs
 M apps/desktop/src-tauri/src/protection.rs
 M apps/desktop/src/App.css
 M apps/desktop/src/App.tsx
 M apps/desktop/src/EnginePanel.tsx
 M apps/desktop/tests/settings.browser.mjs
 M docs/database/ERD.md
 M docs/database/MIGRATION.md
 M docs/database/SCHEMA.md
 M docs/database/SECURITY.md
 M docs/document-import.md
 M docs/phase6-1-third-party-notices.md
 M docs/phase6-foundation-contract.md
 M docs/phase6-packaging-and-recovery.md
 M engines/python/tests/test_document_references.py
 M engines/python/tests/test_phase6_foundation.py
 M engines/python/veil_engine/document_parser.py
 M engines/python/veil_engine/document_references.py
 M engines/python/veil_engine/pdf_export.py
 M flake.nix
 M scripts/phase6-linux-smoke.sh
 M scripts/phase6-native-smoke.mjs
 M scripts/phase6-replay-parity.py
 M scripts/test-phase6-1.sh
 M scripts/test-phase6.sh
?? Veil_Phase4_Codex_Integration_Prompt.md
?? Veil_Phase5_Codex_Prompt.md
?? Veil_Phase6_1_Codex_Prompt.md
?? Veil_Phase6_2_Codex_Prompt.md
?? Veil_Phase6_Codex_Prompt.md
?? Veil_Realworld_Codex_Research_Prompt.md
?? apps/desktop/src-tauri/src/database/migrations/002_occurrence_ledger.sql
?? apps/desktop/src-tauri/src/database/occurrences.rs
?? apps/desktop/src/HistoryRestoration.tsx
?? apps/desktop/src/engineStatus.ts
?? apps/desktop/src/useEngineStatus.ts
?? apps/desktop/tests/engineStatus.test.mjs
?? docs/phase6-2-corrective-maintenance.md
?? engines/python/requirements-test-linux-x86_64.lock
?? scripts/phase6-2-runtime-probe.py
```
