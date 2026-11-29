# Veil Phase 5 semantic correctness

Veil Default v1 remains the recommended profile. The recipe uses Horizon Small and Nym Small, shared structured rules, contextual-region and linear candidate generation, taxonomy-aware fusion, Veil category priority, and source-offset verification. The Phase 5 review and Vault changes apply to existing profiles. Candidate verification and GLiNER extraction are explicit custom-profile choices.

## Baseline and scope

The worktree started on `fix/realworld-detection-hardening` at `5e7eb742bf42c710dccc25da8d1c75f04df23f0a`, the same commit returned by the upstream main ref. The three untracked mandate files were present at the start. All 176 files in the current-source ZIP matched an independent archive of the commit. The prior PDF research record, six nested result archives, Phase 4 integration aggregates, implementation review, and frozen cohort and model catalogs supplied the selection and provenance evidence. The B0 replay matched all 763 archived outputs by request ID, full offset and category. Data, weights and plan fingerprints matched. The fresh run enabled research tracing.

All benchmark model catalogs, desktop app data, and SQLCipher Vaults were disposable or copied from research fixtures. The implementation requires no database migration and preserves the v1 recipe document and schema-1 profile imports. No active user profile, live Vault, commit, or remote ref was modified.

| Weakness | Phase 5 outcome |
| --- | --- |
| Missed entities | Original detector pair retained. Optional schema-conditioned GLiNER extraction adds some named spans. The Arabic-only CAMeLBERT specialist can now run inside a multilingual profile. |
| Incorrect categories | An experimental occurrence-level verifier makes bounded corrections when contextual evidence supports them. Ambiguous and disabled-category corrections require individual review. |
| False positives | Review acts on one occurrence by default. Exact-text discovery is explicit and yields pending suggestions. Candidate verification can reject technical measurements and abstains on weak evidence. Broader ordinary-word discrimination remains incomplete. |
| Inaccurate boundaries | Optional repair uses within-occurrence evidence for split names, Arabic reporting verbs and some attached locatives. Arabic and multilingual windows preserve original code points. Unseen or ambiguous boundaries remain for review. |
| Inconsistent identities | Confirmed document-local links share tokens. Identical spellings can explicitly receive distinct tokens. The original full document restores exactly from Vault history. |
| Indirect identification | English gains a review-only cue for explicit unique-role descriptions with an affiliation. User-protected phrases still work for all supported languages. External uniqueness and unrestricted relationship inference remain open. |

## Engine and profile behavior

Phase 4 sent independent and contextual suggestions into fusion, reconciliation and ranking. Phase 5 can apply candidate decisions after source and policy checks and before fusion. The optional `evidence-verifier-v1` stage uses the existing registry, controller, request, exact-span deduplication and final selector. A candidate ID binds the original offset pair and canonical hypothesis. The decision contract supports accept, reject, reclassify, repair and abstain, with bounded reason codes and an individual-review flag. The admitted data carries the source spelling and detector provenance. Evidence includes the immediately preceding or following context for that particular occurrence. Scores are raw recognizer signals.

