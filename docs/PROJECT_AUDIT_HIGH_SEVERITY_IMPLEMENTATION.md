# Veil high-severity audit implementation

## Executive summary

Personal exports now require a new Rust-owned confirmation for residual findings on each attempt. Vault history rebuilds bracketed text and verifies the exact historical occurrences before export. File restoration offers either strict canonical-text association to a record in the current project or a selectable plan based on current project mappings.

Personal export starts with a fresh TXT copy. Fresh PDF and DOCX and the available formatting-preserving formats remain explicit choices. The native exporter reports checked package locations and relevant limitations before saving. Office previews use the host's real transaction and roll it back. Confirming a preview reruns that transaction and publishes only if the output still matches. The Office wire protocol version changed to ensure older hosts cannot interpret a preview as publication.

Original-layout PDF now checks structural eligibility on import and the proposed edits during export. The existing pinned distributions continue to exclude PyMuPDF pending licensing and packaged acceptance.

The audited commit and implementation starting commit were both `902d9776005d143029b9dc8e688a3077662d62a8`. The branch is `audit/high-severity`. The only pre-existing worktree change was the untracked `docs/PROJECT_AUDIT.md`, which was preserved. No remote operations or dependency upgrades were made.

## Implementation and design

### History export and verification

`database/occurrences.rs` reconstructs bracketed output and scalar replacement coordinates after checking that the stored source, output and ledger agree. `protection.rs` verifies that reconstruction with the same `export_review.rs` checks as the live preview. A native prompt is bound to the in-flight invocation and cannot be supplied as an IPC boolean. It shows found originals and UTF-8 positions up to a bounded sample. Legacy history returns an explicit unavailable state, whereas malformed ledger-complete records fail verification. Final publication still checks the session epoch, project record and export revision. A cancelled dialog gives no export authority to a subsequent invocation.

### Restoration

`inspect_imported_restoration` reads the native source snapshot by ID. Exact lookup compares the entire canonical imported text to the checked bracketed history output in the selected project. Multiple identical results require the user to pick a record. Partial and full exact restoration reconstruct occurrence-specific original values, including document-only tokens and aliases after mapping deletion. No extra metadata or document bytes are written to history. Entire binary recreation and layout fidelity are separate from exact text restoration.

Mapping restoration only proposes supported tokens with applicable project mappings. It also recognizes compatible legacy live tokens and preserves unresolved generated-form tokens and unrelated brackets. Unrecognized custom aliases cannot be reliably distinguished from ordinary prose and are left untouched. The review lists exact positions and lets a user select all or individual proposals. Rust recomputes the plan and compares its fingerprint at apply time. History is required for exact association and clearing it has an explicit consequence in the UI. Token validation rejects brackets, control characters, reserved prefixes and use of another generated token as a custom alias. Reusing a previous generated separate-occurrence token requires matching project and historical source evidence. No migration was needed.

### Personal exports and PDF

`App.tsx` defaults each format dialog to fresh TXT and shows the actual processed text and a scope description for the selected route. `docx.rs` runs native confirmations for preserved content as part of the save invocation. The Office-package scan checks decoded XML, relationship text, ZIP names and comments, and reports checked package-part names containing matches. Binary parts and images remain out of scope. Existing integrity errors abort before a file picker opens. Same-format CSV checks the field edit by extracting the output again. The preserved XLSX writer still works on flattened review text, which can remove newlines from edited cells. No new workbook, presentation, OCR or sanitization engines were introduced.

`pdf_layout_export.py` shares structural checks between import, preview and save. The import bridge reports missing runtime, unsupported structure, no selectable text or an inspection failure. The layout exporter verifies surrounding glyphs after redaction, the exact added text after placement, then reopens the serialized document to verify the resulting scope. The final confirmation uses inspection of that reopened artifact. Images and pages without selectable text still require visual review. The page preview and save use the same renderer and source checks. Page changes still render the full PDF for each request.

### Office

`office/store/privacy.rs` uses one processing path for preview and publication. Preview rolls back generated identities, aliases, document version changes and tokens before returning text. The host retains bounded, five-minute grants with actor, session binding, document/version, review hash and output hash. No preview text is persisted. Publication rechecks permissions, validates the grant, and compares the rerendered bytes before committing. Existing receipts are checked before the grant so identical post-commit retries can succeed. The desktop also requires native confirmation when it sends a final publication. The TLS session still authorizes each request independently.

`office/network.rs` now negotiates `veil-office/2`. Update Office hosts and clients together. The storage schema and existing receipts were retained, and stored content and grants still reside in the same Office database. A transient failed publication leaves the existing client retry ID intact while the review remains mounted.

