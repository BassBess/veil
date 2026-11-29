# Veil Phase 4 model integration

**Recommended profile** · Veil Default v1. The recipe retains Horizon Small and Nym Small, the shared structured core, contextual boundary candidates and the bundled contextual classifier, taxonomy-aware fusion, and Veil category priority. It supports English, French, Spanish, and Arabic as individually selected document languages. The full legacy stack is opt-in. Veil uses the established Small-model decoders in this recipe.

On 763 fixed requests the recommended recipe completed every request. Across all 127 TAB documents it covered **140 of 145** direct codes completely, versus **133 of 145** before Phase 4. Exposed digits fell from **30 to 16**, with zero newly exposed previously protected digits. Full-document coverage on TAB remained **0 of 127**. Review remains essential.

## Repository and evidence

The starting worktree was `fix/realworld-detection-hardening` at `d8b1fe4c980a67b7b1ffb7273f918e7ab530e734`. It had seven modified tracked files and twelve untracked files from the earlier hardening and research work. The baseline was a copy of that Python engine and the Phase 3 frozen library's active Horizon + Nym recipe, with the full legacy stack off. The source, Vault files, active profile and installed production library were outside the test write paths. The worktree was left uncommitted.

The 219-page research record and its evidence inventory supplied historical decisions. The six nested result archives supplied matched offset predictions, source identity, completed and incomplete jobs, operating variants and model revisions. The previous reports remain the historical record. Phase 4 scores use a separately versioned correction and distinguish offline span unions from engine output.

## Hardening and execution

- Coordinated case, docket and document reference lists recognize shared cues, adjacent numbering punctuation, line wraps, matching Unicode digit shapes and Arabic direction marks. Reference values retain their exact bounds and `ID_NUMBER` category. Public article, section, page and technical citations keep their own semantics when a case value repeats.
- Mixed bracketed and parenthesized email forms require explicit evidence of obfuscation. Validated whole addresses supersede truncated recognizer fragments before suppression. Offset mapping remains in source code points. Memory amounts retain their address guard.
- All-off requests return zero spans and zero calls. Installed model adapters skip inference for category selections they cannot emit. Selected custom phrases, explicit suppressions and required context keep their existing behavior.
- The sidecar returns complete detections or a specific failure. The controller reports latency, memory, invocation limits and cancellation. The desktop checks cancellation while the worker is blocked, terminates that worker and permits a fresh retry. A native process exit before a response is reported as an incomplete operation. In-process memory exhaustion has its own status.
- Stable contextual and ranking ties produce the same spans with the two detectors reversed. Provenance still measures agreement between distinct detectors. A bounded acronym rule recognizes explicit, unique abbreviations of organizations supported by independent detectors. These spans enter review under their source spelling. Vault identity normalization and replacement are separate from candidate generation.
- Opt-in token decoder v1 supports argmax with outside-label log-score bias, constrained native BIO and BIOUL transitions, whole-span confidence checks and Arabic mark and tatweel normalization with exact source mapping. Thresholds use the original softmax values. Profile documents with no decoder settings continue through their original adapter path.
- Standalone Traditional Entity Recognition uses installed spaCy or Stanza language assets for people, places and organizations. Shared rules run once. Full legacy profiles keep their Presidio recognizers and language behavior. The profile validator prevents using both legacy routes together.

The data path remains input text → structured anchors and selected detectors → policy validation and fusion → non-overlapping source spans → review → Rust replacement and optional SQLCipher persistence. Python and the review API use source code points. Rust verifies source slices against approved ranges and the frontend converts to UTF-16 for textarea operations. Export and restore preserve original source spelling. Feature traces stay in private evaluation processes.

## Profile installation and migration

The Python service publishes one recommended recipe and one custom-profile template. The frontend reads both from the same service as profile validation. `veil.default` version `1` requires the matching artifact hashes and canonical token adapters. A catalog row can be displayed without loading a model. Downloads require pressing the install button for each variant. Reviews show the source revision, size, license and supported languages.

In **Settings → Inference → Model Library**, install the missing pinned Small variants. In **Profiles**, save **Veil Default**, then press **Activate** on the saved profile. Saving alone leaves the currently active profile selected. Explicit activation verifies dependencies. A profile with changed settings can be saved as a custom profile. Existing schema 1 profiles, library IDs, mappings, import/export, repair and deletion workflows remain available. Profile and Vault databases use their existing schemas. For rollback, activate the previous profile or select **Use existing detection**. An older application can read old custom profile files. If exporting a Phase 4 recipe to an older application, remove the Phase 4 recipe marker and decoder options from a duplicate JSON file before import.

