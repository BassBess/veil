# Veil Phase 7 research and implementation

## Executive summary

Phase 7 fixed a Windows checkout defect that prevented the bundled contextual
classifier and learned fusion from loading. Git could rewrite the two pinned JSON
artifacts with CRLF line endings. The repository now specifies LF for those files,
and the existing SHA-256 checks still verify the original bytes.

**Explicit affiliated roles** is an experimental detector in custom inference
profiles. It recognizes a narrowly defined pattern of asserted uniqueness, a
human role, an affiliation, and a specialty in English, French, Spanish, and
Arabic. Veil presents its results for individual confirmation. The pattern is
evidence that the document asserts uniqueness. A real-world uniqueness estimate
would require other evidence. Default v1 remains the recommended recipe.

## Starting point and environment

| Item | Observed |
| --- | --- |
| Checkout | `main` at `881727fdcd4f6215570aee2d88c70ad1a8efd7d6`. The earlier Windows PDF documentation edit was already present. |
| Host | Windows 11 x64, 26H2, build 26300, Windows PowerShell 5.1 |
| CPU and memory | Intel Core Ultra 7 155U, 14 logical processors, 31.52 GiB physical RAM, 10.36 GiB available at intake |
| Storage and graphics | 81.08 GiB free at intake, Intel integrated graphics. No discrete GPU or separate dedicated VRAM was verified. |
| Tools | Python 3.12.10, Node 22.16.0, npm 10.9.2, Rust/Cargo 1.99.1, Git 2.49.0.windows.1, Windows SDK 10.0.26100.0. Native MSVC linking was verified by the Rust build. |
| Inference | ONNX 1.23.2, ONNX Runtime 1.32.0 and tokenizers 0.23.3 in a project-local overlay. ORT exposed Azure and CPU providers. Veil explicitly requested the CPU provider. |

The benchmark and downloader use separate research catalogs under the ignored
virtual-environment directory. The normal desktop model catalog and Vault were
outside the experiments. The two pinned model packages total 454,022,330 bytes.
Horizon Small INT8 has Apache-2.0 terms and revision
`a20835db9e671267b21a2951f5bf2c76e4901708`. Nym Small INT8 has MIT terms and
revision `4348999cd3c2e20c49615e9af7c6bbb45b64cd85`. The downloader validated
the repository metadata, byte lengths and hashes against Veil's curated manifests.
Full artifact hashes are in the machine-readable results.

The baseline uses the recommended recipe builder, the two verified models, shared
rules, contextual generation and classification, taxonomy-aware fusion,
reconciliation, ranking, and source verification. Individual neural model ablations
also retain the shared core. The earlier studies provide the rationale for the
architecture and the established source-offset and model-ownership contracts.
[Modular engine](modular-privacy-engine.md) · [Phase 2 architecture](core-engine-phase-2.md) · [Phase 2 evaluation](core-engine-evaluation.md) · [Phase 3](detection-intelligence-phase-3.md) · [Real-world evaluation](realworld-detection-hardening.md) · [Phase 4](phase4-model-integration.md) · [Phase 5](phase5-semantic-correctness.md) · [Phase 6.2](phase6-2-corrective-maintenance.md)

### Historical evidence

