# Phase 3 detection intelligence

The changes are on `feature/detection-intelligence`. They use the installed Horizon Small and Nym Small INT8 models and the existing spaCy and Stanza path. The default workflow still runs without a custom profile. All of the evaluation used isolated catalogs and offline detection. The working branch has no Phase 3 commits.

On the four diagnostic documents, combined taxonomy-aware detection reached 99.38% boundary F1 and 99.38% strict F1. It missed 19 characters in one Arabic organization and fully covered the other three documents. On the independent MAPA slice, character F1 rose from 67.38% to 72.58% with deterministic fusion and to 72.74% with contextual classification.

## What caused the original failures

- The engine ranked shared recognizers before neural predictions and reserved every surviving shared span. Both ONNX models often returned a complete international phone number while shared rules returned separate number groups. The reservation discarded the complete predictions. A similar conflict preserved street-only address matches over predictions that included a secondary unit.
- The old phone recognizer ran the national dial plans of all supported regions across the full document. Short digit groups then matched local numbers in unrelated regions. The combined traces contain employee and medical ID suffixes, postal codes, account numbers, software versions and arithmetic operands classified as phones.
- Some field cues recognized only a delimiter or a bare value immediately after a short label. Copulas, modifiers and Arabic conjunction prefixes interrupted those rules. Numeric fragments then inherited model labels for phone numbers, passports, credentials or routing numbers.
- Exact fusion counted only identical categories. Some exact LOCATION/CITY and LOCATION/COUNTRY pairs therefore competed even though they supported the same character range.
- Fragmented subword predictions and different spans for repeated names survived ranking. Existing adjacent-name reconciliation handled two single tokens from the same model. A family-name candidate containing several words fell outside that logic.

## Research and training provenance

| Local material | Finding relevant to Phase 3 |
| --- | --- |
| Research worktree `research/pii-v2` | Synthetic generators, an independently authored challenge set, candidate and identity experiments, paired outputs and provenance manifests. Its hybrid results illustrate the recall cost of requiring broad model agreement. Its identity results favor explicitly grounded normalization over fuzzy automatic merging. |
| `Veil_Architecture_checkpoint.zip` and its `source.zip` | `nextstudy.py` generates atomic overlap intervals and trains logistic regression, histogram boosting and hashed-context logistic regression in memory. `fusion_final.json`, calibration tables and per-document results survive. Those results contain scores and thresholds. The checkpoint lacks reusable fitted coefficients, and its feature and labeling contract differs from Veil’s verified source spans. |
| Colab and Kaggle source, notebooks and practical checkpoints | `full.py` records candidate coverage, split-specific predictions and judge metadata. Its older judge uses candidate length, a raw score, numeric fraction and overlap votes. The later experiment identifies source-specific score features and separates train and calibration. Neither supplied an inference-ready verified linear artifact for this engine. |
| Architecture research report | The matched Horizon/Nym/rules cohort had 2,285 test documents. Character F1 was 63.62% for union, 61.32% for the voting policy, 66.44% for compact logistic fusion, 66.97% for boosting, and 67.46% for hashed contextual fusion. Logistic postprocessing took a median 0.25 ms against 1.59 ms for boosting and 3.22 ms for hashed context. Union fully protected 47.89% against 40.99% for logistic fusion under that study’s policies. |

Phase 3 retrained two compact models with the first-party artificial generator from the read-only worktree. The checked source defines the names, numbers, reserved domains, and other fictional text locally. No external corpora, benchmark snippets, document values, or sensitive strings enter either shipped artifact. The development split is divided by a deterministic document-ID hash. Mixed and long generated fixtures are excluded from training. The runner checks evaluation document IDs and exact text hashes against the development documents before fitting. Broad synthetic templates can recur across splits.

- Contextual classification used 328 training documents and 81 calibration documents. The resulting sample contained 103 candidate proposals for training and 40 for calibration. A 0.65 cutoff retained 24 of 24 exact compatible positives with one false positive in calibration.
- Learned category ranking used a disjoint 326-document training fold and 73-document calibration fold. It used 478 overlapping proposals for training and 85 for calibration. Its calibration Brier score was 0.099 against 0.167 for a constant-prevalence predictor. The runtime compares learned scores within matched evidence groups.
- Both numeric artifacts are size-limited, digest-pinned, schema-checked, and checked for finite values and exact feature order. The contextual artifact is 641 bytes and the fusion artifact is 628 bytes. Runtime scoring uses Python’s standard library. Training uses the NumPy already installed for ONNX. The project adds zero package dependencies and zero model downloads.

