# Veil Phase 7 semantic intelligence continuation

> Phase 7.3 identified a tokenizer limit in the historical research adapter. The published evidence below preserves the historical execution. Pass `--legacy-tokenizer` to the training and benchmark commands to reproduce the original MiniLM or Yalen window coverage. See [Phase 7.3](phase7-baseline-adaptation-and-intelligent-pseudonymization.md) for the full-document rerun.

## Scope and starting point

This work started on a clean Windows checkout at `bc857c59acd8595c18e8f52207938b63ec5e562d`. A fetch confirmed that it matched `origin/main`. The local branch is `research/phase7-semantic-intelligence`. The machine ran Windows 11 Pro with an Intel Core Ultra 7 155U, 14 logical CPUs, 31.5 GiB RAM, approximately 9.7 GiB available RAM at intake, and 72.0 GiB free disk during experiments. Runs used the existing Python 3.12 environment, ONNX Runtime 1.32 CPU provider, the 454 MB Horizon and Nym v1 catalog, and the existing Node, Cargo and MSVC tools. Neither a discrete GPU nor accelerator throughput was verified.

The previous Phase 7 experiment identified candidate generation as a bottleneck. Its four affiliated-role examples drove a large gain on exposed fiction, with unchanged Spanish clinical performance and no gain in automatic processing. Phase 5 already used TAB for architecture selection. This continuation treats TAB as exposed Veil regression evidence and retains a separate held-out split for the newly trained head. [Previous Phase 7](phase7-research-and-implementation.md) · [Phase 5](phase5-semantic-correctness.md) · [Foundation contract](phase6-foundation-contract.md)

## Evidence and scoring

Datasets and model weights remain in a project-local ignored cache. Inference runs offline and results contain aggregate counts, timings, file hashes and configuration only. Reported wall times include ordinary contention from other experiments and are descriptive. Working set is sampled at document boundaries and can include other models loaded by the same experiment. It is a lower bound on process peak. Reported CPU seconds sum process user and kernel time. All model comparisons use matched rows within each result file.