## Platform and dependency matrix

| Environment | Evidence and support |
| --- | --- |
| NixOS Linux x86_64 debug build with embedded frontend | Rust and Python checks plus native WebKitGTK acceptance with disposable profiles. PyMuPDF 1.26.7 was available in the development venv. |
| Packaged Linux | Pinned runtime excludes PyMuPDF. Fresh PDF remains the release path. The pinned desktop runtime did not realize offline in the baseline. No packaged artifact was qualified here. |
| Windows Full portable and Office installer | Packaging reviewed statically. The Windows lock excludes PyMuPDF. Windows enrollment, WebView2, Office TLS, installer DLLs and artifact behavior require Windows acceptance. |
| macOS | Account and host branches reviewed statically. No macOS runtime, packaging or platform support claim established. |
| Office transaction fixture on Linux | Direct real storage and transaction code executed against a synthetic in-memory fixture. It gives evidence about preview, publication and rollback. Windows/macOS host and client acceptance still needs execution. |

PyMuPDF's distribution options are AGPL and commercial licensing. The repository's third-party notices explicitly keep the PyMuPDF test/development package out of the published trees, and no effective commercial distribution grant or approved AGPL distribution plan for this product was established. Keep the release locks unchanged until the maintainer confirms the license and meets its distribution obligations. Then stage a pinned runtime, review notices and redistribution conditions, verify native dependencies, and run installed acceptance separately for each claimed platform. [Artifex licensing](https://artifex.com/licensing) · [Veil third-party notices](phase6-1-third-party-notices.md)

## Acceptance matrix

| Criterion | Status | Evidence and remaining action |
| --- | --- | --- |
| 1. Equivalent live and history residual safeguards | Implemented and verified | `protection::export_processed_text`, `Repository::history_export`. Native direct IPC with one rejected repeat opened a confirmation on live export and twice on the same history record. |
| 1. Legacy unverifiable warning | Implemented but partially verified | `Repository::history_export` returns no report for ledgerless records; migration regression checks this. Exercise repeated native export on a migrated ledgerless fixture to check wording and focus in both locales. |
| 1. No reused or bypassed acknowledgment | Implemented and verified | Native confirmation is local to each Rust export invocation and no cached approval is used. The direct IPC probe included the old boolean, then cancelled each fresh dialog. Locked history was rejected. Repeat on Windows/macOS and race project change against a picker. |
| 2. Exact and mapping restore are distinct | Implemented but partially verified | `App.tsx` separates mode and selectable preview. Native exact path and Rust mapping fixture exercised. Exercise the French mapping workflow with a bracketed but unrelated phrase. |
| 2. Occurrence-specific original wording | Implemented and verified | `restoration_plan` inverts history spans. Database regression verifies mixed original case, and native selected restoration recovers the source. |
| 2. Verified historical association | Implemented and verified | Strict canonical equality against the project record and snapshot, never filenames. Native probe and repository regression, including ambiguity and wrong project. |
| 2. Modified files cannot qualify falsely | Implemented and verified | Exact match rejects changed canonical text in the repository fixture. Formats whose canonical import drops fields or whitespace establish only canonical text identity. Run combinations of external edits to PDF/DOCX/CSV/XLSX/PPTX in supported viewers. |
| 2. Bracketed prose protected through preview and syntax | Implemented but partially verified | `restore_project_tokens` recognizes generated syntax and explicitly applicable legacy entries. Ordinary brackets are left intact, selected proposals are recomputed. Add UI coverage for prose containing a valid mapped token that the user excludes. |
| 2. Aliases, project isolation and deletion | Implemented and verified | Scoped prior separate-token validation, mapping and occurrence tests, verified history association after mapping deletion and rejection after history deletion. Lost history leaves current live mappings where those are still available. |
| 3. Fresh default | Implemented and verified | `App.tsx` initiates and resets dialog to fresh TXT. The document browser harness asserts the default on repeated export. |
| 3. Format-specific scope | Implemented but partially verified | Scope is presented before native export; checked package locations and bounded/opaque disclosure come from actual rendering. Exercise preserved DOCX/XLSX/PPTX warnings and visual checks in their native viewers. |
| 3. Known residuals require acknowledgment | Implemented but partially verified | Rust applies per-attempt native confirmation. Personalized package checks also require native confirmation after rendering. Office host grant and desktop confirmation are separate checks. Repeat native tests on files with notes/metadata findings. |
| 3. Mandatory integrity failure blocks saving | Implemented but partially verified | Retained Rust stale source and revision checks and format worker round-trip rejection. Python and Rust fixtures exercise rejection. A native invalid-destination and unsupported-part matrix remains open. |
| 3. Preview and save consistency | Implemented but partially verified | Stable record/source IDs, selected export route and a final native authorization check. Rust and browser test stale review behavior. Native layout visual comparison and rapid page-change tests remain open. |
| 3. Office authoritative preview and explicit confirmation | Implemented but partially verified | Host dry-run rolls back and returns text with a bounded grant. Linux transaction fixture checks exact output and rollback. Desktop scope and confirmation compile. Genuine Windows/macOS two-device preview remains open. |
| 3. Office authorization, atomicity and retry | Implemented but partially verified | Transaction fixture checks missing preview, wrong session, counter drift, grant revocation, rolled-back preview and identical retry after commit. Test actual interrupted transfers, lock and revocation on an upgraded two-device setup. |
| 4. Structural eligibility evaluated early | Implemented and verified | Shared structural checks reject annotated/hidden/unsupported structure and describe runtime absence. Python fixture and debug PDF checks. |
| 4. Edit-specific limits evaluated before save | Implemented and verified | Reflow/placement verification, rotation and unsupported span fixtures. Native save depends on render success. |
| 4. Explanations and alternatives | Implemented but partially verified | Import shows runtime/structure/parser reasons and offers fresh PDF. Native and Python probes exercised the debug route; packaged labels and French edge errors still need acceptance. |
| 4. Preview and output use consistent semantics | Implemented but partially verified | Both use `export_pdf_layout`. Glyph checks and independent reopening were exercised. Native original-layout save and page-image comparison on representative files remain open. |
| 4. Actual dependency capability | Implemented and verified | Import queries the bridge's running interpreter. Missing PyMuPDF simulated in Python, present interpreter exercised through native WebKit. Installed platform matrix remains open. |
| 4. License and distribution gate | Blocked | PyMuPDF remains excluded from shipping locks. Obtain a documented distribution license/compliance decision, then stage the pinned dependency and validate a clean package. |
| 4. Platform claims backed by acceptance | Implemented but partially verified | Explicit Linux development evidence and platform limits above. Windows and macOS GUI/Office acceptance and release Linux closure are unverified. |

## Reproduction and acceptance procedures

1. **Personal live and history.** Start with a new disposable XDG profile and create a synthetic Vault. Use “🧪 Mira Vale met Mira Vale.” and approve the first occurrence only. Export live as TXT and cancel at the warning. Navigate to history and export twice, cancelling once and then accepting. Verify the second history attempt shows a new warning. Lock the Vault with the confirmation or picker pending and confirm the save cannot complete if the record is stale.
2. **Exact versus mappings.** Export a result with linked spellings or a document alias. Import without editing and compare all exact replacements with the original wording. Exclude an occurrence, verify a partial result, then select all. Delete the live mapping, reimport under the same project and verify the ledger still restores. Change one character, import under the wrong project, use the same filename with different content, and verify no exact match. For mapping restore place ordinary brackets alongside a mapped token and exclude the latter from the proposed plan. Clear history only in the disposable profile.
3. **Native format assessment.** Make fresh and preserved exports from fictional Word, Excel, PowerPoint and PDF files with identifying text in comments, formulas, notes and pictures. Verify actual known matches and package-part location reporting. Review untouched regions in independent viewers, and check that crossing a cell, slide text region or unsupported PDF span fails before saving. A numeric input conversion can change workbook behavior after recalculation. The newline case is recorded below.
4. **Office.** Upgrade both test clients and host to the same build. Use a writer with original read/edit grants and a reviewer with processed-view only. Compare published text with the host preview. Close a preview before publishing and check no revision/mapping is created. Repeat with a concurrently allocated identity, a newly uploaded revision, a grant revoked after preview and a lost reply after commit. Use `scripts/test-office-windows.ps1` with the staged Python and native DLL directories, then run the two-device scenarios. Verify that a version-1 counterpart cannot reach the preview operation.
5. **PDF and release.** Open eligible selectable text, tagged, annotation-heavy, mixed scanned/text, and long-replacement files on each installed target. Record which interpreter and format are actually selected. Compare PNG page preview and reopened output, verify unchanged vector/image regions, links and text actors, and time page changes. Qualified installed support requires completing the licensing gate and then running this matrix on the actual planned distributions.

## Further work and retained limitations

- XLSX newline fidelity is the previously reported medium-severity behavior. Edited multiline cells use the canonical flattened cell value, while untouched cells retain line breaks. The output verification is of canonical reviewed text. This change does not promise native workbook fidelity.
- For Office, add platform-native two-device coverage for disconnect, lock, stale mapping, concurrent sessions and already-committed replies. The Linux fixture directly exercises storage semantics without OS key wrapping or remote TLS. Coordinated upgrade is required due to the protocol gate.
- Historical exact association scans a bounded project history and reconstructs candidate text. It avoids a new encrypted index/migration. Measure throughput near the history cap before adding persisted fingerprints. There is no fuzzy association and no binary archive of originals.
- The Office preview grant expires after five minutes. Returning to review discards it on the client and the host retains only bounded verification metadata until expiry, publication or service shutdown. Full reconnection and draft persistence remain separate work.
- Original-layout PDF repeated work is unchanged. Inspect release packaging after the licensing decision and revisit performance only with representative profiling. Comprehensive document sanitization, OCR, fresh spreadsheets and fresh presentations remain outside scope.

## Verification record

NixOS x86_64 with Python 3.12.15, Node 22.23.3, Rust/Cargo 1.99.0, WebKitGTK 2.54.1 and Firefox 162.0. Commands used `nix develop --offline --no-write-lock-file`. Cargo used a temporary target directory with debug info and incrementals disabled. Python used the existing development venv, offline model flags, no bytecode writes and bounded BLAS threads. Native probes used Xvfb, tauri-driver and an isolated scratch profile.

| Command | Result |
| --- | --- |
| `cd apps/desktop && node --test tests/*.test.mjs` | 50 passed, 0 failed, 0 skipped. Same as baseline. |
| `cd apps/desktop && npm run lint` | Exit 0 after correcting a regex escape and an interface-locale import shadowed by the document language state. |
| `cd apps/desktop && npm exec -- tsc -b && npm run build` | Both exit 0. Vite's production frontend build retained the large-chunk warning. |
| `cd apps/desktop && npm exec -- vite --host 127.0.0.1 --port 5178 --strictPort`, then `timeout 100 node tests/settings.browser.mjs` and `timeout 100 node tests/documentWorkspace.browser.mjs` | Document workspace passed, including keyboard edits, result-only review, fresh default, format selection and history. Settings failed after the corrected navigation assertion while waiting for Detect to enable. Its old mock status lacks a ready recommended profile and its assertions assume the earlier settings structure. Baseline had two failed browser scenarios. The harnesses mock Tauri. |
| `cd engines/python && .venv/bin/python -m unittest discover -s tests -v` | 286 selected, 2 errors for missing local Arabic Stanza assets, no assertion failures and no skips reported. The same two errors occurred at baseline. |
| `cd engines/python && .venv/bin/python -m unittest discover -s tests -p test_pdf_layout_export.py -v` | 29 passed. Covers missing runtime, annotated import, reflow and edit constraints, including independent reopening. |
| `cd engines/python && .venv/bin/python -m unittest discover -s tests -p test_native_format_export.py -v` | 6 passed. Includes CSV/XLSX/PPTX fixtures, bounds, preservation and output verification. |
| `cd engines/python && .venv/bin/python -m unittest discover -s tests -p test_docx_export.py -v` | 12 passed, including bridge checks and Word round trips. |
| `cargo test --offline --locked --manifest-path apps/desktop/src-tauri/Cargo.toml --lib -- --include-ignored --test-threads=2 --skip database::benchmark::compare_legacy_and_sqlcipher` | 122 selected, 118 passed, 4 failed, zero ignored, one filtered. Two require Arabic Stanza data. Real Default v1 IPC needs `VEIL_PHASE7_TEST_CATALOG`, and the historical IPC preview needs `VEIL_DEV_77` and its research assets. These four prerequisite failures also occurred at baseline. Crash and namespace fixtures passed with a temporary directory and Bubblewrap supplied. Exact association and Office transaction fixtures passed. |
| `cargo test --offline --locked --manifest-path apps/desktop/src-tauri/Cargo.toml --lib publication_preview_tests` | Focused run passed 1 test, 121 filtered. Actual store logic, separate from remote TLS and OS account checks. |
| `cargo test --offline --locked --manifest-path apps/desktop/src-tauri/Cargo.toml --lib legacy_migration_reopens_exact_data_and_preserves_recovery` | Latest focused run passed 1 test with 122 filtered. It checks legacy export text and the unavailable verification state after migration. |
| `cargo test --offline --locked --manifest-path apps/desktop/src-tauri/Cargo.toml --lib restores_complete_project_tokens` | Focused run passed 1 test, 120 filtered. Ordinary brackets are untouched, an ambiguous applicable legacy match is counted and scalar offsets survive an emoji prefix. |
| `cargo check --offline --locked --manifest-path apps/desktop/src-tauri/Cargo.toml --lib` | Exit 0. |
| `cargo clippy --offline --locked --manifest-path apps/desktop/src-tauri/Cargo.toml --lib --tests` | Exit 0 with warnings. The library-test summary reported 20 warnings including 16 duplicates. The baseline also produced warnings. |
| `cargo fmt --manifest-path apps/desktop/src-tauri/Cargo.toml --all --check` | Exit 1. Baseline already failed, and the changed Rust files add differences. No crate-wide reformat was applied. |
| `cargo build --offline --locked --manifest-path apps/desktop/src-tauri/Cargo.toml --features tauri/custom-protocol --bin app` | Exit 0. Debug native target with an embedded production frontend. Executed with the development interpreter. |
| `node --check scripts/audit-native-acceptance.mjs` and `timeout 100 node scripts/audit-native-acceptance.mjs "$AUDIT_APP"` | Native WebKit direct IPC opened a warning on live export and on each of two history export attempts, then verified selected restoration and locked-history rejection. Launch with an isolated X11 display using the existing WebDriver topology in `scripts/phase6-linux-smoke.sh`. Set `VEIL_WEBDRIVER`, `VEIL_XDOTOOL`, `VEIL_SMOKE_FIXTURES`, `VEIL_DEV_PYTHON` and disposable XDG paths. The probe checks for a new profile and needs a UTF-8 file named `processed.txt` containing exactly `🧪 [PERSON_001] met Mira Vale.`. |
| Scoped WebKit layout probe | Used the same Xvfb/WebKit runner and a two-page fictional PDF. Native picker returned a layout-eligible PDF and `preview_processed_pdf_page` returned a PNG for page two. French interface selection was exercised. Original-layout final save and visual comparison remain manual checks. |

In a 20-page fictional PDF probe, base extraction took 101 ms and eligibility plus glyph extraction took another 12 ms. Each page preview through the bridge took about 705 ms and the final full rewrite took about 666 ms including independent reopening. The saved PDF reopened with the expected pseudonym on every page and no selectable occurrence of the replaced fictional name. This small development measurement gives no estimate for graphics-heavy files or release platforms.

The retained XLSX limitation was reproduced using openpyxl. The edited cell lost its line break and the untouched multiline cell kept its own. Both LF and CRLF CSV replacement probes passed. This change establishes canonical text integrity within the supported exporter scope and leaves edited workbook formatting fidelity as follow-up work.

## Local commits

| Commit | Change |
| --- | --- |
| `65836c7` | Trusted current and history export confirmations |
| `fc1f803` | Verified association and selectable restoration plans |
| `599d7cc` | Fresh export default and format-specific confirmations |
| `bf969e8` | Office provisional host preview and publication binding |
| `a7383a6` | Shared PDF eligibility and artifact verification scope |
| `589d5c0` | Regression fixtures, browser updates and localization |
| `5dfc71e` | Office protocol gate, native confirmation and package-part reporting |
| `146c2ea` | Legacy warning regression and token validation lint |
| `7414619` | Office confirmation interface locale |
| `9181044` | Import-time PDF eligibility reasons |
| `5ac5dba` | Native acceptance probe |

The final documentation commit contains this implementation report and user guidance. The audit itself remains the pre-existing untracked file.

## Source map

- History reconstruction and verification are in `apps/desktop/src-tauri/src/database/occurrences.rs:216`. Trusted export prompting and saving are in `apps/desktop/src-tauri/src/protection.rs:1230` and `:1270`.
- Verified match and selection are in `apps/desktop/src-tauri/src/protection.rs:930` and `:981`. UI selection is in `apps/desktop/src/App.tsx:1318`.
- Package reporting starts at `apps/desktop/src-tauri/src/docx.rs:184` and `engines/python/veil_engine/docx_export.py:247`. Format selection, restoration and user-facing scopes are in `apps/desktop/src/App.tsx` and the French keys in `apps/desktop/src/fr.json`.
- Host Office confirmation and transaction logic start at `apps/desktop/src-tauri/src/office/store/privacy.rs:156`, with its transaction fixture at `:459`. The incompatible protocol is negotiated at `apps/desktop/src-tauri/src/office/network.rs:27`. Client selection and confirmation start at `apps/desktop/src/OfficeReview.tsx:142`.
- PDF early checks and layout renderer are in `engines/python/veil_engine/pdf_layout_export.py:570` and `:613`. The exact history association regression begins at `apps/desktop/src-tauri/src/database/tests.rs:1179`. Native acceptance uses `scripts/audit-native-acceptance.mjs`.