## Implementation and experiment record

| Stage | Change and decision |
| --- | --- |
| A. Deterministic detection | Shared and model spans now enter one verified arbitration pass. Explicit user phrases and validated identifiers have the highest precedence. Declared and contextual fields, structural fit, independent support and full boundaries guide weaker cases. A candidate can win with support from one model. Rank selection uses the existing indexed non-overlap implementation. Taxonomy-aware fusion is selectable and preserves native labels and model provenance. Improved rules recognize full international numbers, supported national formats, typed identifier and credential fields, address units and numerical controls. |
| A. Corrections after first run | The initial combined taxonomy run had 92.77% boundary F1 and 45 missed characters. Two complete parsed addresses still lost to corroborated fragments. The revised path lets compatible address parts support a complete already-observed range. It also disambiguates malformed numeric fragments and handles Arabic field modifiers and conjunctions. |
| B. Contextual classification | Context and boundary candidates use field labels and name declarations in four languages and repair partial words using detector positions. The configurable limit is 16–4,096 proposals, with a default of 1,024. A local classifier scores compatible proposed ranges. It may recover missed spans, reject proposals, or supply an alternative category or boundary to arbitration. These two components are optional. |
| C. Learned ranking | The first experiment scored partial overlaps directly and chose worse boundaries on synthetic data. The retained experimental design uses a compact logistic model to arbitrate equally grounded categories on identical ranges. Partial, nested, unique and strong deterministic spans still use the selected deterministic ranking. There is no automatic fallback when an artifact is missing or invalid. |
| D. Mention consistency | Compound family candidates can join compatible given names. A corroborated full name can complete a detected fragment elsewhere in the same document when the complete spelling reoccurs under canonical Unicode normalization. Ambiguous nearby names are kept separate. Anonymization groups formatting variants of cards and phones using transient mapping keys. Phone prefixes and extensions retain their distinctions. Existing pseudonymization keys and encrypted restoration are preserved. |
| E. Profiles | Settings → Inference → Profiles shows selectable algorithms, language support where relevant, experimental status, and candidate limits. Existing profile documents load with the same schema and component IDs. Last-run metrics include component passes and latency. Navigation and the Model Library remain in their existing locations. |

The all-regions phone pass, reserved weak shared spans, mandatory agreement voting, unconstrained learned overlap ranking, and fuzzy cross-document matching were rejected. Histogram boosting and hashed contextual features were benchmarked in the prior study. Their additional cost and differing data and label contract made the compact coefficients a better fit for this experiment.

## Evaluation design

`20c12e7` is the frozen baseline. Its five configurations were rerun on the fixed inputs and reproduced the archived boundary and character scores. Accuracy uses the same documents for every configuration. The four monolingual documents contain 160 occurrences, 40 per language, and serve as a diagnostic regression suite. The existing challenge and synthetic fixtures each contribute 48 fixed documents. They are held out from fitting and calibration and were reused to inspect regression behavior.

The independent MAPA slice uses the local CC BY 4.0 test data at revision `bbb2a0157b760465002fd12a61af81b475cd387a`. It has 24 annotated and eight negative token-spaced sentences per language in English, French and Spanish. It uses the supplied coarse tags and retains unsupported amount annotations when selected. MAPA legal text uses a different protection policy, including organization and date annotations. Some sentences share source documents and some languages share translated text. Its sentences serve as a separate domain check. There is no independent Arabic MAPA slice.

Counts below are micro-averaged. Boundary scores compare exact source ranges. Strict scores require an exact category as well. Character scores count each source code point once, even when annotations overlap. Fully protected counts refer to documents with sensitive annotations and require zero missed characters. Failed attempts are scored as zero predictions in the accuracy run and retain their gold coverage denominator. Timings are descriptive. Warm timing repeats the same four files. Each file contributes one accuracy observation.

