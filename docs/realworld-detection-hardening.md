# Real-world detection hardening

The change recovers complete document references using the existing `ID_NUMBER` category. On 127 exposed TAB test documents, the pinned neural pair recovered 125 additional full direct-code mentions and closed 135 digit gaps relative to archived Phase 3. The replay found no newly visible digits in any of those direct-code mentions. This supports reviewing the structured fix. It leaves broader detection and quasi-identifier performance open.

## Production changes

- The reference rule requires adjacent case, application, docket, file, claim or related language-specific cues in English, French, Spanish and Arabic. Its bounded shape accepts a slash-separated serial and suffix, including short series prefixes, selected bidi marks and a local line wrap. It emits one original-source span. It expands exact normalized repeats only within the same document and excludes separately cued citations and calculations. Calendar-shaped repeats require an explicit cue at each occurrence.
- The rule uses the existing anchor, suppression and selection paths. `ID_NUMBER` remains independently selectable. Existing validated field values and user rules retain precedence. There is no category migration or change to how the Vault identifies a value.
- The structured email recognizer accepts explicit bracketed `at` and `dot` spellings with bounded horizontal spacing. The source spelling is preserved. A separate guard excludes weak address fragments wholly contained in values with IEC memory units such as MiB and the Arabic spellings covered by the fixtures.
- Tracing is available only to the in-process research runner. It records bounded offset events and summarizes them per document. The sidecar API, profile schema, default detector settings and graph/tokenizer assets are unchanged.

## Regression evidence

TAB counts use the archived custom union of annotated mentions. Full coverage requires all characters, including separators. Digit counts use Unicode decimal digits. Every row in this table covers the same 127 documents and 145 direct-code mentions.

| Profile | Full direct codes | Visible digits of 1,006 | Fragmented direct codes | Character F1 |
|---|---:|---:|---:|---:|
| Phase 2 exact neural pair, archived | 141 | 9 | 0 | 72.52% |
| Phase 3 exact neural pair, archived | 8 | 165 | 116 | 71.51% |
| Reference fix with the pinned exact neural pair | 133 | 30 | 4 | 71.70% |
| Phase 3 rules, rerun | 0 | 1,006 | 0 | 43.96% |
| Reference fix with rules only | 133 | 77 | 0 | 45.35% |

The archived Phase 3 traces had no single complete candidate for the 134 mentions that lost a containing mask versus Phase 2. All 134 had been covered as phones in Phase 2. In Phase 3, 84 direct-code mentions had separator-only gaps, and the rest of the loss included substantive character gaps. Restoring the earlier phone behavior would use the wrong category. The reference fix produces 133 exact `ID_NUMBER` ranges with the pinned pair. Twelve direct-code mentions still lack full coverage. The rules-only comparison held extra characters at 2,243 and uncontested `NO_MASK` characters touched at 432.

On the separate untraced fictional comparison, both current and pinned Phase 3 exact profiles completed all 124 inputs. Challenge character F1 went from 87.39% to 91.49%, the fresh and synthetic panels improved slightly, and the original diagnostic panel tied at 99.57%. Complete bracketed-email coverage went from zero to four of four, and the two memory-unit address masks cleared. All eight authored positive reference documents achieved full coverage. Two of four negative controls still received unrelated model masks in both configurations. The measured median was 92 ms versus 97 ms, p95 was 1.40 s versus 1.72 s, and peak worker RSS was 1,492 MiB versus 1,470 MiB. These are single-run measurements of the matched panel. No TAB examples or identity values are included in the outputs.

## Measurement and diagnostics