Phase 5 reported 97.93% official TAB direct-entity recall, 82.07% quasi-identifier
recall, 46.26% exact-boundary F1, and 0 of 127 complete legal documents. It also
found substantial French and Spanish precision costs from broad specialist
deployment, while Arabic could benefit from selective specialization. Those are
historical TAB and prior ablation results. The November 28 figures and Arabic
trace in the brief use different data and policies. Each comparison below uses a
single cohort and a single policy. [Phase 5 evaluation](phase5-semantic-correctness.md#evaluation-and-selection)

## Research and source review

| Source | Method and implications for Veil |
| --- | --- |
| [TAB paper](https://aclanthology.org/2022.cl-4.19/) and [official implementation](https://github.com/NorskRegnesentral/text-anonymization-benchmark) | Legal annotations distinguish direct and quasi identifiers and target document-level masking. Weighted precision reflects information loss. Veil previously used TAB to select models, so a retest is regression evidence. |
| [Neural text sanitization](https://aclanthology.org/2022.aacl-main.18/) and [the 2026 empirical analysis](https://link.springer.com/article/10.1007/s10579-026-09911-1) | Candidate recognition and risk estimation are separate problems. Individual spans and combinations can be scored with classifiers, language models or perturbations. The web-search indicator would require sending document material outside Veil. A bounded, local optimizer was exercised with explicitly hypothetical costs and groups. |
| [Otto et al. on indirect identifiers](https://aclanthology.org/2026.legal-1.11/) | Specialized supervised encoders were more reliable than the evaluated prompted LLM approaches. Variation within indirect categories and imbalance make overall scores easy to misread. This motivates independent specialty and negative-control evaluation before training. |
| [FLERT](https://arxiv.org/abs/2011.06993), [ScdNER](https://aclanthology.org/2023.emnlp-main.970/), [cross-sentence BERT NER](https://aclanthology.org/2020.coling-main.78/) | Cross-sentence input and consistency can help NER. Veil already uses overlapping token windows. The experiment instead screened exact mention and bounded surname memory. A trained document graph or larger context encoder would require matching data and CPU tests. |
| [OpenAI Privacy Filter code](https://github.com/openai/privacy-filter), [model files](https://huggingface.co/openai/privacy-filter/tree/main) and [ONNX variants](https://huggingface.co/openai/privacy-filter/tree/main/onnx) | Apache-2.0, bidirectional token classification, constrained decoding and up to 128K context. The model has 1.5B total parameters and about 50M active. The primary safetensors artifact is 2.8 GB. Even the published q4 variants use separate external tensor files, which Veil's current ONNX adapter refuses. A bounded adapter with verified tensor ownership and resident CPU measurements is needed before use. |
| [Adversarial LLM anonymization](https://arxiv.org/abs/2402.13846), [RAT-Bench](https://arxiv.org/abs/2602.12806), [RAT-Bench dataset](https://huggingface.co/datasets/imperial-cpg/rat-bench) and [SPIA](https://aclanthology.org/2026.acl-long.778/) | An attacker can infer protected attributes from jointly revealing facts. RAT-Bench uses synthetic examples and US demographics. SPIA measures coverage by subject and includes legal and online domains. This run measured span residuals and hypothetical selection only. |
| [REDACT paper](https://aclanthology.org/2026.emnlp-industry.204/), [code and dataset terms](https://github.com/guneeshvats/REDACT-PII-Benchmark), [RedactionBench](https://huggingface.co/datasets/RedactionBench/RedactionBench) | REDACT stresses multilingual controlled identifier variation and requires accepting its corpus terms. RedactionBench is CC BY 4.0 and English only, with mandatory and contextual annotations of 200 varied documents. Horizon's card reports using it for evaluation. Neither was used for Phase 7 selection. |
| [MAPA toolkit](https://github.com/PangeanicAI/MAPA-EU-Project), [Spanish sensitive-entity corpora](https://www.lrec-conf.org/proceedings/lrec2022/pdf/2022.lrec-1.400.pdf), [MEDDOCAN v1.0](https://zenodo.org/records/4279323) | MAPA legal evidence is exposed in Veil's previous evaluations. MEDDOCAN has manually annotated Spanish clinical reports under CC BY 4.0 and supports a separate external policy. Model or training exposure is unknown. |
| [PrivAiTe implementation](https://github.com/crp4222/PrivAiTe), [Veil semantic experiments](phase5-semantic-correctness.md) | PrivAiTe combines local recognizers with a proxy and its own annotation policy. It is a reference for defense in depth. Veil's previous GLiNER and CAMeLBERT experiments already demonstrated policy and language trade-offs. No new third-party component or weights from those projects were integrated here. |

## Design, datasets and policy

- The fictional fixture was authored and SHA-256 frozen before the first detector
  output. The SHA-256 is
  `23e065abc23143b6ee558ec27e7717ba1f35ed52fa4fa5d2e3dde545146fa996`.
  It has 33 documents in 12 development, 8 calibration, and 13 locked fictional
  test rows. They use distinct values across splits, but the same author and
  similar templates. The calibration split screened a fixed set of operating
  points. No new supervised weights, fitted probability calibrator, or independent
  human annotations were produced.
- The corpus includes positive prose, negative controls, explicit specialist
  descriptions, aliases, identical stock and staff codes, obfuscated email,
  mixed-language text, and a long cross-window request. The eight CSV and XLSX
  rows are parsed from real in-memory documents. The harness checks the actual
  extracted text against manually authored expectations before inference.
- Synthetic direct recall projects names, contact details and identifiers onto
  gold characters. Indirect recall projects explicitly annotated descriptions.
  Quasi recall uses the other annotated categories. Characters outside the
  annotation count against precision. Character overlap, exact boundaries, typed
  exact spans, complete positive documents, negative controls, and missing
  direct digits are reported separately. The quick-processing metric excludes
  individual-review candidates. Scores for different policies stay separate.
- MEDDOCAN is a separate Spanish clinical regression. The adapter verifies the
  publisher archive checksum, picks 16 complete test documents by a fixed
  hash order and scores untyped BRAT fragments. The archive and document text
  stay local. The published result contains aggregate counts and hashes.
- Failed execution stays in the denominator with empty predictions. The trace
  is bounded, held in process memory and aggregated by stage. No token evidence,
  individual values or source text are written to the result files. Observed
  working sets are sampling measurements, and warm request times from a sweep
  can share cached sessions. Separate untraced timing runs measure the CPU
  setting with fresh Python processes.

## Implementation and research disposition

| Area | Work performed and limits |
| --- | --- |
| A. Hard decoding | Tested existing native argmax with a lower threshold and outside bias, constrained Viterbi, and Arabic normalization. Measured end-to-end effects and decoded-stage ceilings. Added a bounded top-alternative replay on original offsets. Full probability-vector retention, entropy calibration and window lattice decoding were outside this run. |
| B. Joint evidence | Intersected per-model, per-category unions on the original scalar offsets after margin gating. The replay allows different token partitions and reuses the same hard request trace. It does not fit joint model scores or run a joint sequence decoder. |
| C. Document memory | Compared exact repeated names and unique surname recovery in context. Multiple same-spelling anchors abstain from surname inference. Candidate suggestions never merge identities. Existing user-confirmed associations retain authority. |
| D. Document structure | Measured live CSV and XLSX extraction with a provenance-gated column heuristic and same-code counterfactual controls. Flattened separators cannot distinguish every literal pipe from a cell boundary. The heuristic remains research-only pending real structural metadata and broader validation. |
| E. Specialist | Compared broad uniqueness cues with explicit affiliated roles in all four locales. The integrated component is optional. Training and replacement-model sweeps require additional licensed labels, storage and measured validation. |
| F. Subject reasoning | Exercised conservative single-seed surname matching and same-surname negatives. Association remains uncertain and individual. No subject-level privacy claim or risk probability follows from these probes. |
| G. Privacy utility | Enumerated an exact hitting set over at most 16 hypothetical attributes. Unit costs select the shared location. Raising location's cost selects the two other attributes instead. The result depends on supplied costs and groups, so it stays outside product masking. |
| H. Residual review | Compared exact and surname discovery after baseline selection and measured remaining annotated characters with individual-review suggestions excluded. This is a span exposure measure. No adversarial attribute-inference or real identity attack was run. |
| I. Languages | Ran the same baseline and shortlist in all four languages. Arabic normalization was an inspected operating point. No locale-specific model was newly trained or activated. |
| J. CPU behavior | Used the pinned CPU execution path and recorded request latency, working set, stage completeness and trace truncation. Separate fresh-process runs compare one, two and four ONNX intra-op threads. Existing runtime defaults, deadlines and cancellation stay unchanged. |

The registry extension, hash-pinned classifier correction, and Windows test fixes
are product or validation changes. Memory, column recovery, alternative replay,
joint evidence, and optimization remain in the research harness. Profile
activation, category selection, identity linking, restoration, document import and
export all continue through their existing entry points. The SQLCipher schema,
occurrence ledger, canonical-text contract and native authorization boundaries
required no changes. [Foundation contract](phase6-foundation-contract.md) · [Hardening](phase6-foundation-hardening.md) · [Closure and isolation](phase6-1-foundation-closure.md) · [Third-party notices](phase6-1-third-party-notices.md)

## Measured results

### Development and calibration

The percentages below are micro character F1. Every listed model configuration
completed 12 development and 8 calibration requests.

| Configuration | Development | Calibration |
| --- | ---: | ---: |
| Shared core | 37.54% | 23.81% |
| Horizon + core | 59.57% | 52.01% |
| Nym + core | 61.19% | 51.04% |
| Hard pair + core | 59.00% | 49.11% |
| Default v1 | 59.00% | 48.67% |
| v1 lower threshold and outside bias | 59.59% | 48.57% |
| v1 constrained decoder | 57.65% | 49.44% |
| v1 constrained + Arabic normalization | 57.65% | 50.34% |
| v1 + one-model alternatives | 59.40% | 48.67% |
| v1 + joint alternatives | 59.00% | 48.67% |
| v1 + broad uniqueness | 77.34% | 61.17% |
| v1 + explicit affiliated roles | 90.20% | 78.36% |
| v1 + roles + columns + surname memory | 90.20% | 78.36% |

In development, 278 of 554 gold characters reached fusion under v1. Selection
retained 272. This puts 276 missed characters upstream and six between fusion and
selection. In calibration, all 110 gold characters that reached fusion survived,
leaving 186 upstream. The development lower-threshold run gained six characters
in final selection, and constrained decoding increased missed direct digits from
six to 16. One-model alternative replay added three gold characters and three
review suggestions in development, with no calibration gain. The joint margin
control added none. This evidence favors improving candidate coverage over
changing the default decoder.

On the rules-and-context-only development control, the column prototype recovered
eight annotated employee IDs. Direct character recall increased from 45.23% to
67.84% at the same measured 100% precision. On v1 the structural proposals had
no incremental effect under the existing-span reservation rule. Character
coverage can credit an identifier masked under the wrong label, so this does not
establish that v1 classified the employee cells correctly. Exact and surname
memory added no gold coverage over the actual base. The synthetic seed test
verified the guarded surname behavior even though the live comparisons showed no
gain.

### Locked fictional comparison

| Configuration | Character P / R / F1 | Typed exact F1 | Direct character R | Indirect character R | Complete positives | Review suggestions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Default v1 | 73.37 / 48.87 / 58.66% | 41.27% | 100% | 0% | 5/9 | 0 |
| v1 + explicit affiliated roles | 83.99 / 100 / 91.30% | 47.76% | 100% | 100% | 9/9 | 4 |
| v1 + roles + columns | 83.99 / 100 / 91.30% | 47.76% | 100% | 100% | 9/9 | 4 |
| v1 + roles + columns + surname memory | 83.99 / 100 / 91.30% | 47.76% | 100% | 100% | 9/9 | 4 |

The scoped role component added 271 gold characters and seven outside-annotation
characters, improving micro F1 by 32.64 points. The rows deliberately stress this
pattern. All 271 additional gold characters remain visible when individual-review
suggestions are excluded, so the measured quick-processing gain is zero. Every
configuration masked text on four of four negative documents and missed zero
annotated direct digits. The locked set has no quasi-only gold, and typed employee
ID and partial account-number recall stayed at zero despite full untyped direct
coverage. Calibration added 15 outside-annotation characters across its two
role suggestions. These results support optional
review, with broader validation required for general use.

| Locked language | Documents | v1 character F1 | v1 + roles character F1 |
| --- | ---: | ---: | ---: |
| English, including the long request | 4 | 64.77% | 93.26% |
| French | 3 | 54.37% | 92.09% |
| Spanish | 3 | 55.40% | 91.55% |
| Arabic | 3 | 57.92% | 87.24% |

The long mixed-language fixture covered all 39 gold characters with both
profiles and dropped no trace events. Its traced inference took 25.71 s under
v1 and 26.48 s with the role component. The traced locked median was 252 ms for
v1 and 218 ms with roles. The warm-session order confounds this difference.
Measured working set topped out at about 1.22 GiB. The four-document separate
CPU run below addresses ordinary-length untraced timing.

### External clinical regression and CPU timing

| MEDDOCAN v1.0 official test subset | Complete runs | Character precision | Character recall | Character F1 | Untyped exact F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Shared core + contextual classifier | 16/16 | 100.00% | 22.75% | 37.07% | 33.10% |
| Default v1 | 16/16 | 97.64% | 86.87% | 91.94% | 73.23% |
| v1 + explicit affiliated roles | 16/16 | 97.64% | 86.87% | 91.94% | 73.23% |

The role specialist emitted zero proposals on this clinical subset. Both neural
profiles left 531 annotated characters uncovered. The corpus is externally
annotated evidence for a different, clinical labeling policy. Its results do
not measure the fictional specialist pattern.

| CPU intra-op threads | Verified model load | Warm median | Observed working set | Completed |
| --- | ---: | ---: | ---: | ---: |
| 1 | 6.75 s | 172.64 ms | 1,186 MiB | 12/12 |
| 2 (desktop default) | 6.60 s | 147.11 ms | 1,184 MiB | 12/12 |
| 4 | 7.48 s | 97.33 ms | 1,186 MiB | 12/12 |

The twelve requests repeat four fictional development documents three times.
Each setting produced the same final span signature. Thread counts ran in
separate processes with possible OS file-cache reuse and host contention.
The short run is insufficient to change the default. The long-request
measurement and the negative controls remain important for product validation.

## Selection and remaining limits

Keep Default v1 and offer the narrow detector in custom profiles. Its fictional
gain comes from a constrained group of forms, and manual confirmation remains
necessary. The external clinical comparison showed parity. There is no
independently annotated multilingual set of this specialist's target situations,
and counterfactual false masking remains visible with both profiles. These are
insufficient grounds for Default v2.

The new runner reproduces vetted live tests on Windows. The historical live
runner still depends on POSIX supervision and Linux process statistics. Its
shared offline metric helpers import on Windows. There was no full rerun of the
historical TAB archive, no blinded multilingual annotation study and no full
Windows GUI or save-dialog run. The exact test counts and remaining environment
limitations are recorded in the [validation manifest](../engines/python/evaluation/phase7-results/validation.json).

The next evidence gaps are multilingual indirect-identifier negatives using
the same syntax, genuinely independent annotations, typed discrimination of
employee, account and stock codes, and subject-level inference risk. Structural
promotion needs import metadata that identifies actual cells. Larger model
comparisons need bounded offline adapters, verified redistribution terms, and
working-set measurements. A locked independent evaluation should precede any
default change.

## Windows reproduction

From the repository root, reuse the existing 64-bit Python environment with the
base document and detection dependencies installed. The research overlay leaves
its installed packages alone. The downloader needs public network access.
Experiments themselves run locally and block Python network access.

```powershell
Push-Location engines\python
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $python -B -m pip install --only-binary=:all: --target .\.venv\phase7-runtime -r requirements-onnx.txt
$env:PYTHONPATH = (Resolve-Path .\.venv\phase7-runtime).Path
& $python -B -m evaluation.phase7_assets --catalog .venv/phase7-catalog --download
& $python -B -m evaluation.phase7 --roles dev --base v1 --catalog .venv/phase7-catalog --output evaluation/phase7-results/neural-development.json
& $python -B -m evaluation.phase7 --roles cal --base v1 --catalog .venv/phase7-catalog --output evaluation/phase7-results/neural-calibration.json
& $python -B -m evaluation.phase7 --roles test --base v1 --configs v1 v1-roles combined-no-memory combined --catalog .venv/phase7-catalog --output evaluation/phase7-results/locked-fictional.json
& $python -B -m evaluation.phase7_perf --threads 2 --catalog .venv/phase7-catalog --output evaluation/phase7-results/perf-2.json
& $python -B -m unittest discover -s tests -p test_phase7.py -v
Pop-Location
```

Use `--configs` to select a single ablation. With unchanged experiment source,
corpus, runtime and models, `--resume` reuses completed configurations. The
fictional data and code hashes are in the JSON results.

Fresh checkouts apply the pinned LF attributes. In an existing autocrlf
checkout, confirm the two classifier artifacts contain no edits and restore
their checked-in bytes before running profiles. Neither artifact's expected hash
changed.

From the repository root, run the frontend production build and the native
integration test. This IPC test uses a temporary catalog.

```powershell
npm.cmd run build --prefix apps/desktop
node --experimental-strip-types --disable-warning=ExperimentalWarning --test apps/desktop/tests/*.test.mjs
cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml --locked --lib affiliated_role_profile_returns_review_only_spans_through_ipc -- --include-ignored
```

For the verified neural IPC test, use a Python interpreter with the optional
ONNX dependencies installed directly and point `VEIL_DEV_PYTHON` at its
absolute path. Copy the verified research catalog into a new disposable
directory, then set `VEIL_PHASE7_TEST_CATALOG` to that copy before running
`cargo test --manifest-path apps/desktop/src-tauri/Cargo.toml --locked --lib verified_v1_models_run_through_native_ipc -- --include-ignored`.
This test saves and activates a profile only in the specified copy.

For clinical regression, download `meddocan.zip` from the Zenodo record. With
PowerShell in `engines\python` and the same overlay, run the command below.
[MEDDOCAN download and attribution](https://zenodo.org/records/4279323)

```powershell
& $python -B -m evaluation.phase7_meddocan --archive .venv/phase7-meddocan.zip --catalog .venv/phase7-catalog --output evaluation/phase7-results/meddocan.json
```

To exercise the experimental component in the desktop app, launch
`npm.cmd exec -- tauri dev` from `apps\desktop`. For product ONNX inference,
install `requirements-onnx.txt` directly into the interpreter that Veil uses.
The research-only `PYTHONPATH` overlay is suitable for the evaluation CLI.
In **Settings → Inference**, install Horizon Small and Nym Small if needed, save
the recommended recipe, duplicate it, and choose **Explicit affiliated roles** in
the custom profile's span detection controls. Save and explicitly activate that
profile. To return to the recommended behavior, activate the original profile.