| Model or component | Rights and runtime | Status in Phase 4 |
| --- | --- | --- |
| Horizon Small INT8 | Apache-2.0, ONNX CPU, `a20835db9e671267b21a2951f5bf2c76e4901708`, 288.9 MiB | Default, broad PII and complementary person, organization, location and credential coverage |
| Nym Small INT8 | MIT, ONNX CPU, `4348999cd3c2e20c49615e9af7c6bbb45b64cd85`, 144.1 MiB | Default, broad PII and complementary name parts, addresses and identifiers |
| Nym Base INT8 | MIT, ONNX CPU, `0ed0242d67a30ca6a83e5f118506ff1e1daf83ca`, 370.1 MiB | Verified optional download with pinned INT8 tokenizer sidecar and complete native mapping |
| Horizon Base quantized | Apache-2.0, ONNX CPU, `ef0eff8e63c1711ec0c997c5ca9ea3b78a068684`, 644.4 MiB | Verified optional download and four-language inference smoke |
| CAMeLBERT MSA | Apache-2.0 model card, `54e2905e7c756883b00877cd48ed710a304af0d1`, local FP32 ONNX conversion | Verified Arabic-only import through the existing library. Conversion tools and weights stay outside the desktop runtime |
| spaCy and Stanza | Existing installed language packages and their upstream terms | Traditional-only optional component and compatible full legacy workflow |
| Veil semantic NER | Horizon encoder Apache-2.0, academic reproduction data includes MultiNERD CC BY-NC-SA 4.0 | Real base and tokenizer verified. Synthetic training/export smoke passed. Academic checkpoint and deployment clearance pending |
| CAMeLBERT Mix, GLiNER Multi and GLiNER2 | Archived research revisions with separate runtime or conversion work | Research evidence only. No verified desktop adapters for these variants in this change |
| OpenAI Privacy Filter | Apache-2.0 upstream, English archive | Archived experiment only. Its architecture and label semantics require dedicated runtime integration |
| Davlan XLM-R | Two archived initialization failures | Unresolved |
| Linear SVM, logreg, CRF | Research-trained lexical features | Deployment requires rights review and a safe non-memorizing export. No pickle-based runtime |
| NLI, QA, frozen embeddings | Archived auxiliary experiments | No demonstrated default role |

All four ONNX cards use the same download, content-addressed storage, adapter registry and profile workflow. A staged install validates the exact revision, file sizes and SHA-256, checks available disk space, rejects unsafe paths and publishes atomically. Generic raw graph downloads preserve their 512 MiB cap. Manifested ONNX packages have a 768 MiB graph cap and 1 GiB bundle cap. Quantized Base variants run locally with the existing optional ONNX dependencies. The two default model variants total **433.0 MiB**. Each uses the existing argmax 0.5 threshold, 512-token window and 64-token overlap. The contextual stage uses up to 1,024 proposals.

## Matched measurements

The replay selected 248 calibration rows, 224 exposed short rows across seven corpus-language strata, 127 full TAB documents, and all 164 fictional holdout rows. The same plans were used for B0, B1, B2 and the final recipe. The paper's test cohorts were already exposed. The MAPA sample has few independent source documents, and part of the general NER evidence uses row-level split proxies. Improvements below are descriptive regression results.

Calibration favored recall and complete mentions with precision and exact-boundary checks. The moderate Horizon candidate used argmax, minimum native score 0.25 and outside-label log bias −0.5. It improved calibration literal F2 from 93.15% to 93.47% and kept French legal calibration F1 within 0.4 points of B1. Larger Horizon bias reduced French calibration precision further. The Base swap and ExactSpan variant were screened on the same calibration subset. The exposed comparisons below were used as promotion gates, with validated structure and French legal privacy utility required.

| Profile or ablation | Calibration char F1 | Arabic IAHLT char P/R/F1 | French MAPA char P/R/F1 | Full TAB char F1 | Fictional char F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| B0, original hardening | 90.97% | 72.06 / 59.47 / 65.17% | 65.43 / 74.59 / 69.71% | 71.54% | 97.12% |
| B1, structural changes only | 90.97% | 72.06 / 59.47 / 65.17% | 65.43 / 74.59 / 69.71% | 71.68% | 97.12% |
| B2, Small pair with Horizon bias | 91.14% | 71.72 / 60.50 / 65.63% | 60.41 / 77.52 / 67.90% | 71.75% | 97.17% |
| P1, Nym Base + biased Horizon Small | 90.25% | 71.32 / 65.30 / 68.18% | 60.67 / 76.87 / 67.82% | — | 98.55% |
| Veil Default v1, final | 90.97% | 72.06 / 59.47 / 65.17% | 65.43 / 74.59 / 69.71% | 71.68% | 97.12% |

