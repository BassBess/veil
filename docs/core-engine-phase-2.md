# Veil Phase 2 core engine

## Why the Phase 1 results differed

| Symptom | Root cause and change |
| --- | --- |
| A card was missed or labeled as a phone | The desktop’s five default categories excluded payment cards. Phone validation across regions could still accept pieces of a formatted card. Fresh settings and the original default selection now enable payment cards. Checksum-valid cards and card-shaped runs block overlapping phone results even when the card category is off. |
| An IPv4 address was labeled as a phone | The defaults also excluded IP addresses. A separate phone recognizer did not know about address boundaries. IPv4 and IPv6 validation now supplies complete source spans and blocks phone collisions. Dotted IPv4-like strings with invalid octets also block phone guesses. |
| Names split or acquired model-specific placeholders | Phase 1 treated known subtypes as custom codes and compared only identical ranges. A shared taxonomy now defines name subtypes, and the reconciler can join compatible, adjacent name parts supported by the same model. |
| Passport or password was partially exposed | A generic identifier label, a partial neural span, and an unrelated neighboring prediction could all compete. Explicit multilingual field rules now ground and prioritize complete values. Document classifiers can also complete a narrow, independently bounded letter-plus-digit token under specific conditions. |
| Two models disagreed on classification and boundaries | Phase 1 ranked different model scores as though their scale were shared. Adapter thresholds still apply locally. Fusion now uses structural evidence, corroboration, and span geometry, keeping model provenance and native labels within the inference result. |
| Custom categories could not be pseudonymized | Rust accepted them for document-local replacement only, and Vault category foreign keys required predefined rows. Canonical and custom categories are now registered within the encrypted mapping transaction. |
| Arabic legacy setup blocked an otherwise compatible profile | Stanza needs the tokenization, MWT, NER, and pretrain resources. The existing detection option still requires its dependencies. New user-created profiles default to independent execution, and the explicit legacy setting controls whether Stanza is required. |

## Taxonomy and selection

The shared [entity catalog](../engines/python/veil_engine/entities.json) contains canonical codes, display labels, prefixes, parent links, presentation groups, aliases, and identity normalization. Python resolves aliases locally using Unicode normalization, known abbreviations, and approved mappings. It keeps native labels and their index in model metadata. Rust and the desktop use the same catalog for replacement and selection.

- Person names, given names, and family names share a group. A name part can be selected independently. Cities, countries, address parts, and generic locations share a location hierarchy.
- Credentials and financial identifiers keep separate codes. A password, PIN, CVV, payment card, and account number have separate selectors and replacement prefixes. Passport, driver’s license, and national ID are separate subtypes within the identifiers group.
- Choosing a checkbox selects exactly that code. **Select all** in a group includes all parents and subtypes in that group. Select **Person names**, **Given name**, and **Family name** together to enable name joining. Existing saved project and session rules remain category-scoped.
- Genuinely unknown labels require explicit resolution. Veil proposes a stable custom code and can apply all suggestions at once. Users can change individual mappings or explicitly ignore a label. A reset previews taxonomy recommendations from native labels before confirmation. Repairs and mapping resets keep installed model IDs, and repair reuses verified files.
- Fresh installations enable all available categories. The finishing pass preserves existing saved selections and displays when categories are off. See the [finishing pass](phase-2-finishing.md) for the exact migration policy and updated Settings navigation.

## Execution and replacement

The mandatory core scans the full, bounded document for structured values. It normalizes numbers and punctuation one code point at a time, and translates every match back to its original slice. Legacy NLP and Presidio use overlapping windows. Offsets are half-open Unicode code-point indices from tokenizer through Rust review. The selected pipeline still runs every configured neural step. An explicit routing decision, cancellation, budget failure, or invalid offset aborts the whole result. Tauri still requires review before replacement.