### Four-document diagnostics

Each metric cell gives precision / recall / F1. The Stage A rows capture the deterministic checkpoint before the final name and calendar corrections.

| Configuration | Exact boundary | Strict category and boundary | Character |
| --- | --- | --- | --- |
| Original · Rules only | 72.00% / 45.00% / 55.38% | 65.00% / 40.62% / 50.00% | 95.23% / 57.12% / 71.41% |
| Original · Legacy | 69.94% / 75.62% / 72.67% | 56.65% / 61.25% / 58.86% | 89.42% / 84.90% / 87.10% |
| Original · Horizon | 72.13% / 82.50% / 76.97% | 63.39% / 72.50% / 67.64% | 96.64% / 89.86% / 93.13% |
| Original · Nym | 67.86% / 83.12% / 74.72% | 61.73% / 75.62% / 67.98% | 96.21% / 93.03% / 94.60% |
| Original · Horizon + Nym | 72.59% / 89.38% / 80.11% | 64.47% / 79.38% / 71.15% | 96.02% / 94.73% / 95.37% |
| Stage A · Rules only | 100.00% / 61.88% / 76.45% | 100.00% / 61.88% / 76.45% | 100.00% / 69.41% / 81.94% |
| Stage A · Legacy | 86.83% / 90.62% / 88.69% | 77.84% / 81.25% / 79.51% | 93.15% / 93.52% / 93.34% |
| Stage A · Horizon | 94.87% / 92.50% / 93.67% | 88.46% / 86.25% / 87.34% | 100.00% / 94.55% / 97.20% |
| Stage A · Nym | 87.06% / 92.50% / 89.70% | 84.12% / 89.38% / 86.67% | 99.82% / 97.72% / 98.76% |
| Stage A · Horizon + Nym | 98.76% / 99.38% / 99.07% | 92.55% / 93.12% / 92.83% | 99.82% / 99.15% / 99.48% |
| Final · Improved exact fusion | 99.38% / 99.38% / 99.38% | 93.75% / 93.75% / 93.75% | 100.00% / 99.15% / 99.57% |
| Final · Taxonomy-aware | 99.38% / 99.38% / 99.38% | 99.38% / 99.38% / 99.38% | 100.00% / 99.15% / 99.57% |
| Final · Taxonomy-aware + context | 99.38% / 99.38% / 99.38% | 99.38% / 99.38% / 99.38% | 100.00% / 99.15% / 99.57% |
| Final · Learned category ranking | 99.38% / 99.38% / 99.38% | 99.38% / 99.38% / 99.38% | 100.00% / 99.15% / 99.57% |
| Final · Learned ranking + context | 99.38% / 99.38% / 99.38% | 99.38% / 99.38% / 99.38% | 100.00% / 99.15% / 99.57% |

### Diagnostic protection and classification

| Final combined configuration | Exact boundaries | Strict matches | Fully protected | Missed characters | Extra characters | Partial spans | Fragmented spans | Wrong exact labels |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Original combined | 143/160 | 127/160 | 0/4 | 118 | 88 | 15 | 11 | 16 |
| Improved exact fusion | 159/160 | 150/160 | 3/4 | 19 | 0 | 1 | 0 | 9 |
| Taxonomy-aware | 159/160 | 159/160 | 3/4 | 19 | 0 | 1 | 0 | 0 |
| Taxonomy-aware + context | 159/160 | 159/160 | 3/4 | 19 | 0 | 1 | 0 | 0 |
| Learned category ranking | 159/160 | 159/160 | 3/4 | 19 | 0 | 1 | 0 | 0 |
| Learned ranking + context | 159/160 | 159/160 | 3/4 | 19 | 0 | 1 | 0 | 0 |

| Language | Original boundary F1 | Final exact boundary F1 | Final taxonomy strict F1 | Original character recall | Final exact character recall | Final taxonomy character recall |
| --- | --- | --- | --- | --- | --- | --- |
| English | 75.00 | 100.00 | 100.00 | 91.95% | 100.00% | 100.00% |
| French | 84.09 | 100.00 | 100.00 | 96.88% | 100.00% | 100.00% |
| Spanish | 84.09 | 100.00 | 100.00 | 98.12% | 100.00% | 100.00% |
| Arabic | 77.42 | 97.50 | 97.50 | 91.54% | 96.51% | 96.51% |