B2 and P1 improved neural coverage in some strata and increased excess masking in French. The French aggregate precision losses are 5.02 and 4.76 percentage points respectively. P1 also trailed B1 on calibration, where its precision was 86.40% and recall 94.46%. The policy preserves broad selected-category detection across all four languages and favors the existing complementary Small pair with the stronger structural core. The new rules provided the measured full-TAB gain. The default is the validated fallback while a semantic or specialized expansion is evaluated under a clearer privacy policy.

The final TAB literal counts were 65,109 gold characters covered, 23,999 extra characters masked, and 27,446 gold characters missed. The B0 values were 64,906, 23,999 and 27,649. Full positive fictional documents stayed at 137 of 160. The authored suite included 12 positive cases, four of them long, and 24 negative cases in the four supported languages. Veil Default masked 516 target and 31 extra characters, missed six target characters, fully covered eight positive documents and masked something in four negatives.

The legacy fixture runner also replayed B0 and the final implementation on four fixed diagnostic documents, 48 challenge cases and 48 synthetic cases. Literal character F1 was 99.57%, 91.67% and 80.53% for both runs. Those are this runner's results with the frozen Small pair and contextual recipe. Earlier fixture reports used different profile and evaluation settings.

The two detector orders agreed on all 636 paired non-TAB requests with the final implementation. Before stable arbitration, the B2 order permutations differed in exact category or range on 34 of 636 and in literal character coverage on one. Reordering changes scheduling, while final precedence is tied to evidence and source positions.

In exploratory Arabic-only profiles, adding CAMeLBERT MSA increased exposed IAHLT literal F1 from 65.17% to 73.50%, precision from 72.06% to 75.91% and recall from 59.47% to 71.23% on the same 32 rows. Adding only traditional NER to the pair yielded 72.92% F1 and 74.54% recall. On 22 Arabic NER calibration rows, the three F1 scores were 71.74%, 75.38% and 74.32% respectively. Both specialist profiles produced the same character scores as the default on the nine authored Arabic probes. Arabic normalization alone gained 1.16 points on the exposed rows and lost 3.60 points on calibration. CAMeLBERT is the strongest tested specialist candidate. A shipped Arabic expansion remains pending representative Arabic privacy evidence and a verified installable distribution artifact. The supported local import can be used in a custom Arabic profile today.

The aggregate archive reports literal and projected character, nonspace and alphanumeric counts, exact type, fragmented mentions, code digits, category breakdowns, true-negative masks, document length and cue strata, completion and stage coverage. The structured-field cue stratum uses the engine's bounded field pattern. It includes no general claim about semantic introductions. The archive contains no documents, snippets, candidate offsets, raw scores or Vault data.

The 32-row Arabic trace recorded 6,050 events with zero dropped events. Of 876 gold characters, 526 reached fusion and 521 survived final selection. This leaves 350 missed characters before fusion and five lost downstream. Across the archived matched 240 Arabic rows, the unreconciled semantic union moved literal F1 from 65.53% to 80.08%. The same union moved matched French MAPA literal F1 from 63.04% to 58.26%, with 275 additional covered characters and 1,030 additional masked characters outside the annotations. MAPA annotation policy may treat some of those locations or organizations as incidental. These unions remain a screening measurement.

## Resource profile and evidence limits

The target laptop has an i5-1335U, 16 GiB class memory, NixOS and CPU-only PyTorch. Before staging, the project volume had 109 GiB free. Across the 763 requests, Veil Default measured 253 ms median, 5,096 ms p95, 12,014 ms maximum and 1,588 MiB peak process RSS. The first request, with cold model sessions, took 11.36 seconds. B0 measured 118 ms median, 4,199 ms p95, 14,091 ms maximum and 1,607 MiB peak, with a 5.11-second first request. Runs overlapped local experiments and builds. These timings establish completion and resource ranges on this device and should not be interpreted as isolated speed comparisons.

Nym Base and Horizon Base separately initialized in 8.50 and 8.86 seconds under the same concurrent workload. Their smoke process peaks were 1,401 MiB and 2,035 MiB. The P1 engine replay peaked at 2,405 MiB. Default activation verifies the two models sequentially. Inference sessions stay reusable in the sidecar until unload, cancellation or restart. No whole-run or per-model result caching was added.