- V2 retains the archived V1 counts and recomputes literal, corrected-label, boundary-only, character, nonspace, alphanumeric and projected views. It also reports exact, full and fragmented mentions, direct/quasi groups, positive-document completeness, negative mask rates, same-range confusions, and completed-only and end-to-end metrics. Partial or absent requests contribute empty predictions to end-to-end coverage. The full replay kept all 5,808 missing Phase 2 legacy requests visible in the operational counts. Only the 2,687 completed Arabic requests support a Phase 2 legacy accuracy comparison.
- The mapping is benchmark-specific and hashed. The TAB code projection covers the canonical ID, account and fax labels. MAPA fine attributes are evaluated separately from a conservative name projection. IAHLT and MultiNERD PER/ORG/LOC projections are capability checks. Their ignored native categories are inventoried separately. The pinned MultiNERD BIO indices match the local card. The IAHLT input had zero duplicate text rows. MAPA length variants are comparable at reconstructed token indices, but original spacing was unavailable. The two source opinions across translations are too few for sentence-level uncertainty estimates.
- TAB majority and unanimity are computed from individual annotators' character masks. The official evaluator is pinned and can be selected locally. This environment lacks `en_core_web_md` and `intervaltree`, so official `ER_di`, `ER_qi` and weighted precision were unavailable. The custom entity counts and unanimous character coverage have different semantics.
- The traced pilot ran 57 matched requests per profile through exact, Nym and Nym plus the existing legacy switch. It included five MAPA validation rows, four exposed IAHLT rows, fiction with negative and longer inputs, and other exposed regression rows. Both frozen adapters use native BIO labels, a configured 512-token window, stride 64 and confidence threshold 0.5. The pilot found Arabic organization and location misses at native O argmax and one French MAPA validation organization below threshold in Nym. A best non-O alternative is a token-level observation of possible headroom. It does not establish a coherent span.
- On that small pilot, Nym plus legacy improved IAHLT character recall from 39.3% to 53.6% and MultiNERD recall from 86.9% to 100%. MAPA validation precision fell from 90.7% to 64.9% at the same recall, and Arabic traced median latency increased from 37 ms to 1.60 s. The hybrid stays research-only. The small number of eligible examples and the mixed results did not justify a threshold, decoder, normalization, chunking or default-profile change. The addresses seen in the audit did not justify a new expansion grammar.
- The actual Nym enabled-entity ablation completed the same 57 inputs for each selection. It produced 388 spans with all entities enabled, 145 with the NER subset, and zero with all entities disabled. The near-byte-limit Arabic rules request completed after a deliberately interrupted run resumed. A Nym request on the same input exceeded its 15-second worker limit and was recorded as unprotected.

## Reproduction

From the repository root, the following command re-scores the selected frozen runs and compares the current exact profile with the verified Phase 3 snapshot on all TAB documents. Use a new private output directory for changed source or configuration. Run the same command again to resume an interrupted run.

```bash
nix develop --offline .#nixos-x11 --command \
  engines/python/.venv/bin/python engines/python/evaluation/realworld.py \
  --full --study ../veil-realworld-study-v1 --archive ../veil_realworld_study.zip \
  --tab-evaluator ../veil-external-benchmarks/TAB/evaluation.py \
  --live p3-exact exact --panel tab --output /tmp/veil-realworld-review
```

`--quick` stratifies replay while retaining all TAB rows. `--panel pilot --trace` measures upstream losses with current profiles. `--entities ner` and `--entities none` change actual inference selections. `--panel fictional --audit …` includes all 112 original fictional fixtures and 12 authored controls. `--panel stress` supplies a synthetic Arabic input near the byte limit. `--development-root ../veil-external-benchmarks` adds the pinned MAPA validation data, excluding sources and exact texts present in the frozen test. The runner binds resumable checkpoints to input, source, mapping, model and configuration hashes. It runs one private offline worker at a time with request, wall, memory and invocation limits. The ZIP includes aggregates, offsets, opaque cohort IDs and provenance hashes with no documents, raw logits or machine-specific paths.

### Independent validation

The archived TAB, MAPA, IAHLT, MultiNERD and fiction panels are exposed regression data. The earlier architecture cohort already used TAB and MAPA test and development sources, among others. The MAPA pilot rows were used only for diagnostics and available source-overlap checks. Model-training overlap remains unknown. Before calibrating or promoting an optional policy, freeze source-grouped development and calibration manifests, then lock a separate permissioned evaluation cohort. Keep exact/near-duplicate documents, translations, subjects and templates in one partition. Record the target-identification policy and review annotations independently before running the locked model. The current results do not establish independent generalization or protection from contextual re-identification.

## Files and verification

- Production detector and tracing are in `engines/python/veil_engine/{document_references,structured,detector,reconciliation,pipeline,runtime,languages,research_trace}.py`.
- The runner, data adapters, metrics and supervision are in `engines/python/evaluation/realworld*.py`. Tests are in `engines/python/tests/test_{document_references,realworld_evaluation,research_trace}.py` and the existing Rust sidecar/Vault integration module.
- The reference round-trip test uses an isolated Rust sidecar and session Vault. It exercises astral and bidi offsets, leading zeroes, repeated and distinct values, anonymization and exact restoration. The Python tests cover category selection and suppression, cancellation, near-size-limit input, bounded trace data and checkpoint recovery.
- The Python unittest suite and the repository's 25 Node tests, ESLint and Vite build passed. The Rust functional suite includes the opt-in sidecar and Vault integration tests. The synthetic database benchmark, manual desktop UI and other platforms were outside the run.
- The branch is `fix/realworld-detection-hardening`, at Phase 3 commit `d8b1fe4c980a67b7b1ffb7273f918e7ab530e734`. Results were written to private temporary directories, with no downloads, changes to live profiles or Vault access. No commit or push was made.