| Corpus | Source and policy |
| --- | --- |
| TAB | Official English court-judgment train, development and test files at `558e09e`, MIT repository. Character and exact-span metrics include masks supported by at least half the annotators. Direct and quasi are separate publisher decisions. The publisher scorer, when present, uses its per-annotator entity coverage. [Repository](https://github.com/NorskRegnesentral/text-anonymization-benchmark/tree/558e09e26d6b36f5f78440074e6a233946d98bd9) |
| MEDDOCAN | Official Spanish BRAT test files, publisher checksum verified. Span metrics are untyped, with coverage by native tag. Prior results used 16 documents. [Publisher archive and terms](https://zenodo.org/records/4279323) |
| Sitr | Arabic-first synthetic test file, revision `9635384`, Apache-2.0. Names are absent from this release's gold policy. This cohort tests coverage of its annotated categories and has unknown upstream model-training exposure. [Dataset card](https://huggingface.co/datasets/mabahboh/sitr-arabic-pii) |
| RedactionBench | Complete code-point annotations, CC BY 4.0. The loader validates the pinned file and each text hash. Reports score annotated content spans and give separate mandatory and contextual coverage. The protocol is character and exact-span scoring. The publisher's R-Score utility and syntax handling are outside those numbers. [Dataset and provenance](https://huggingface.co/datasets/RedactionBench/RedactionBench) |
| SPIA PANORAMA | Published fictional population, repository revision `3fa78a1`. Offset-inconsistent rows are excluded wholesale. Related document families and exact reused profile records are joined before hashing each component into train, development or test. The earlier document-only split was a preliminary run and can share families, so its results do not support generalization. [Paper](https://aclanthology.org/2026.acl-long.778/) · [Released data and terms](https://github.com/maisonOP/spia/tree/3fa78a1b3c75788c6294f40024fc79e1ef42923f) |
| MAPA EUR-Lex | The public CC BY 4.0 conversion at `a44958f` has two reference documents in parallel translation. Its sentence records are reassembled in official order per document and language. Treat translated variants as related regression slices. [Dataset](https://huggingface.co/datasets/piimb/mapa-eur-lex-pii) |
| RAT-Bench | English levels 1–3 of `e439e91`, MIT, fictional profiles. Span comparisons score an exact-word match proxy for published attributes, so paraphrases and inferred attributes are outside that score. The Spanish level-1 download matched the English file byte for byte and was excluded from Spanish evidence. [Paper](https://arxiv.org/abs/2602.12806) · [Released data](https://huggingface.co/datasets/imperial-cpg/rat-bench) |
| REDACT | Repository and paper inspected. The Hugging Face corpus is gated, with separate dataset terms. No terms were accepted. [Paper](https://aclanthology.org/2026.emnlp-industry.204/) · [Gated release](https://huggingface.co/datasets/guneeshv/REDACT-PII-Benchmark) |
| Hard-language challenge | 16 authored English, French, Spanish and Arabic excerpts with indirect paraphrases, contrastive controls, Unicode and shared names. Frozen before the first model run. Report it independently of published cohorts. |
| Structure controls | 32 authored CSV and XLSX examples crossing language, sensitivity, and a literal pipe inside a cell. This evaluates offsets and candidate types under a known heading schema. |

Character scores use unions of covered source offsets. Exact-span scores require both boundaries. Typed scores use the existing TAB taxonomy crosswalk where applicable. Head outputs carry policy classes and count as untyped for entity-category evaluation. Model additions use an optimistic union of displayed candidates, including overlap. New research suggestions require manual review and quick-processing metrics use the original profile's approved candidates. The paired interval is a 1,000-draw document bootstrap of character F1 delta against v1. For policy coverage, read recall and its numerator and denominator. Overall precision and review burden measure the cost of additional masks.

## Research components

- Frozen multilingual MiniLM emits contextual token vectors from overlapping 160-token windows. The trained three-way head separates outside, direct and quasi labels. It uses weighted supervised cross-entropy and L2, deterministic outside downsampling, 12 epochs, and a calibration-only threshold sweep. The encoder is frozen and takes no gradient updates. The SPIA and TAB heads have separate training and calibration data. The head artifacts and cases used to train them stay local. [Encoder](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2)
- Yalen INT8 gives an independent DistilBERT BIO comparison. The nine published labels are entity categories, including a broad `MISC` label. Exact span offsets are reconstructed against the original source. [Model and terms](https://huggingface.co/YalenLabs/yalen-pii-ner-multilingual)
- The Privacy Filter research adapter validates a revision-pinned graph, tokenizer and model-owned tensor file by byte count and SHA-256. Only a single graph-local external tensor path is approved. Every referenced slice must have a positive bounded length and valid offset. Its BIOES decoder enforces legal paths using the graph logits. This is a bounded-context research variant with unadjusted logits, separate from both the publisher's full-context runtime and Veil's application loader. [Model card](https://huggingface.co/openai/privacy-filter)
- The spreadsheet parser can emit capped cell coordinates and canonical Unicode offsets through an internal opt-in. It records coordinates during existing extraction and keeps ordinary imports and canonical text stable. The research detector uses actual cell boundaries for heading-based typing, including literal pipes inside cell values. A `complete=false` layout is ineligible for the detector. PDF, DOCX and the frontend do not participate in this experiment.
- Document experiments rescore v1 plus the existing bounded mention-memory candidate proposals. Residual experiments blank quick-approved offsets while retaining text length and line breaks, then re-run a complementary model and retain only disjoint suggestions. No experiment changes identity merging or applies replacements.
- Subject evaluation uses exact publisher keywords with certainty at least 3 and unique ownership in a fictional document. It compares residual direct and quasi occurrences, fully covered subjects and subjects with at least two remaining visible quasi types. Association tests proximity to names detected by v1 whose owner is known from the annotations. Gold-informed masking gives a bound on the character cost of hiding all direct evidence and retaining at most one quasi type per person. The separate RAT-Bench attack tests latent attribute inference using a classifier trained on the unmasked examples.

## Annotation protocol for an independent challenge

Have two fluent annotators label source code-point start and end, entity category, sensitivity decision, and subject ID if supported. Record disagreements before adjudication and keep ambiguous decisions as review-only. Include a headword and its qualifying phrase if their combination carries the identifying fact. Mark negated, hypothetical, public, fictional and non-person controls explicitly. Preserve the original document topology and group related versions and subjects before splitting. Collect natural examples from authorized sources, hold out full source families, and freeze both gold and configurations before inference. Store only aggregate results in the repository.

## Reproduction

Use the pinned project environment and a disposable model catalog. Run commands from `engines/python` in PowerShell. The setup for verified Horizon and Nym assets is described in the previous report. Make a separate research overlay if the optional runtime is absent. The TAB official scorer uses `intervaltree==3.2.1`, `sortedcontainers==2.4.0` and the existing `en_core_web_sm` instead of the publisher's medium model. [Previous Windows setup](phase7-research-and-implementation.md#windows-reproduction)

```powershell
$python = '.\.venv\Scripts\python.exe'
$env:PYTHONPATH = (Resolve-Path .venv/phase7-runtime).Path
$env:OPENBLAS_NUM_THREADS = '2'
$env:OMP_NUM_THREADS = '2'
$assets = '.venv/phase7-continuation'
$catalog = '.venv/phase7-catalog'
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File evaluation/semantic_assets.ps1 -OutputDirectory $assets
& $python -B -m evaluation.semantic_train --assets $assets --corpus tab --train-count 112 --calibration-count 24 --head "$assets/tab-head.npz" --output "$assets/tab-training.json"
$threshold = (Get-Content "$assets/tab-training.json" -Raw | ConvertFrom-Json).selected_threshold
& $python -B -m evaluation.semantic_bench --assets $assets --catalog $catalog --cohort tab-test --models head --head "$assets/tab-head.npz" --threshold $threshold --memory --residual head --official-tab --output "$assets/tab-holdout.json"
& $python -B -m evaluation.semantic_structure --catalog $catalog --output "$assets/structure.json"
& $python -B -m evaluation.semantic_subjects --assets $assets --catalog $catalog --output "$assets/subjects.json"
& $python -B -m evaluation.semantic_attack --assets $assets --catalog $catalog --output "$assets/rat-attack.json"
& $python -B -m unittest discover -s tests -p test_semantic_continuation.py -v
```

The fetch script offers an explicit `opf` group for the 945 MB Privacy Filter package. Pass `-Groups opf` as a separate invocation. For Linux use the existing virtual environment's `bin/python`, fetch the same pinned files into the same layout, and set the environment variables in the shell. The evaluation and parser code use cross-platform paths. This validation ran on Windows.

## Product decisions and promotion gates

Use the following gates for a replacement default on matched cohorts. On TAB and comparable direct-sensitive policies, require direct character recall within 0.5 points of v1 and an improvement of at least 2 points in exact typed-span F1. On explicitly annotated quasi or indirect policies, require a gain of at least 5 points of recall on two separately sourced cohorts, with overall character F1 inside a 1-point non-inferiority margin and no decrease in fully covered positive documents. For natural independent evidence, also require evaluation in more than one supported language. Require at least 99% completion and no more than 1.5 times v1's matched Windows p95 where the default is supported. Review-only experiments should show a measured gain in candidate recall and disclose additional review volume. Automatic output needs its own quality and critical leakage check.

The product change isolates **Explicit affiliated roles** from contextual generation, adjudication and fusion. The engine validates and filters role suggestions, then fills only ranges left open by the existing pipeline. This preserves selected categories, review-only behavior and the existing named profile. It also removes a path through which optional hints could affect direct detections. Default v1 remains the recommended recipe. The tabular metadata is an internal parser option for research and uses the same canonical text as production imports.

## Measured semantic, typing and subject results

Each table row compares configurations evaluated on the exact same rows. Standalone model scores and review unions have different operational meanings.

| Cohort | Documents | Configuration | Character F1 | Exact span F1 | Exact typed-span F1 |
| --- | ---: | --- | ---: | ---: | ---: |
| MEDDOCAN | 125 | v1 or v1 with affiliated roles | 91.29% | 69.60% | — |
| Sitr Arabic | 96 | v1 | 69.84% | 54.30% | — |
| Sitr Arabic | 96 | Horizon plus Yalen plus core | 71.20% | 39.17% | — |
| Sitr Arabic, matched screen | 32 | v1 | 75.02% | — | — |
| Sitr Arabic, matched screen | 32 | Privacy Filter standalone | 79.13% | — | — |
| Sitr Arabic, matched screen | 32 | v1 plus Privacy Filter | 73.87% | — | — |
| Hard multilingual challenge | 16 | v1 | 32.35% | 62.07% | 62.07% |
| Hard multilingual challenge | 16 | v1 plus TAB head | 44.08% | 11.76% | 11.76% |
| Hard multilingual challenge | 16 | v1 followed by residual TAB head | 41.60% | 14.29% | 14.29% |
| Hard multilingual challenge | 16 | v1 plus Privacy Filter | 31.54% | 58.06% | 56.25% |
| Spreadsheet controls | 32 | v1 | 50.00% | 35.36% | 0.00% |
| Spreadsheet controls | 32 | v1 plus flattened columns | 50.00% | 35.36% | 16.24% |
| Spreadsheet controls | 32 | v1 plus true cells | 50.00% | 35.36% | 30.05% |

On the authored challenge, the TAB head lifted indirect character recall from 1.89% to 53.96% when added to v1 and preserved 100% direct character recall. The residual pass reached 46.98% indirect recall. Quick character F1 stayed 32.35%. Span precision and type accuracy still make these suggestions expensive to review. Exact typed-span F1 on the spreadsheet controls improved because the parser exposes the actual identifier column after a literal pipe in an earlier cell. The stock-code controls kept the same false-masked characters. The parser improvement supports future targeted review but did not improve character protection or quick output.

On the 96-document Arabic screen, the Horizon and Yalen combination fully covered 28 positive documents compared with v1's 38. A standalone Privacy Filter gain on the 32-document Arabic screen therefore needs wider validation of supported categories, complete coverage and latency. Its simple union with v1 lowered F1 on those same rows.

On the SPIA subject holdout, the matched-keyword proxy found attributable evidence for 28 subjects. V1 covered all 27 direct occurrences and 8 of 15 visible quasi occurrences, fully covering 21 subjects. Five subjects had at least two visible quasi types before masking, compared with zero after v1. Proximity assigned six of 15 quasi occurrences, with five correct assignments, one wrong assignment and nine abstentions. The gold-informed filter hiding all direct occurrences and leaving at most one quasi type per person masked 301 characters. Masking all gold-supported evidence took 425 characters and v1 masked 772. These costs use observed exact evidence on fictional data and the oracle variants depend on annotations unavailable to production.

## Status ledger and handover

### External comparisons

| Cohort | Documents | v1 character F1 | Comparison character F1 |
| --- | ---: | ---: | --- |
| TAB full test | 127 | 72.64% | 72.65% with TAB head, 72.70% with mention memory |
| TAB Privacy Filter screen | 16 | 70.93% | 71.52% with Privacy Filter |
| SPIA family holdout | 24 | 83.10% | 78.10% with SPIA head, 83.81% with Yalen |
| RedactionBench length-bounded | 32 | 69.32% | 62.73% with TAB head, 69.12% with Yalen |
| RedactionBench broad sample | 48 | 35.02% | 35.88% with pre-fix affiliated roles |
| MEDDOCAN matched model screen | 24 | 92.09% | 91.71% with Privacy Filter |
| MAPA English / French / Spanish | 2 each | 77.35% / 35.06% / 44.83% | 77.46% / 38.25% / 46.43% with Yalen |
| RAT-Bench English levels 1 / 2 / 3 | 32 each | 45.63% / 15.96% / 0.00% | 45.25% / 15.37% / 0.00% with Yalen |

The full TAB run used 112 training and 24 calibration documents for the TAB head. V1's official entity recall was 97.93% direct and 82.06% quasi. The character-level comparison with the head went from 91.74% to 93.96% direct and 82.71% to 83.08% quasi. Exact typed F1 fell from 44.35% to 40.33%. Mention memory gained 0.06 points of character F1 and 1.32 points of direct character recall. Its SPIA and challenge comparisons tied v1. The TAB residual head reached 72.00% character F1, below v1's 72.64%.

On the smaller TAB screen, adding Privacy Filter improved exact typed F1 from 46.12% to 51.95% and direct character recall from 93.84% to 98.61%. Median latency rose from 6.30 s to 12.38 s, p95 from 15.25 s to 28.87 s, and CPU time for 16 documents from 160.2 s to 303.4 s. The mixed-model process sampled up to 2,714 MiB. The two added artifact packages in v1 plus Privacy Filter total about 1.40 GB. The mixed-process RAM includes the other comparison models. The Spanish clinical and challenge comparisons did not reproduce the gain. The older TAB role run had one timeout. After isolation, v1 and the opt-in role profile tied on all detection metrics across the separate 24-document legal check with zero timeouts.

The final SPIA head trained on 92 documents and calibrated on 31, reserving additional whole families for calibration after a count audit. The same 24 test documents had already been used in a preliminary run. Adding the final head lifted quasi recall from 50.00% to 85.94% and direct recall from 99.58% to 100%. Exact typed F1 fell from 52.22% to 25.34%. The residual head recovered 84.34% quasi recall with 75.50% character F1, and quick processing stayed tied. RedactionBench had two v1 timeouts in the broad sample and none in the length-bounded screen. MAPA v1 timed out on one French and one Spanish document.

The RAT-Bench classifier trained on 37 fictional profiles with supervised cross-entropy over pooled frozen MiniLM vectors. On 52 completed held-out document variants, it scored 18/52 unmasked and 20/52 after v1 masking. The majority baseline scored 25/52. One request timed out. This attack was too weak to establish an effect on attribute inference.

### Untraced CPU screen

| Configuration | Median / p95 | CPU for 16 docs | Sampled working set | Model storage |
| --- | ---: | ---: | ---: | ---: |
| v1 | 1,142 / 11,791 ms | 51.9 s | 1,147 MiB | 454 MB |
| TAB head and MiniLM | 116 / 161 ms | 2.4 s | 452 MiB | 128 MB |
| Yalen | 86 / 111 ms | 1.3 s | 235 MiB | 138 MB |
| Privacy Filter | 850 / 1,360 ms | 14.5 s | 889 MiB | 945 MB |

Times are from separate fresh processes on the same challenge documents. Background workload varied during the screen. The matched legal comparison better represents the measured cost of adding Privacy Filter to v1.

### Windows validation

- Frontend tests 34 passed. Production build and lint passed.
- Rust suite 97 passed and 12 ignored. Four focused native engine tests passed after the role fix, covering opt-in profile activation, review-only Unicode spans, and two pinned models over IPC. The separate native PDF bridge test passed.
- The full Python run with isolated French and Spanish models and Windows PDF libraries recorded 213 passes, five legacy Arabic errors and seven skips out of 225. The focused semantic and Phase 7 runs passed eight and ten tests respectively.
- Native open and save dialogs and interactive GUI smoke testing were outside the verified results. Linux runtime validation and independently annotated multilingual indirect coverage remain open. The local research branch has not been pushed.

The [machine-readable results manifest](../engines/python/evaluation/phase7-continuation-results/manifest.json) indexes each completed run and partial checkpoint, records the starting revision and fingerprints the source files. Paired confidence intervals, policy recall, review counts, errors and runtime are attached to the benchmark JSON rather than aggregated across annotation policies.

| Objective | Disposition |
| --- | --- |
| External document evaluation | Executed and evaluated on separate policies. Gated REDACT was investigated only. |
| New local models | Privacy Filter q4, Yalen INT8 and frozen MiniLM executed. TAB-trained Longformer runtime, further multilingual specialists and a local generative model were investigated or deferred. |
| Supervised learning | Implemented, trained and evaluated policy heads and a fictional attribute classifier. Partial encoder updates and full fine-tuning remain open. |
| Structural metadata | Implemented and validated for CSV and XLSX in the shared parser's opt-in API. Heading-based type suggestions remain research-only. PDF block, DOCX table and section metadata remain open. |
| Document reasoning | Mention-memory and residual comparisons ran. Production identity confirmation and merges stay independent of detection. Robust cross-paragraph subject resolution remains open. |
| Subject and utility evaluation | Fictional coverage and proximity association ran with separate gold-informed cost bounds. An independently verified population-level risk estimate remains open. |
| Neural evidence recovery | Legal constrained decoding, source-window stitching, and matched unions ran. Learned cross-model probability calibration and an ensemble lattice remain open. |
| Product integration | Role isolation and parser offsets are implemented. Product profile and onboarding changes require evidence from a candidate meeting the promotion gates. |