### Broader fixed comparisons

Each cell gives exact boundary F1 / strict F1 / character F1 as percentages.

| Configuration | Challenge · 48 documents | Synthetic · 48 documents | Independent MAPA · 96 sentences |
| --- | --- | --- | --- |
| Original combined | 65.00 / 50.00 / 86.89 | 55.28 / 43.90 / 76.77 | 32.28 / 23.75 / 67.38 |
| Improved exact fusion | 71.19 / 59.32 / 87.39 | 60.66 / 49.18 / 80.08 | 31.72 / 23.13 / 72.58 |
| Taxonomy-aware | 71.19 / 54.24 / 87.39 | 60.66 / 44.26 / 80.08 | 31.72 / 23.13 / 72.58 |
| Taxonomy-aware + context | 71.19 / 54.24 / 87.59 | 60.66 / 44.26 / 80.08 | 32.52 / 23.93 / 72.74 |
| Learned category ranking | 71.19 / 54.24 / 87.39 | 60.66 / 44.26 / 80.08 | 31.72 / 23.13 / 72.58 |
| Learned ranking + context | 71.19 / 54.24 / 87.59 | 60.66 / 44.26 / 80.08 | 32.52 / 23.93 / 72.74 |

| Cohort | Original → final exact character precision | Original → final exact character recall | Original → final exact fully protected | Missed characters | Extra characters |
| --- | --- | --- | --- | --- | --- |
| Challenge | 94.83% → 96.04% | 80.17% → 80.17% | 23/35 → 23/35 | 186 → 186 | 41 → 31 |
| Synthetic | 75.57% → 81.57% | 78.01% → 78.63% | 33/39 → 34/39 | 177 → 172 | 203 → 143 |
| MAPA | 58.10% → 65.96% | 80.18% → 80.68% | 32/72 → 32/72 | 435 → 424 | 1269 → 914 |

### Strict category results on the four diagnostics

The final exact and taxonomy columns give precision / recall / F1. A category with zero gold and zero predictions is omitted. Counts for every evaluated category and language are available in the JSON output.

| Category | Gold spans | Original true positives | Final exact | Final taxonomy |
| --- | --- | --- | --- | --- |
| AGE | 4 | 4 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| BANK_ACCOUNT | 4 | 0 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| CITY | 8 | 0 | 0.00% / 0.00% / 0.00% | 100.00% / 100.00% / 100.00% |
| COUNTRY | 4 | 3 | 100.00% / 75.00% / 85.71% | 100.00% / 100.00% / 100.00% |
| CREDIT_CARD | 8 | 8 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| CREDIT_CARD_CVV | 4 | 4 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| DATE_TIME | 12 | 11 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| EMAIL_ADDRESS | 20 | 20 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| EMPLOYEE_ID | 4 | 0 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| IBAN_CODE | 4 | 4 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| IP_ADDRESS | 4 | 4 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| LOCATION | 0 | 0 | 0.00% / 0.00% / 0.00% | 0.00% / 0.00% / 0.00% |
| MAC_ADDRESS | 4 | 4 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| MEDICAL_ID | 4 | 0 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| ORGANIZATION | 4 | 3 | 75.00% / 75.00% / 75.00% | 75.00% / 75.00% / 75.00% |
| PASSPORT | 4 | 4 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| PASSWORD | 8 | 8 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| PERSON | 32 | 32 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| PHONE_NUMBER | 12 | 9 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| PIN | 4 | 3 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| POSTAL_CODE | 4 | 2 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| STREET_ADDRESS | 4 | 0 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| USERNAME | 4 | 4 | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |

### Timing and resource use

CPU measurements used an Intel Core i5-1335U on NixOS, with two ONNX intra-op threads and one inter-op thread. Cold time includes catalog activation and the first request in a fresh engine process. It excludes the sandbox copy and the interpreter launch. The table gives 20 warm observations per row and counts ONNX forwards across those observations. RSS is sampled during inference. The full-run checkpoint predates the last calendar and name corrections. The final repeat used the corrected engine with concurrent local workloads. System load and caches affect the absolute timings.