The Vault's processing history stores processed and original text for pseudonymization, plus counts and project identity. It does not record reusable verified detections, model graph identity, entity settings or inference configuration. The separate profile database stores installed artifact and profile configuration. In-session review can rebase existing reviewed spans against an edit and flag stale spans. Those records do not establish an inference cache. No database, history, crypto or restoration changes were needed.

Official TAB uniform and information-weighted precision use the pinned upstream evaluator and report direct and quasi entity recall across annotators. From B0 to the final profile, official direct entity recall rose from 96.97% to 97.93%, quasi entity recall rose from 79.90% to 82.07%, and uniform token precision rose from 65.76% to 65.79%. Information-weighted token precision was 70.01% for both B1 and the final profile. The local character and direct-code rules use union over annotated source offsets. Model coverage of those spans is an incomplete proxy for re-identification risk. The official uniform path uses `en_core_web_md==3.8.0` and `intervaltree==3.1.0`. The BERT scoring path uses a fixed local safetensors snapshot. [Upstream TAB evaluator](https://github.com/NorskRegnesentral/text-anonymization-benchmark/blob/558e09e26d6b36f5f78440074e6a233946d98bd9/evaluation.py)

## Semantic training and verification

`evaluation/phase4_semantic.py` checks the cloud cohort and training-row fingerprints, exact training rows and token window counts, exact-text and recorded-group partition overlap and base artifact hashes. The archived reproduction is 2,580 rows, 2,604 windows, 140,496,391 parameters, seed 42691, 256 tokens with 32-token stride, seven ordered BIO tags, three epochs of encoder/head AdamW and CUDA AMP where available. It uses eager attention for the tested export path. It writes a private resumable checkpoint on completed epochs and can export a FP32 ONNX classifier with tokenizer, checksums and provenance. The archive's selected semantic decode was `finetune-bio`.

The local preflight reproduced all rows and windows. A CPU batch on two authored probes trained and exported successfully. Eight Unicode and overflow windows met logit tolerance and preserved argmax, with maximum absolute difference 0.000114. Those synthetic smoke weights make no quality claim. There was no CUDA device. Full academic retraining, evaluation of its resulting spans and deployment review are pending. MultiNERD training rights remain distinct from the encoder's Apache license. Keep academic weights private until rights and scope are resolved. [Horizon base revision](https://huggingface.co/Horizon-Labs/multilingual-embedding-small/tree/033028575b040790aef3064b2a045245ee54d238) · [MultiNERD terms](https://huggingface.co/datasets/Babelscape/multinerd)

The CAMeLBERT converter allows only the checked vendor tensor checkpoint through PyTorch weights-only loading. It produces a schema 1 package for Arabic `PERSON`, `ORGANIZATION` and `LOCATION`. The native `MISC` group is explicitly ignored. FP32 parity was within 0.000008 across three windows. The short probe yielded people, organization and location spans. A long diacritized probe yielded zero predictions even though the complete token windows ran. The model is an optional specialist import and needs both privacy-policy and coverage evaluation. [CAMeLBERT model card](https://huggingface.co/CAMeL-Lab/bert-base-arabic-camelbert-msa-ner/tree/54e2905e7c756883b00877cd48ed710a304af0d1)

A supervised privacy verifier needs explicit candidate-level labels under a stated policy. Partially annotated MAPA, TAB and NER masks cannot supply reliable negatives for that training task by themselves. `evaluation/phase4_review.py` takes a permissioned local corpus with one role per recorded source group, a frozen profile and an explicit policy. It presents a candidate and nearby text only on the local terminal. Mark sensitive only when the mention would be protected under that policy, ordinary only with positive evidence and unknown when the annotation or policy is incomplete. The saved observations include an offset, hashed group, category, stage provenance and judgment. They exclude text and model scores. Use a separate annotation of missing mentions to measure generation ceiling. Keep annotator disagreements and unknowns outside supervised negative labels. No subject-specific policy or verifier is enabled by default.

## Reproduction

The sanitized archive is `~/Downloads/Veil_Phase4_Integration_Aggregates.zip`. The run includes the frozen input fingerprints, fixed recipes, model checksums, aggregate comparison counts, official TAB results, synthetic export parity and source hashes. The source research and private run checkpoints should stay in separate local folders.

Open the Nix development shell and run the locked suites from the repository root. The Rust command includes the opt-in functional tests and excludes the synthetic database timing benchmark.

```sh
nix develop .#nixos-x11
export PYTHONPATH="$PWD/engines/python"
engines/python/.venv/bin/python -m unittest discover -s engines/python/tests -v
(cd apps/desktop/src-tauri && cargo test --locked --lib -- --include-ignored --skip database::benchmark::compare_legacy_and_sqlcipher)
(cd apps/desktop && node --experimental-strip-types --test tests/*.test.mjs && npm run lint && npm run build)
git diff --check
```

For matched target replays, copy the frozen research library outside the live application data directory. Point `--library` at that copy. Supply an exported recipe with the IDs in that library, or omit `--recipe` to replay its copied active recipe. Reusing a results directory requires identical run identity and checkpoints.

```sh
engines/python/.venv/bin/python engines/python/evaluation/phase4_replay.py \
  --phase4 ../veil_phase4_local/cohort.private.jsonl \
  --study ../veil-realworld-study-v1/prepared.jsonl \
  --library /path/to/private/frozen-library-copy \
  --results /path/to/private/results

engines/python/.venv/bin/python engines/python/evaluation/phase4_archives.py \
  --archive ../Veil_Phase4_All_Results.zip \
  --cohort ../veil_phase4_local/cohort.private.jsonl \
  --output /path/to/private/archived-corrected.json
```

Use `phase4_aggregate.py` with the same `--phase4` and `--study` files, a list of run roots under `--runs`, an optional `--baseline` run name and a private `--output` JSON path. Add `--tab-evaluator /path/to/pinned/evaluation.py` for official TAB figures and `--tab-weights /path/to/pinned/bert-base-uncased` for weighting. The BERT files and hashes are in `TAB_WEIGHT_FILES`. Adding `--zip` emits the aggregate without offsets or text.

In a private research environment, keep the existing engine's dependencies and add pinned Transformers 4.57.6, Hugging Face Hub 0.36.2, Tokenizers 0.22.2 and Safetensors 0.7.0. The tested CPU environment used PyTorch 2.15.0+cpu and NumPy 2.4.6. The historical GPU run used PyTorch 2.14.1+cu130. Stage only the exact files in `BASE_FILES` from the pinned encoder revision, verify their SHA-256 and use a new private output directory. On CUDA, run the applicable approved private academic reproduction locally. Keep the legal regression data out of hosted notebook uploads.

```sh
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
python engines/python/evaluation/phase4_semantic.py \
  --base /path/to/private/pinned-encoder \
  --cohort ../veil_phase4_local/cohort.private.jsonl \
  --output /path/to/private/academic-run \
  --device cuda --academic-reproduction --export

python engines/python/evaluation/phase4_camel.py \
  --source /path/to/private/pinned-camel-msa \
  --output /path/to/private/camel-onnx
```

For CAMeLBERT, stage the files listed in the converter from the pinned upstream revision. Import the produced `bundle` folder from Model Library, validate it with **Load and validate**, and add it to an Arabic-only custom profile. For a synthetic parity check of the semantic encoder, replace the academic cohort and training flags with `--smoke --device cpu --export`. For a training preflight, use `--prepare-only`.

## Desktop verification

NixOS passed 170 Python tests, 79 Rust functional and opt-in tests, and 25 Node tests. ESLint, the production Vite build and `git diff --check` passed. The synthetic Rust database timing benchmark was excluded. The Firefox BiDi test exercised Settings navigation, keyboard focus, disabled categories, draft retention, download confirmation and background jobs with mocked IPC. The native Tauri WebKit session used tauri-driver 2.2.0 and an isolated Xvfb display with disposable XDG data. It saved the backend recipe without selecting it, explicitly activated it, detected five verified Unicode source spans, anonymized without creating a Vault, then created a disposable passphrase Vault and verified pseudonymization and exact restoration. A native 477,750-byte detection cancelled in 225 ms including the test's 150 ms scheduling interval and accepted a clean retry. A separate low-latency-budget test returned the expected timeout. Windows and macOS remain untested in this run.

For a manual smoke, start `npm exec tauri dev` from `apps/desktop` in the Nix shell with isolated `XDG_DATA_HOME`, `XDG_CONFIG_HOME` and `XDG_CACHE_HOME`. Install or import the pinned Small models, save and activate Veil Default, then analyze a fictional coordinated reference with one separately cued public citation and a parenthesized email. Verify each review bound, choose anonymize, create a disposable test Vault, choose pseudonymize and restore. Use a separate synthetic long document to exercise Cancel, then retry the short document.