Payment cards use Luhn validation. IP uses the standard address parser and MAC requires a consistent hardware address format. IBAN uses Presidio’s built-in national formats with exact matching and checksum verification. Emails and URLs use a local public-suffix snapshot. Organization and other broad linguistic detections retain existing model and rule behavior. Sensitive fields require a credible format or an explicit label. Legacy rules still detect supported phones across regions and retain existing workflows. [Swift IBAN specification and registry](https://www.swift.com/standards/data-standards/iban-international-bank-account-number)

The registry retains its token, contextual, fusion, ranking, routing, and verification contracts. The pipeline adds a trusted reconciliation stage between the configured fusion and ranking. It records content-free latency, memory samples, and execution decisions with the existing metrics. Matching predictions carry the contributing model IDs and native labels until review. Incompatible sources do not add support. A validated core detection keeps precedence over overlapping model suggestions. Same-category containment can add boundary support. The reconciler avoids joining crossing ranges by taking their union. The non-overlap selector preserves rank order and uses a prefix-maximum index for bounded worst-case complexity.

## Migration

The model catalog migrates SQLite schema 2 to 3 in one transaction. It promotes old `CUSTOM_` spellings when their suffix is now a canonical code. The migration includes saved adapter overrides, ready runtime labels, and reusable approvals. It keeps native labels, hashes, weight files, model IDs, profile documents, and the active-profile reference. Affected adapters get a generation bump so they reload consistently. Unrelated manual mappings and explicit ignores survive. Installations without original model labels still lack the data needed for a reset.

Authenticated SQLCipher Vaults migrate schema 1 to 2 on open in one transaction. Existing category rows and prefixes, mappings, counters, records, projects, credentials, and normalized identity keys survive. Veil seeds the additional canonical categories and inserts genuine custom rows on first use. Old custom spellings of canonical categories resolve to the canonical code when reviewed. Project scope, case sensitivity for secrets, stable cross-document tokens, and exact restoration are preserved. Anonymize remains document-local and irreversible. Pseudonymize uses the encrypted Vault’s original-document record for restoration. Previous releases can reject the newer schema, so keep a compatible backup if downgrading.

## Environment and dependency review

The existing `nix develop .#nixos-x11` shell is opt-in and supplies `GDK_BACKEND=x11` and `WEBKIT_DISABLE_DMABUF_RENDERER=1`. Both shells expose native GTK and desktop GSettings schemas. Checks on NixOS found WebKitGTK 2.54.1, GTK 3.24.52, and the GTK file chooser schema. The default shell leaves the two rendering variables unset. These are development-shell settings.

Legacy Arabic uses the existing explicit `python -m veil_engine.setup_models --languages ar` workflow. Set `VEIL_STANZA_DIR` to isolate a development or test installation. Stanza loads with `download_method=None`. Veil requires Stanza 1.15.1 or newer and PyTorch 2.15 or newer for Arabic setup and inference, and enforces weights-only checkpoint loading. Stanza now installs PADT as `padt_nocharlm.pt`. Veil accepts that name and the earlier `padt.pt` layout. The dependency update addresses upstream pickle and resource-loading advisories. The ONNX Model Library does not accept Stanza checkpoint execution. [Stanza release and security advisories](https://github.com/stanfordnlp/stanza/security) · [PyTorch serialization settings](https://docs.pytorch.org/docs/stable/notes/serialization) · [PyTorch advisory](https://github.com/pytorch/pytorch/security/advisories/GHSA-v32g-mr63-3j83)

OSV reported five flagged Rust lockfile entries out of 456. The existing findings include URL origin recursion, private cookie nonces after forking, and maintenance or soundness advisories for `chrono`, `proc-macro-error`, and `glib`. The npm registry reported nine moderate development dependency entries rooted in lint tooling’s `minimatch`. Existing lockfiles were left in place. Production CSP is still unset in Tauri’s configuration. The advisory results warrant a separate dependency and desktop hardening pass. The package advisory scan leaves application reachability for that review. [RustSec URL](https://rustsec.org/advisories/RUSTSEC-2026-0592.html) · [RustSec cookie](https://rustsec.org/advisories/RUSTSEC-2026-0594.html) · [Minimatch advisory](https://github.com/advisories/GHSA-g3hv-75wg-m249)

## Evaluation

See [evaluation and reproduction instructions](core-engine-evaluation.md).

## Manual desktop checklist

1. Start the NixOS desktop in the default shell and, if needed, the X11 shell. Check rendering and open both native file and folder pickers.
2. Open Model Library and confirm that Horizon Small and Nym Small INT8 retain their IDs and files. Inspect mapped categories. With the model inactive, preview a reset of a deliberately changed mapping and cancel it, then confirm a reset on a test installation.
3. Cycle through a rules-only profile, each model individually, and a combined profile. Paste fictional mixed Arabic and Latin text with an emoji, card, IP, passport, password, PIN, and given/family name. Inspect the boundaries and use the category and subtype controls. Cancel a longer run and verify that no results from that run appear.
4. In an isolated test Vault, pseudonymize a canonical and a custom category in two documents in the same project. Verify stable tokens and exact restoration after restart. Repeat in another project and verify separate tokens.
5. Confirm the existing review and manual-correction workflow and inspect the last-run metrics in Profiles.

## Next research integration

Measure per-language and per-category failure modes on larger independently annotated, consented or synthetic data. Keep score calibration and fusion evaluation on separate data. Use candidate-level model provenance and independently measured source reliability when designing learned fusion. Prioritize offline process isolation and faster long-document execution before adding additional runtimes or hardware providers.

## Modified files

| Area | Files |
| --- | --- |
| Taxonomy and model migration | `engines/python/veil_engine/{entities.json,catalog.py,entity_taxonomy.py,labels.py,model_store.py}` |
| Recognition, fusion, offsets, and diagnostics | `engines/python/veil_engine/{components.py,detection_options.py,detector.py,pipeline.py,reconciliation.py,runtime.py,structured.py}` |
| Optional Arabic environment | `engines/python/requirements.txt`, `engines/python/veil_engine/{languages.py,setup_models.py}` |
| Encrypted Vault and native review | `apps/desktop/src-tauri/src/{protection.rs,review.rs,database/connection.rs,database/repository.rs,database/tests.rs}` |
| Desktop controls | `apps/desktop/src/{App.tsx,App.css,EnginePanel.tsx,ModelLabelEditor.tsx,reviewActions.ts,taxonomy.ts}` |
| Tests and evaluation | `engines/python/tests/{test_core_engine.py,test_entity_taxonomy.py,test_model_reconfiguration.py,test_multilingual.py}`, `engines/python/evaluation/`, `apps/desktop/tests/taxonomy.test.mjs` |
| Documentation | `README.md`, `docs/{core-engine-phase-2.md,core-engine-evaluation.md,modular-privacy-engine.md,multilingual-detection.md}` |

To extend the taxonomy, add a unique code and prefix, set the group and parent, provide equivalent aliases, and preserve the identity normalization of any existing category. Add taxonomy, selector, and replacement coverage. New canonical codes also need a Vault schema migration for existing databases. Promotion of persisted custom codes requires a model catalog migration. Add separate canonical entries when matching labels carry different meanings. For new runtime adapters, use the [package and adapter contract](modular-privacy-engine.md#model-packages-and-onnx-adapters).

## Verification and remaining limitations

- Python passed 119 tests, including real Arabic, mock download and repair, label reset, cancellation, and local ONNX adapter checks.
- Rust passed 68 default tests, eight optional integration tests, and the existing synthetic SQLCipher benchmark in separate runs. The integrations used an isolated checkout and Python environment with the newly installed Arabic assets. The Vault tests used isolated encrypted files.
- The desktop passed 23 frontend tests, ESLint, the production build, and a localhost Vite check for the shared catalog. GTK schemas were available in both Nix shells. Visual WebKit rendering and native dialogs still need a manual check on the target desktop. Windows and macOS were outside this test environment.
- Both real token models ran independently and together with sockets blocked. Their inspected catalogs had 29 and 40 resolved native label groups, respectively. Both reset previews already matched the recommendations. On a copy of the installed combined profile, memory, invocation, and latency limits and cancellation all failed closed. The same saved profile ran after restarting the engine.
- Rule coverage depends on supported formats and field cues. A mixed-script fixture still classified the whole fictional name as a given name. Unlabeled document identifiers without a verified checksum, country-specific credentials, and code-switched boundaries remain challenging. Review is required.
- Same-category support and boundary completion are heuristic. The meaning of scores varies by adapter. The static controller checks between bounded pieces of work. Native operations may run until the next checkpoint or worker timeout. Sampled RSS can miss temporary allocations.
- The test corpus is fictional and small. Wider datasets, native-speaker review, and release-platform tests are still needed.