| Configuration | Cold ms | Warm median ms | Warm p95 ms | Sampled MiB | ONNX calls |
| --- | --- | --- | --- | --- | --- |
| Original · Rules only | 2015 | 401 | 536 | 356 | 0 |
| Original · Legacy | 2255 | 1259 | 3028 | 971 | 0 |
| Original · Horizon | 5269 | 1140 | 1315 | 1028 | 45 |
| Original · Nym | 4502 | 1017 | 1166 | 824 | 45 |
| Original · Horizon + Nym | 8668 | 2503 | 3890 | 1489 | 90 |
| Stage A · Rules only | 1638 | 40 | 165 | 353 | 0 |
| Stage A · Legacy | 1838 | 505 | 2068 | 1420 | 0 |
| Full-run checkpoint · Improved exact fusion | 8415 | 1516 | 2015 | 1475 | 90 |
| Full-run checkpoint · Taxonomy-aware | 6692 | 1406 | 1789 | 1490 | 90 |
| Full-run checkpoint · Taxonomy-aware + context | 10142 | 1659 | 3689 | 1485 | 90 |
| Full-run checkpoint · Learned category ranking | 6693 | 1611 | 2225 | 1490 | 90 |
| Full-run checkpoint · Learned ranking + context | 13861 | 3136 | 5561 | 1492 | 90 |
| Final repeat · Improved exact fusion | 14661 | 3399 | 4602 | 1477 | 90 |

The shared-core median for the four combined diagnostics moved from 677 ms to 50 ms in the full-run checkpoint and 141 ms in the final repeat. The checkpoint improved end-to-end latency. The final repeat under higher load was slower overall. Combined-profile RSS was 1,475–1,492 MiB in the full-run checkpoint, compared with the original 1,489 MiB.

The contextual classifier’s median component latency was 0.08 ms across the full-run checkpoint documents. The learned ranker’s median was 0.59 ms on the four repeated diagnostics. Both components keep the neural call count unchanged. The tabulated runs recorded zero failed and zero timed-out documents.

The legacy memory increase reproduced with an isolated rerun. Collecting the transient spaCy and Stanza objects between requests reduced the sampled retained memory. The final engine applies this collection only to requests that use legacy NLP. Native inference can temporarily allocate more memory between samples.

| Legacy-only recheck | Cold ms | Warm median ms | Warm p95 ms | Sampled MiB | Character F1 |
| --- | --- | --- | --- | --- | --- |
| Original | 2,223 | 1,198 | 2,878 | 970 | 87.10% |
| Phase 3 before collection | 1,954 | 539 | 2,174 | 1,419 | 93.43% |
| Phase 3 with collection | 1,879 | 501 | 1,992 | 565 | 93.43% |

### What changed the outcome

- The five archived baselines reproduced on the same four documents. The combined baseline had 143 exact ranges, 127 strict matches, 118 missed characters, 88 extra characters, 15 partial spans, and 11 fragmented spans. Neither archive differed from the inputs and traces on disk.
- The deterministic checkpoint delivered most of the gain. Restoring unconditional shared-span reservation after the recognizer corrections left the four-document result unchanged at that checkpoint. On the broader synthetic fixture, joint arbitration removed 60 extra protected characters and left recall unchanged. In particular it resolved an overlong address with trailing prose and a postal-code match that included a preceding word. On challenge documents it lost 11 characters relative to reservation, with incomplete Spanish and Arabic address boundaries accounting for that regression. It also recovered the complete boundary of an obfuscated email. Further address rules need separately sourced development examples.
- Taxonomy-aware fusion fixed generic location labels on the diagnostic city and country mentions. The broader datasets often annotate those ranges as generic locations, which reduced strict F1 there. Choose the exact algorithm when matching the broader labeling policy matters. Diagnostic spelling and category counts alone give a different ranking.
- Contextual classification recovered three additional challenge characters. On MAPA it also recovered six characters in the matched taxonomy comparison and made one more sensitive sentence fully protected. The contextual component has a small measured effect, and the larger fixtures leave substantial room for coverage improvement.
- The unconstrained learned ranker added 11 extra characters and missed two more on the synthetic fixture. It sometimes promoted a larger false credential candidate or a shorter conflicting identifier. Those results motivated the exact-range restriction. The final ranker is experimental. Its development calibration and the research results support evaluation of the approach. The Horizon-first comparison showed identical end-to-end accuracy with and without it. With Nym first, it raised MAPA strict F1 from 21.27% to 23.13%, and from 22.06% to 23.93% with context enabled. Its character coverage stayed constant. This is an ordering-sensitivity result on this fixed slice.
- Repeated-name and compound-name tests show that an independently supported full form can complete a detected fragment and that names sharing only a family name stay separate. The final pass also retained a complete paired name when same-range taxonomy support strengthened its first-name fragment. Document-local numeric normalization was verified through the native replacement path and separately from the Vault restore check.