Validated or field-backed spans and explicit phrases keep their original ranges against weak evidence. Proposed changes pass original-source, enabled-category, anchor and policy checks. Exact rejected hypotheses and newly generated overlapping replacements cannot re-enter through reconciliation. This stage can correct generated alternatives but cannot recover a span missed by every generator. Conservative boundary repairs require a corroborating candidate. Untyped ambiguity, low confidence and absent model output preserve the candidate or require explicit review. Read-only offset diagnostics are opt-in for local research. [Split-NER](https://aclanthology.org/2023.acl-short.36/) · [Structured prediction calibration](https://aclanthology.org/2020.acl-main.188/)

Schema 1 continues to carry each step in a declared order. Model scheduling uses the current request language and the enabled canonical classes that the adapter can emit. Language-scoped algorithms follow the same scheduling contract. Each language that executes contextual classification needs an applicable generator. Every language keeps the shared core and global fusion and ranking. The profile editor and saved card identify languages with no optional detector. Runtime diagnostics show the selected language, invocations, errors, and language or category skips. An all-off request performs zero model calls. Required runtime or artifact failures abort explicit activation or the applicable request. Successful activation releases sessions outside the selected recipe. Loaded sessions are reused within the active profile.

The profile editor retains legacy and advanced component IDs. Learned fusion and the earlier contextual classifier retain their existing contracts. The new verifier is an optional stage, with the same mandatory source verification as the other components. The deterministic and native suites cover suppression, validated references, protected phrases, selected categories, request budgets and cancellation. No additional taxonomy categories or inferred document languages were added.

## Model assets and runtime

| Model | Revision | Rights and use |
| --- | --- | --- |
| Horizon Small INT8 | `a20835db9e671267b21a2951f5bf2c76e4901708` | Apache-2.0. Default v1 and optional custom ONNX CPU profiles. |
| Nym Small INT8 | `4348999cd3c2e20c49615e9af7c6bbb45b64cd85` | MIT. Default v1 and optional custom ONNX CPU profiles. |
| Horizon Base quantized | `ef0eff8e63c1711ec0c997c5ca9ea3b78a068684` | Apache-2.0. Existing optional verified ONNX download. |
| Nym Base INT8 | `0ed0242d67a30ca6a83e5f118506ff1e1daf83ca` | MIT. Existing optional verified ONNX download. |
| CAMeLBERT MSA | `54e2905e7c756883b00877cd48ed710a304af0d1` | Apache-2.0 upstream. Reused the verified Phase 4 local FP32 ONNX conversion, Arabic only. |
| GLiNER2.5 Multi | `7b005274e82da37dcf1f5fd9d6a2ef413c6a004c` | Apache-2.0 as declared upstream. Optional, verified executable CPU adapter with experimental accuracy. |

Veil ships GLiNER extraction with a fixed described schema for PERSON, ORGANIZATION and LOCATION. The `0.50` threshold is versioned with the adapter. The Apache-2.0 `gliner2==2.2.0` wheel has SHA-256 `649ec00350a2c337640ac980d5dd1b5a44402aaa59cdca9a4619b11f13d9d803`. The staged runtime used PyTorch 2.15.0+cpu, Transformers 4.57.6, Tokenizers 0.22.2, Safetensors 0.7.0, Hugging Face Hub 0.36.2 and NumPy 2.4.6. The base ONNX runs used ONNX Runtime 1.32.0, ONNX 1.23.2, NumPy 2.4.6 and Tokenizers 0.23.3. The optional lock is in `engines/python/requirements-gliner.txt`. [Pinned model files](https://huggingface.co/fastino/gliner2.5-multi-v1/tree/7b005274e82da37dcf1f5fd9d6a2ef413c6a004c) · [Pinned runtime wheel](https://pypi.org/project/gliner2/2.2.0/)

| GLiNER asset | Bytes | SHA-256 |
| --- | ---: | --- |
| `model.safetensors` | 1,149,461,028 | `c1ff4ec0bc00031c15530b8f3c33d3677f27949e6a0cb52e1247a6224b6c5395` |
| `config.json` | 4,104 | `3e4a96bf01da1094180f2d8998411c1a9fd6e2ae4b5b3e4bc6950318cee95bb7` |
| `encoder_config/config.json` | 857 | `fa4f9ef2903b5369ab172333aae4574e6a476511d7465845cf59f8360ee18716` |
| `tokenizer.json` | 16,035,853 | `c62446df87ae18ec98b133f8f84fc449a07cc89bbf8ef192a4cb5f9c53777a7a` |
| `tokenizer_config.json` | 645 | `0bf3ea0873234bd9bfdd3853c440395009ac6365a925b91654daed5396d655e1` |

The 1,165,502,487-byte checkpoint uses a native mDeBERTa v3 encoder and the released boundary-extraction architecture. The default upstream encoder loader enables remote-code trust internally. Veil constructs the native encoder and boundary extractor explicitly, uses only the pinned local files, loads safetensors with exact keys, and runs under the offline audit hook. The authorized package alone receives a larger size allowance while generic imports keep their existing caps. ZIP traversal, unexpected files and wrong hashes remain fail-closed. The runtime calls the released local boundary API with descriptions, confidence and offsets and requests overlapping alternatives. Window scheduling uses at most 1,000 original code points with a 160-character overlap and a strict 2,048 encoded-token check including schema. The collator raises on preprocessing failures and the adapter checks every returned source slice and finite score. Violation, cancellation and budget exhaustion return an incomplete request. [GLiNER architecture](https://arxiv.org/abs/2507.18546) · [Local extraction and long-context API](https://github.com/fastino-ai/GLiNER2/blob/main/tutorial/12-long_context.md)

The released span-attribute and relation APIs work with extracted entities. The alternative contextual screen marked one supplied occurrence in a classification input. It did not provide reliable occurrence sensitivity or calibrated scores. The Phase 5 verifier uses the deterministic evidence path. No secondary classifier, research checkpoint, ONNX approximation or automatic user-policy change was needed. Prior Base alternatives and global decoder overrides remain optional after the Phase 4 French legal regressions. READI and CorefUD informed the separation of semantic types, masking policy, and link evaluation. [Classification API](https://github.com/fastino-ai/GLiNER2/blob/main/tutorial/1-classification.md) · [Span attributes](https://github.com/fastino-ai/GLiNER2/blob/main/tutorial/13-span_attributes.md) · [IBM READI](https://research.ibm.com/publications/pragmatic-de-identification-of-cross-domain-unstructured-documents-a-utility-preserving-approach-with-relation-extraction-filtering) · [CorefUD](https://ufal.mff.cuni.cz/corefud)

## Review and restoration

An individual Accept or Reject affects only that source range. The explicit **Find repeated text** action proposes further occurrences for individual confirmation. It respects occupied ranges, existing rejections and detector suppression. Matching text and category are display grouping keys. The repeat navigator lets the reviewer inspect each context. Bulk accept and bulk processing exclude pending items that require individual confirmation, including contextual corrections and indirect descriptions. Manual review can still approve or correct an exact range.

After accepting both mentions, select **Find identity links**. Veil can propose a unique surname, title or initial plus surname, expressly declared acronym, or unique shortened organization name. Same-spelling semantic mentions can be given separate tokens. A confirmation binds the exact source, project, occurrence IDs, categories and offsets. Source or review edits, reanalysis and workspace scope changes invalidate the frontend confirmation. Rust recomputes and validates each group against the approved spans before any rendering. A member cannot enter two confirmed groups. Multiple plausible surname antecedents or colliding acronym expansions block an alias proposal.

Confirmed aliases share the representative's token for this document. Pseudonymization preserves the canonical representative mapping and commits it in the existing transaction with the complete original and processed document. Separate-token decisions reserve token numbers without saving a surface mapping for those mentions. Conflicting saved alias mappings or a representative token present in the source abort the linked transaction. Anonymization uses only the document allocator. Replacement plans retain each original offset and spelling for export. Exact restoration uses encrypted project-scoped history and reproduces the entire original. A standalone file with one token for multiple spellings has insufficient information to reconstruct them. Legacy value pooling still applies to identical accepted spellings without an explicit separate-token decision.

The implementation uses `apps/desktop/src/reviewActions.ts` and `App.tsx` for review, `apps/desktop/src-tauri/src/identity_links.rs` for proposal and validation, and the existing `protection.rs` and `database/repository.rs` replacement and transaction APIs. No persistent alias graph, raw inference cache, plaintext sidecar or export sanitization mechanism was added. The existing DOCX limitations and warnings still apply.

## Evaluation and selection

The predeclared engineering gates required zero new direct-code exposure, complete processing, preserved source integrity, selected categories, exact restoration, and no implicit acceptance of ambiguous repeats. A semantic candidate needed at least two percentage points of character or exact-type recall improvement on a target stratum without a precision drop exceeding two percentage points in French legal data or comparable protected strata. A new default also required an independently annotated natural privacy corpus.

The 763-request plan contains 248 calibration rows, 224 exposed short rows, 127 complete TAB legal documents and 164 exposed fictional rows. Authored probes include the six requested natural-prose strings, long documents, Unicode, technical and ambiguous negatives, and multilingual fictional variations. French Delmas is marked ambiguous and excluded from fine-type gold. General monetary amounts are outside the enabled taxonomy. TAB uses its original annotators and subject-specific policy. MAPA, IAHLT and MultiNERD supply regression evidence, with relatively few independent source groups in some strata and unknown upstream training overlap. MAPA and IAHLT carry CC BY 4.0, TAB carries MIT, and MultiNERD carries CC BY-NC-SA 4.0. Evaluation used the existing local copies. No corpus or academic weights were redistributed. [TAB evaluator and guidelines](https://github.com/NorskRegnesentral/text-anonymization-benchmark/tree/558e09e26d6b36f5f78440074e6a233946d98bd9) · [MAPA paper](https://aclanthology.org/2022.legal-1.12/) · [IAHLT card](https://huggingface.co/datasets/HebArabNlpProject/arabic-iahlt-NER) · [MultiNERD card](https://huggingface.co/datasets/Babelscape/multinerd)

| Comparison | Matched scope | Character precision / recall / F1 |
| --- | --- | --- |
| B0 committed Phase 4 and B1 final | 248 calibration | Both 87.55 / 94.67 / 90.97% |
| B0 and B1 final | 127 full TAB legal documents | Both 73.07 / 70.35 / 71.68% |
| B0 and B1 final | 164 exposed fictional documents | Both 98.29 / 95.99 / 97.12% |
| B1 and S1 with GLiNER | 22 French legal calibration rows | 61.44 / 75.16 / 67.61% → 36.36 / 85.53 / 51.03% |
| B1 and S1 with GLiNER | 32 French legal exposed rows | 65.43 / 74.59 / 69.71% → 34.31 / 91.53 / 49.91% |
| B1 and S1 with GLiNER | 32 Arabic NER exposed rows | 72.06 / 59.47 / 65.17% → 62.46 / 86.99 / 72.71% |
| B1 and S4 with CAMeLBERT | 240 Arabic NER exposed rows | 70.06 / 60.97 / 65.20% → 74.23 / 75.67 / 74.95% |
| B1 and S4 with CAMeLBERT | 51 Arabic calibration rows | 89.19 / 88.78 / 88.98% → 88.35 / 92.08 / 90.17% |

B1 matched every B0 range and category on the 763-request plan. TAB retained 140 of 145 completely covered direct codes, 16 exposed code digits, and zero newly exposed digits. Both runs covered 65,109 annotated characters, masked 23,999 extra characters, and missed 27,446 annotated characters. Exact boundary F1 was 46.26%, and projected exact type F1 was 42.10%. Complete coverage remained 0 of 127 TAB documents and 137 of 160 positive fictional documents. The pinned official evaluator freshly reproduced 97.93% direct entity recall, 82.07% quasi entity recall, and 65.79% uniform token precision. Information-weighted token precision was 70.01% from the verified Phase 4 weighted run on identical masks. The duplicate weighted run stopped at 103 of 127 documents on its first pass after parity was established. The published weighted result uses the earlier pinned run.

S1 completed all 472 calibration and exposed short requests. The remaining 291 requests in its original plan were not run after the precision gate failed. French legal calibration added 33 covered characters and 326 additional outside-annotation masks. Exposed Spanish legal precision fell from 48.97% to 17.99%, with 4 more covered characters and 521 additional masks. Spanish legal calibration was unavailable. In the 32 Arabic NER rows GLiNER recovered 241 annotated characters and added 256 outside-annotation masks. An Arabic-only 41-request ablation showed that removing Horizon from the GLiNER combination raised exposed Arabic F1 from 73.55% to 76.25% on the 16 matched exposed rows. Removing Nym lowered it to 69.96%. These small, domain-specific ablations do not support removing either model from v1. The earlier Base comparisons and the new precision failures provided insufficient reason to stage another larger-model sweep.

The original S2 verification replay completed 763 requests and produced 1,551 accepts and 13,536 abstentions with identical published ranges and types. S3 added GLiNER and the verifier on a fixed short screen of 200 matched requests. It registered 119 accepts, 971 abstentions and two repairs. On 116 calibration requests, 3,112 of 3,169 annotated characters reached fusion and 3,111 survived selection. The repairs caused no loss of annotated characters in the screen. The verifier did not remove the model's broad excess masking. The older S2 and S3 run manifests preserve the original rule scope. The final Arabic repair replay completed all 124 matching baseline-pair requests and 37 GLiNER-combination requests. It recorded four and two repairs respectively, with zero annotated characters removed in candidate adjudication. The scoped run and the authored prose checks evaluate the narrow changes as exposed regressions.

The marked-context neural classification screen correctly classified 12 of 24 development occurrences with inline marking and 11 of 24 with additional target instructions. It made eight and five incorrect decisions respectively with raw scores at or above 0.80. No model-score suppressions were deployed. The authored controls exercise all five verifier actions and protected-anchor handling. Annotator-derived thresholds, natural negative validation and probability calibration remain pending.

CAMeLBERT's expanded Arabic run completed 332 requests with 40 fewer missed characters in the exposed fictional component and 861 additional covered characters in the exposed IAHLT component. On 240 Arabic NER rows it fully covered 102 of 198 positive rows, up from 79, and masked content in 16 of 42 negative rows, up from 15. This supports the optional specialist as a custom profile. It does not establish a general Arabic privacy default. A separate 18,146-character vocalized probe scheduled five model calls in both decoder variants. Source-offset normalization improved complete mentions from one of four to three of four. The short vocalized case improved from two to four. This isolated probe did not justify enabling normalization across the profile.

| Requested fictional case | Fully covered / required in v1 after Phase 5 | Exact category and boundary in v1 after Phase 5 |
| --- | ---: | ---: |
| English structured | 6 / 6 | 6 |
| English aliases | 8 / 8 | 6 |
| English ambiguity | 4 / 6 | 3 |
| Arabic natural prose | 7 / 8 | 5 |
| French legal | 10 / 10 | 9 |
| Spanish prose | 10 / 10 | 9 |

In the English ambiguity case, the extraction-and-verifier profile covered six of six mentions with four exact categories and boundaries and five extra masked characters. It distinguished the second occurrence as broad LOCATION rather than forcing the COUNTRY subtype. On the Arabic natural-prose fixture, the specialist with verification and the verified GLiNER combination each covered all eight mentions with seven exact types and boundaries. Each dropped the reporting verb, preserved the supervisory word, trimmed organization punctuation, and routed the generic organization reference to individual review. Quick processing masked 14 characters outside the policy annotation, down from 35 with v1. The relative date and the exact surname subtype remain sources of disagreement.

Across all 59 fictional fixtures, displayed-candidate character F1 moved from 94.22% to 95.50% with v1. The gain was a single exact 40-character indirect role description that requires explicit acceptance. The original six prose cases had identical v1 spans. The experimental GLiNER combination had substantially higher outside-annotation masking on long controls, which reinforced the decision to keep it optional. Candidate accuracy was evaluated separately from links. On authored reviewed spans the proposal tests recovered seven expected alias pairs and produced zero wrong merges in the tested surname, acronym and cross-category ambiguity controls. These counts describe small deterministic fixtures.

The contended CPU runs produced the following process measurements. Cold values are first requests including model load. Median and p95 are warm request values, and peak is process RSS. Length-stratified counts and timings are in the archive. Runs overlapped builds and other measurements, so the timing deltas do not isolate a performance change.

| Configuration | Cold seconds | Warm median seconds | Warm p95 seconds | Peak MiB | Model calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| B0 | 6.19 | 0.155 | 2.79 | 1,597 | 2,026 |
| B1 final | 28.46 | 0.442 | 7.28 | 1,711 | 2,026 |
| S1 short screen | 32.23 | 1.697 | 3.92 | 3,895 | 1,423 |
| S4 Arabic comparison | 28.59 | 0.708 | 2.63 | 2,829 | 996 |

Veil Default v1 remains the quality-first recommendation for general use because it met the regression gates and the stronger extractors had domain-specific limits. The Arabic specialist is the best supported optional extension where the document language is Arabic. The added contextual stage also remains explicit and experimental.

The public archive reports literal and projected character scores, exact categories, exact boundaries, complete mentions and positive documents, negative-document masks, direct code digits, per-stratum failures, and aggregate decisions and candidate ceilings. Literal masks treat all displayed detections as reviewed and approved. The quick-processing metric excludes pending individual-confirmation suggestions. Characters outside benchmark annotations are reported as such, since a broader selected-category policy can legitimately include some of them. TAB official entity recall and weighted precision use their native definition. TAB document coverage uses the custom complete-character criterion. Source groups and matched counts are recorded as part of the evidence. Small or unverified groups support descriptive comparisons. No independent human review or probability calibration was available.

For independent follow-up, lock permissioned natural documents by source organization, subject and document family before development. Cover distinct English, French, Spanish and Arabic legal, business, email and administrative strata, with ordinary-word negatives and explicit descriptions. Have two reviewers annotate exact type and boundary, protect/leave/unknown under a written policy, and document-local identity pairs including cannot-link pairs. Adjudicate disagreements locally. Measure both missed generation and incorrect decisions, confidence and abstention by language, linked wrong merges, and document coverage. Publish counts and paired cluster intervals only for strata with enough independent groups. This is the missing evidence for promoting a semantic v2 or fitting a supervised verifier.

## Install and roll back

For v1, install the pinned Horizon and Nym Small variants in **Settings → Inference → Model Library**. Save **Veil Default** in **Profiles** and select **Activate** when ready. Saving, importing or duplicating a recipe does not select it. To roll back, explicitly activate the previous saved recipe or choose **Use existing detection**. For an Arabic specialist, import the verified converted CAMeLBERT bundle and select it as an additional detector in a custom copy. Other document languages skip it. Preserve the original v1 recipe as a separate saved entry.

GLiNER's pinned package is available through **Model Library** and needs the optional CPU runtime. Use a dedicated Veil Python environment for installation and review dependencies before replacing an existing engine environment. Install the CPU build of Torch 2.15.0 and the pinned packages in `engines/python/requirements-gliner.txt`. For an offline bundle import, place the five checksum-verified files in an isolated folder with this manifest.

```sh
PYTHONPATH=engines/python engines/python/.venv/bin/python -c \
  'import json; from veil_engine.semantic_specs import MANIFEST; print(json.dumps(MANIFEST, indent=2))' \
  > /path/to/staged-gliner/veil-model.json
```

The pinned CAMeLBERT conversion is also available as a private import folder at `/home/bassbess/Downloads/veil-phase5-private-n56m_omq/verified-camel-bundle`.

In Model Library choose **Import directory**, then **Load and validate**. Duplicate a baseline profile, add the GLiNER span detector, save it and explicitly activate the copy to experiment. An absent runtime produces a visible model-unavailable error. Deactivate the experiment before removing an in-use model. The existing ONNX-only runtime remains sufficient for v1. No bundle weights are checked into the repository.

## Verification and reproduction

The NixOS development shell used Python 3.12.15, Node 22.23.3, Rust 1.99.0 and Vite 8.3.5. The machine was an Intel i5-1335U with approximately 16 GiB RAM and CPU-only inference. This run validated Linux. Native Windows and macOS verification remains pending.

```sh
nix develop .#nixos-x11
export PYTHONPATH="$PWD/engines/python"
engines/python/.venv/bin/python -m unittest discover -s engines/python/tests -v
(cd apps/desktop/src-tauri && cargo test --locked --lib -- --include-ignored --skip database::benchmark::compare_legacy_and_sqlcipher)
(cd apps/desktop && node --experimental-strip-types --test tests/*.test.mjs && npm run lint && npm run build)
git diff --check
```

The final NixOS checks passed 186 Python tests, 86 Rust functional and opt-in tests, 27 Node tests, ESLint, the production build and `git diff --check`. The existing SQLCipher timing benchmark was excluded. Firefox at 850 px passed the existing settings scenario with mocked IPC. Native Tauri WebKit with disposable XDG directories and an isolated passphrase Vault passed mixed-language specialist scheduling, explicit profile save, duplicate, edit and activation, missing optional GLiNER runtime, occurrence-level review, link confirmation and source-edit invalidation. It verified anonymization without Vault creation, linked pseudonymization, exact history restoration, project isolation, stale-link rejection and restore denial after lock. A native 477,750-byte request cancelled in 251 ms including the test's 150 ms trigger delay, then retried successfully. It also reported a selected latency-budget timeout.

A separate offline GLiNER boundary test reached real model execution at exactly 500,000 UTF-8 bytes and returned the configured 2-second timeout without a partial result. At 500,001 bytes it returned an unsupported-input error with zero model calls. A short retry completed. Full 500,000-byte GLiNER throughput within the ordinary 170-second deadline remains unverified. Existing formatted DOCX replacement and database migration tests also passed.

Run benchmark replays against a disposable catalog and copies of fixed model assets. The existing Phase 4 harness accepts `--all-authored` for both fictional sets, `--phase5-only` for the new authored set, and the original `--authored-only` for Phase 4. The scoped specialist comparison uses `--no-tab --only-language ar --exposed-cap 240`. The mark-context experiment calls `engines/python/evaluation/phase5_context_screen.py /path/to/staged-library` with the optional runtime present.

```sh
engines/python/.venv/bin/python engines/python/evaluation/phase4_replay.py \
  --phase4 ../veil_phase4_local/cohort.private.jsonl \
  --study ../veil-realworld-study-v1/prepared.jsonl \
  --library /path/to/disposable-library --results /path/to/private-results \
  --recipe /path/to/frozen-profile.json --trace
```

`phase4_aggregate.py` uses the same cohort paths, `--runs` run directories, `--baseline` baseline directory name and `--output` private aggregate path. Use the pinned upstream evaluator and frozen local TAB assets for official scores. The Phase 5 archive contains aggregate results and content-free provenance. Private checkpoints and native replay scripts stay outside the repository.

The sanitized benchmark archive is `/home/bassbess/Downloads/Veil_Phase5_Integration_Aggregates.zip`. It contains 27 entries and passed ZIP integrity and aggregate-field checks. Its SHA-256 is `2421315dfafac4df31a61cbb767fa8673457c391dd8b0f9c7e027b94962ad027`.

Private checkpoints, exact recipes, promotion criteria, and native verification scripts are in `/home/bassbess/Downloads/veil-phase5-private-n56m_omq`. That directory uses owner-only permissions. Its checkpoint files include per-request offsets and are intended for local reuse. The archive includes no source text, offsets, row identifiers, model weights or Vault data.