### Remaining detection errors

The four-document result still misses the suffix of a multiword Arabic organization. The complete identifier, phone, payment-card and street-address occurrences in those documents are covered by the strongest deterministic configurations. The final exact fusion profile retains nine generic LOCATION labels on annotated cities and countries. The taxonomy alternative resolves those labels.

Remaining broader misses include incomplete internationalized or obfuscated email boundaries, partial names and street addresses, and unmarked indirect identifiers. Ties with equal evidence can follow span detector order in the deterministic algorithms. Strict differences on MAPA also reflect coarse legal labels and token-spaced punctuation. Remaining overmasking there includes additional organizations, dates and places outside the sampled coarse policy. See the per-document comparisons and category counts in the local result files when inspecting these cases.

## Verification results

- Python passed 138 tests. Coverage includes all four document languages, scanner controls and Unicode boundaries, conflicts, exact taxonomy support, repeated and compound names, profile settings, missing artifacts, invalid outputs, and budget and cancellation errors.
- Rust passed 70 default tests and nine opt-in tests, including the isolated SQLCipher benchmark. The encrypted formatting-variant restoration test reopened a temporary Vault. The Python IPC integration exercised detection, review, pseudonymization and restoration using fictional data.
- The frontend passed 25 tests, ESLint and the production build. Visual WebKit interaction remains a manual check.
- A separate isolated integration loaded both unchanged real ONNX models with the experimental components, checked source slices and profile persistence after restart, and verified that cancellation and invocation, memory and latency budgets left the run incomplete. The network audit hook blocked DNS. The live catalog and nine installed files retained identical hashes across the check.

## Manual verification and experimental profiles

1. Use an isolated test installation and open **Settings → Inference → Profiles**. Create a profile, select document languages and choose any installed span detectors. Save, activate, close and reopen Settings, then verify the active selection and the last-run metrics.
2. For the broad deterministic configuration, add Horizon first and Nym second. Choose **Exact span fusion** and **Veil category priority**. For a classification comparison, duplicate the profile and choose **Taxonomy-aware fusion**. Compare the same text in both. To compare CPU cost, duplicate either configuration and choose one model or rules only.
3. To try contextual classification, add **Context and boundary candidates** and **Contextual classifier (Experimental)**. Leave the candidate limit at 1,024 for the first test. Try a name field such as `الاسم: أمل بنت ناصر؛` with Arabic selected. Try a contact with a complete international number, a formatted account with an explicit label, and a version or arithmetic expression in the same document.
4. To isolate the learned category ranker, start with the taxonomy profile and choose **Learned category ranking (Experimental)**. Use the same models and text. Its score only separates equally grounded labels with identical boundaries.
5. In **Anonymize**, review and accept a payment card repeated with spaces and hyphens. The matching digit strings should get the same document token. In **Pseudonymize**, use an isolated encrypted Vault with fictional data, then reopen it and restore the original text. The formatting variations can have separate saved tokens under the existing Vault mapping rules.
6. Cancel a longer detection and check that it publishes no spans from that run. On a disposable test profile, set a very low invocation budget and verify the run reports the budget failure. Restore the intended budget before continuing review.

## Reproduction and files

Use the existing Nix development shell and Python environment. An installed native runtime is required for the legacy and ONNX comparisons. `phase3.py` opens the installed database read-only, copies the weights, and activates temporary profiles in a private workspace.

```bash
nix develop --offline
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export VEIL_STANZA_DIR="$PWD/engines/python/models/stanza"
umask 077
mkdir -p ~/Downloads/veil-phase3-rerun
engines/python/.venv/bin/python engines/python/evaluation/phase3.py \
  --source engines/python \
  --library ~/.local/share/com.tauri.dev/privacy-engine \
  --diagnostic ~/Downloads/veil_single_language_tests/fixed \
  --heldout engines/python/evaluation/heldout_{challenge,synthetic}.jsonl \
  --mode combined --fusion exact-span \
  --details ~/Downloads/veil-phase3-rerun/combined.details.jsonl \
  > ~/Downloads/veil-phase3-rerun/combined.json
```

For the two experimental steps add `--generator contextual-regions --classifier contextual-linear` and optionally change the fusion ID. To include MAPA, add `--mapa-test PATH/TO/test.jsonl`. Repeat with a new details output file and `--mode rules`, `legacy`, `horizon` or `nym`. The original configuration can be rerun with a separate export of `20c12e7` containing `engines/python` as the source. The original evaluator and diagnostic wrapper are retained for historical comparisons. Training can be repeated using the research generator and [train_intelligence.py](../engines/python/evaluation/train_intelligence.py). The checked artifact hashes are pinned in the respective components. Changes in upstream candidate generation can change the fitted parameters on retraining.

The retained measurements and per-document offsets are under `~/Downloads/veil-phase3-results`. Each results JSON includes every language and strict category, precision, recall and F1, plus diagnostic and timing counts. The final accuracy tables use the Horizon-first runs under `verified/ordered`. Those comparisons reuse verified per-detector outputs across profiles. The `final` directory holds full-run timings and the `verified/paired` directory holds an additional comparison with the opposite detector order. Matching JSONL details contain offsets, categories, errors and component timings and omit document text. Keep these files outside production application data.

| Area | Modified files |
| --- | --- |
| Recognition and fusion | `engines/python/veil_engine/{phones.py,structured.py,context_rules.py,detection_options.py,languages.py,detector.py,reconciliation.py,components.py,pipeline.py}` |
| Optional learned inference and profiles | `engines/python/veil_engine/{contextual.py,contextual-v1.json,linear.py,learned_fusion.py,fusion-v1.json,profiles.py}` |
| Desktop configuration and replacement | `apps/desktop/src/{EnginePanel.tsx,App.css}`, `apps/desktop/src-tauri/src/protection.rs` |
| Tests and evaluation | `engines/python/tests/{test_detection_intelligence.py,test_modular_engine.py}`, `engines/python/evaluation/{phase3.py,train_intelligence.py}`, `apps/desktop/src-tauri/src/database/tests.rs` |
| Documentation | `README.md`, `docs/detection-intelligence-phase-3.md` |

## Limitations and the next phase

- The narrow candidate classifier learns from a small fictional corpus and uses recognized cues or a nearby model prediction. It has limited coverage for unmarked Arabic organizations, unusual name boundaries, obfuscated values and long free-text identifiers. Its scores measure candidate quality under the development labeling policy.
- Local number recognition checks common regions for the selected document language. Explicit international country codes are supported regardless of document language. Unmarked national numbers from other regions and unusual document-number formats can need local context or review.
- Full-name completion needs a corroborated name and a compatible fragment at the repeated location. Completion can update only the current document’s detection. Transient numeric keys cover the common ASCII, Arabic-Indic, Eastern Arabic-Indic and full-width digit forms. International-vs-local prefixes remain distinct and irregular extensions can keep separate tokens.
- The diagnostics are fictional, small and heavily inspected. Character precision and recall on MAPA are constrained by its legal labeling policy and token spacing. Native desktop rendering and Windows and macOS runtime validation remain manual checks.
- For the next phase, expand licensed Arabic and cross-domain field examples, including named organizations, obfuscated identifiers, unlabeled national numbers and genuine non-sensitive negatives. Freeze a larger external evaluation before selecting models. Calibrate per-model native label behavior and compare conservative boundary ranking with document-clustered estimates.
