# Veil Phase 7.3 baseline adaptation and intelligent pseudonymization

## Decision

Keep Veil Default v1 as the recommended profile. The strongest tested augmentation varied by corpus. On the new human-labeled PrivacyBench+ sample, adding Privacy Filter improved direct character recall from **84.30% to 91.55%** and exact typed F1 from **52.13% to 59.92%**. Quasi recall stayed at 48.15%. On the SPIA family holdout, the multitask hybrid improved quasi character recall from **50.00% to 59.07%** and fully covered 8 of 24 documents, up from 4. On the difficult multilingual challenge, additions that materially improved indirect coverage all reduced exact typed F1. No configuration cleared the promotion gates across those outcomes.

The application now supports source-verified **Spreadsheet staff ID suggestions** in custom profiles. The component can recover a disjoint cell span for individual review or offer employee ID as an alternative category for an already detected identifier. Applying that category requires an individual decision. Default v1 does not activate this component. The local graph synthesis, temporal transformations, learned detectors and residual review probes remain executable research components.

## Starting state and handover

| Item | Observed |
|---|---|
| Checkout | Clean `research/phase7-semantic-refinement` at `bc857c59acd8595c18e8f52207938b63ec5e562d`, tracking the local `origin/main` reference |
| Host | NixOS 26.05, Intel Core i5-1335U, 10 physical cores and 12 logical CPUs |
| Memory and disk | 15 GiB RAM, 9.8 GiB available at intake, 8 GiB swap, 52 GiB free on the workspace filesystem |
| Graphics | Intel integrated GPU visible via sysfs. CPU inference executed with ONNX Runtime 1.32.0. Azure and CPU providers were enumerated, and the experiments explicitly selected CPU |
| Runtime | CPython 3.12.15, NumPy 2.4.6, Rust and Cargo 1.99.0, Node 22.23.3 |
| Existing assets | A rehearsed disposable Horizon/Nym catalog and installed Python packages were reused in the research checkout. Verified ONNX assets were reused from a temporary validation overlay. The original checkout and separate packaging worktrees stayed untouched |

The handover had 47 files. Its three overlapping files were compared against the starting checkout. The imported changes recorded CSV/XLSX offsets, isolated affiliated-role hints from subsequent stages and added the corresponding regression tests. The other entries supplied the original research code, challenge, documentation and aggregate evidence. Historical numbers remain in the original handover results directory. The new runs have separate names.

The inherited research adapter applied tokenizer truncation **before** walking its overlapping windows. MiniLM accepted 128 tokens and Yalen accepted 256, so long documents had a coverage defect even if the recorded job completed. This does not affect the production ONNX adapter, which already disables both padding and truncation. The historical head was rerun with `--legacy-tokenizer`. The new encoder path disables the tokenizer limits before chunking and stores complete token offsets. Both outputs remain available for reproducible comparisons.

## Upstream implementations and licensing

Exact Git commits, inspected paths, license notices, artifact checksums and reuse decisions are in the [upstream manifest](../research/phase7/manifests/upstream.json) and [asset manifest](../research/phase7/manifests/assets.json). Downloaded repositories and datasets stay in the ignored workspace. There were no local modifications to upstream checkouts.

| Cloned and inspected | Commit prefix | Source terms and use |
|---|---|---|
| [TAB](https://github.com/NorskRegnesentral/text-anonymization-benchmark) | `558e09e` | MIT. Ran the official per-annotator evaluator from its verified checkout and used the train/dev/test supervision and entity IDs. Inspected Longformer token alignment, 4,096-token windows, direct and quasi labels, subsampling and weighted loss. |
| [NeuralTextSanitizer](https://github.com/NorskRegnesentral/NeuralTextSanitizer) | `c5a8d6b` | MIT. Inspected NER, contextual mask classification, masked-LM surprisal, web query emulation and CP-SAT. Adapted the local selection problem and used the original optimization component as a separate control. |
| [Presidio](https://github.com/microsoft/presidio) | `b8b8a41` | MIT. Inspected analyzers, context scoring, recognizer registry, validation and replacement operators. Executed release 2.2.364 using English spaCy small, including a local public-suffix snapshot for offline email validation in the corrected adapter. |
| [OpenAI Privacy Filter](https://github.com/openai/privacy-filter) | `f7f00ca` | Apache-2.0. Inspected sequence decoding and training/evaluation architecture. Ran its pinned quantized ONNX checkpoint through the inherited bounded adapter. Adapted legal BIOES decoding to the TAB category layout. |
| [SEAL](https://github.com/kykim0/SEAL) | `507102b` | No repository license file located. Inspected trajectory, SFT and DPO scripts. Implemented an independent gold-derived span preference ranker. |
| [LLMPrivacy](https://github.com/eth-sri/llmprivacy) | `d9cd919` | MIT. Inspected attribute inference and anonymization pipelines. Adapted the residual evaluation to fictional benchmark subjects and local span evidence. |
| [LLM anonymization](https://github.com/eth-sri/llm-anonymization) | `5dafa6d` | MIT. Inspected its iterative inference and anonymization implementation. |
| [Eternis Anonymizer GRPO](https://github.com/EternisAI/anonymizer-grpo) | `e3c7b5c` | No repository license file located. Inspected supervised and GRPO code, generation examples and tool-call schema. Ran the separately CC BY-NC 4.0 licensed 0.6B GGUF for local academic inference. |
| [Tonic PrivacyBench metrics](https://github.com/TonicAI/privacy_bench_metrics) | `2a88231` | The README leaves the code license open. Inspected span recall, per-character consistency, grouping, native offsets and rule/LLM judges. Implemented local checks against the separately CC BY 4.0 licensed dataset. |
| [SPIA source](https://github.com/maisonOP/spia) and [SPIA-Benchmark](https://github.com/spia-bench/SPIA-benchmark) | `3fa78a1`, `1b90197` | MIT. Inspected inference evaluation and adapted TAB Longformer in both snapshots. Used the earlier pinned release for matched PANORAMA results. |

The MiniLM weights are Apache-2.0, Yalen is MIT, Horizon is Apache-2.0 and Nym is MIT. License and SHA-256 checks apply separately to the weights and data. Neither the proprietary Tonic synthesis implementation nor its commercial judges were used. The research adapters read only public or authored evaluation inputs. No real-person inference, external document queries or private Vault access occurred. [MiniLM](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2) · [Yalen](https://huggingface.co/YalenLabs/yalen-pii-ner-multilingual) · [Eternis GGUF](https://huggingface.co/eternisai/Anonymizer-0.6B-gguf) · [PrivacyBench](https://huggingface.co/datasets/TonicAI/Privacy-Bench)

## Published reference results

| Reference | Reported result | Matching limits |
|---|---|---|
| TAB Longformer, Table 8, window 4,096, weights (10, 1) | 100.00% direct entity recall, 91.60% quasi entity recall, 83.60% uniform token precision, 85.00% information-weighted precision | Published full test. The local runs use 32 of 127 test documents and the official evaluator configured with English spaCy small. The original trained weights were not found in the inspected TAB release. |
| Otto et al., English discharge summaries, Table 2 | RoBERTa-large 90.60% micro and 72.40% macro F1 for indirect identifiers. The reported few-shot ChatGPT-5.2 comparison was 50.90% micro F1 | Dedicated clinical span taxonomy and different cohort. Inspected category imbalance and candidate-filter omissions. No licensed reproduction assets were obtained. |
| Madaan et al., Table 1 | TAB Longformer token recall 92.9%, precision 88.2%. Presidio token recall 76.6%, precision 58.2% | Independent published run and scoring setup. The paper's sensitive-span multi-token completion uses a task-specific Longformer MLM vocabulary. |
| SEAL, LLM anonymization, SPIA and RAT-Bench | Report adversarial inference, utility or subject-specific exposure under their own models and protocols | Used as design references for bounded review, preference learning and fictional inference. A failed attack is inconclusive. |

[Official TAB paper](https://aclanthology.org/2022.cl-4.19/) · [Clinical indirect identifiers](https://aclanthology.org/2026.legal-1.11/) · [Multi-token completion](https://aclanthology.org/2026.eacl-long.276/) · [SEAL](https://arxiv.org/abs/2506.01420) · [LLM anonymization](https://arxiv.org/abs/2402.13846) · [SPIA](https://aclanthology.org/2026.acl-long.778/) · [RAT-Bench](https://arxiv.org/abs/2602.12806)

The 2026 NeuralTextSanitizer study evaluates privacy-oriented recognition, word surprisal and linked spans. Those motivate an explicit verification and selection stage. The local hitting-set costs are character counts and the constraints are hypothetical. The evidence-verification papers motivate requiring the scanner to return original source offsets and limiting escalation. [NeuralTextSanitizer](https://aclanthology.org/2022.aacl-main.18/) · [Empirical follow-up](https://link.springer.com/article/10.1007/s10579-026-09911-1) · [Localized adversarial anonymization](https://aclanthology.org/2026.findings-acl.274/) · [GuardianAgent](https://aclanthology.org/2026.findings-emnlp.1729/)

## Experimental design

The [protocol](../research/phase7/manifests/protocol.json) fixes seed 7302026, sample selections, metrics and promotion criteria. Promotion requires at least 99% direct character recall, at most a 0.2-point direct recall loss, at least a five-point quasi recall gain and two-point exact typed F1 gain, at most a three-point precision loss, and at most 1.5 seconds of additional warm p95. Exact restoration and independent multilingual evidence are also required.

Complete-document encoding increased computational cost substantially. Before final architecture selection the TAB training sample was reduced from 112 to 48 documents, development from 32 to 18 and test from 64 to 32. The SPIA study retained 72 training, 24 development and 24 test documents. Each selected document was encoded in full. The frozen training features comprised **87,485 tokens** across 95 discovery-training documents. Twenty-five disjoint training documents supplied verifier proposals. The historical runs used their original training recipe and its short-token behavior. Even development positions calibrated operating points and odd positions compared the configurations. The shortlist was frozen before the new heads were evaluated on TAB, SPIA or the new PrivacyBench+ cohort.

The runner preserves original Unicode scalar offsets. Research candidates carry category, policy, detector provenance, confidence and review eligibility. Unmapped categories remain unknown outside the training taxonomy. TAB and SPIA use their own mapped categories and character policy labels. The TAG projection prioritizes direct mentions and takes one typed boundary assignment when subword offsets overlap. BIOES decoding, a typed start/end proposal lattice, pooled span embeddings, hard-negative screening and weighted interval scheduling operate on that projection. Base detections remain reserved in conservative hybrids. Optimistic union controls allow overlap and describe coverage and review burden.

TAB and SPIA are historically exposed Veil regression datasets. The new PrivacyBench+ slice contains 72 complete human-labeled synthetic workplace messages from three companies excluded from the replacement pilot. It was opened after the new heads and operating points were fixed. External models' pretraining exposure is unknown. Three source sets contain few indirect overlay annotations, and none landed in the digest-selected 72 messages. Organization is a quasi proxy for that slice. The hard multilingual challenge and structure fixtures are authored diagnostics. The Arabic Sitr dataset omits person annotations and clinical MEDDOCAN measures a different annotation policy. REDACT requires additional access terms, which were not accepted. [PrivacyBench+](https://huggingface.co/datasets/Tracer-ML/PrivacyBench-Plus) · [Sitr](https://huggingface.co/datasets/mabahboh/sitr-arabic-pii) · [MEDDOCAN](https://zenodo.org/records/4279323) · [REDACT](https://huggingface.co/datasets/guneeshv/REDACT-PII-Benchmark)

The primary matched outcome is the change in document-aggregated micro character F1 together with the specified recall and precision constraints. TAB paired intervals resample documents, using 1,000 deterministic draws. SPIA source-family dependence and the small authored samples make ordinary document intervals unsuitable for independent generalization claims. Calibration is exploratory across the candidate matrix. The statistical analysis workflow informed the pairing and reporting. [Scientific Agent Skills](https://arxiv.org/abs/2609.00065)

## Model training and diagnostic experiments

| Variant | TAB development precision | TAB development quasi recall | TAB development character F1 |
|---|---:|---:|---:|
| 5k tokens, full-distribution CE | 77.54% | 59.32% | 66.61% |
| 25k tokens, full-distribution CE | 82.94% | 68.19% | 73.71% |
| Full 87,485 tokens, CE | 84.23% | 75.00% | 79.32% |
| Moderate ordinary retention | 78.19% | 82.02% | 79.99% |
| Aggressive ordinary retention | 62.72% | 89.70% | 73.77% |
| Aggressive plus prior correction | 83.50% | 71.32% | 76.53% |

Values are from the nine-document eligibility slice and calibrated points. The named 100k cap reaches the full 87,485 tokens and duplicates that training input. The moderate sample retained 48,668 tokens and the aggressive sample retained 22,374. This demonstrates a large operating-point effect. The prior correction recovers precision at a recall cost. The historical classifier's broad labeling and truncation change both discovery and boundaries. The learning curve shows gains up to the available ceiling and does not establish saturation.

The study fit policy CE, weighted CE, focal, balanced batches, balanced softmax and asymmetric weighting, with and without neighboring context where applicable. It fit typed token, typed BIOES, boundary-weighted BIOES, neighbor-context BIOES, random and hard-negative span verifiers, and a 20,244-parameter shared projection with a typed-boundary and policy head. The verifiers used actual model candidates and explicit TAB no-mask annotations as negative evidence for the protection decision when their spans were not gold-sensitive. Neither span verifier supplied a net gain across matched tasks. The joint head trained in about 9.35 seconds on cached representations. Encoder extraction was the major research cost. Training artifacts and calibrations are identified by SHA-256 and stored locally.

On TAB development, legal BIOES decoding yielded **59.6% exact typed F1**, compared with **47.4%** for local argmax and **52.5%** for bounded onset/end pairing. On SPIA development the independent pairing and argmax variants lost many spans, particularly on descriptions outside the legal annotation distribution. The learned boundary and category labels improved exact spans on TAB. The direct/quasi token head lacked semantic types, so exact typed matches could only come from baseline components when it was added. Full-boundary oracle evaluation and proposal recall ceilings are included in the result JSON. Those diagnostic masks were never used as predictions.

For 87 direct TAB gold mentions, v1 had 43 exact typed matches and 86 overlapping predictions. The contextual BIOES head gave 70 exact typed matches but overlapped only 81. For the eight hard-challenge descriptions, standalone contextual BIOES overlapped every gold span and produced zero exact typed matches. Six descriptions overlapped multiple predictions. Reserving v1 reduced proposal discovery to six overlaps. These diagnostics distinguish excess segmentation and outside-taxonomy descriptions from entirely missing candidates. [Boundary oracles](../research/phase7/results/boundary-oracles.json)

The matrix contains 52 named configurations, including controls, loss and coverage ablations, specialist routing and verifier combinations. Fifty completed the selected TAB development slice and 49 completed the SPIA development slice in the original run. The 87,485-token full and 100k-cap controls coincide. Its final shortlist contained 17 names. The exploratory fusion follow-up trained a 26-feature logistic model and a soft preference ranker on dev candidate alternatives. Its exact agreement gate was essentially redundant on SPIA and the difficult challenge. Unconstrained full union lost more typed precision than weighted disjoint selection. Learned fusion gave TAB character F1 72.59% against v1's 71.75%, with typed F1 46.47% against 46.63%. The preference variant reached 71.49% character F1 on TAB. SEAL-style teacher trajectories and critiques were inspected but were not reproduced.

## Matched detection results

Character, exact and exact typed F1 use micro counts on each cohort. Direct and quasi columns are character recall. For the challenge the quasi column instead shows the annotated indirect description character recall. Baseline processing was run afresh using verified Horizon and Nym weights and local CPU inference.

| Cohort and configuration | Character F1 | Exact typed F1 | Direct recall | Quasi or indirect recall | Fully covered |
|---|---:|---:|---:|---:|---:|
| TAB 32, v1 | 71.75% | 46.63% | 92.76% | 82.67% | 0 |
| TAB 32, contextual BIOES | **81.91%** | **62.99%** | 92.49% | 78.59% | 4 |
| TAB 32, v1 + Privacy Filter union | 72.95% | 53.57% | **97.96%** | 84.90% | 3 |
| TAB 32, v1 + multitask | 71.97% | 46.01% | 92.76% | 84.58% | 0 |
| TAB 32, Presidio | 65.32% | 45.64% | 59.65% | 84.73% | 0 |
| SPIA 24, v1 | 83.10% | 52.22% | 99.58% | 50.00% | 4 |
| SPIA 24, historical head union | 78.10% | 25.34% | **100.00%** | **85.94%** | 16 |
| SPIA 24, v1 + multitask | **84.99%** | 53.40% | 99.58% | 59.07% | 8 |
| SPIA 24, v1 + Privacy Filter union | 83.00% | **53.73%** | **100.00%** | 51.25% | 5 |
| Challenge 16, v1 | 32.35% | **62.07%** | **100.00%** | 1.89% | 4 |
| Challenge 16, historical head union | **44.08%** | 11.76% | **100.00%** | **53.96%** | 4 |
| Challenge 16, v1 + BIOES | 41.81% | 38.30% | **100.00%** | 18.30% | 4 |
| Challenge 16, v1 + multitask | 37.79% | 52.94% | **100.00%** | 7.74% | 4 |
| PrivacyBench+ 72, v1 | 85.58% | 52.13% | 84.30% | 48.15% | 24 |
| PrivacyBench+ 72, contextual BIOES | 36.41% | 15.35% | 71.35% | 79.63% | 19 |
| PrivacyBench+ 72, Privacy Filter | 82.30% | **63.64%** | 84.41% | 3.09% | 29 |
| PrivacyBench+ 72, v1 + Privacy Filter union | **88.46%** | 59.92% | **91.55%** | 48.15% | 35 |

The contextual BIOES TAB character F1 delta is +10.16 points with paired 95% interval **+6.76 to +14.04**. For v1 + Privacy Filter the delta is +1.19 points with interval **+0.38 to +2.48**. For v1 + multitask the interval spans zero, **−0.32 to +0.93**. The standalone boundary head had strong exact boundaries on legal text and performed poorly on the new chat cohort. Its precision and boundary gains therefore describe legal specialization. On the hard multilingual test, improved character F1 frequently came from partial or broad masks. V1 + hard verifier gave 13.6% indirect recall, below the unverified BIOES addition's 18.3%, with little precision benefit. The historical result reproduces the prior coverage versus review burden trade-off.

The official TAB subset scorer gave v1 **96.83% direct entity recall, 83.85% quasi entity recall and 64.54% token precision**. Contextual BIOES scored **89.21%, 77.02% and 86.47%**, respectively. V1 + multitask improved official quasi entity recall to **85.76%**, and v1 + Privacy Filter scored **96.83%, 84.61% and 64.94%**. These subset measurements fall short of the published Longformer privacy recall targets and are only approximately comparable because of the subset and tokenizer. This local evaluator did not produce information-weighted precision.

The same frozen models were replayed on 16 separate PrivacyBench+ document pages containing verified positive indirect-overlay annotations, limited to one page per source file. Baseline v1 covered **28 of 204** overlay characters (13.73%), contextual BIOES covered **176 of 204** (86.27%) and the conservative hybrid covered **100 of 204** (49.02%). Across the page-level human labels, exact typed F1 fell from **34.81%** for v1 to **29.83%** for the hybrid. The overlay has sparse positive-only labels, so its number quantifies coverage of those annotations. [Indirect-overlay diagnostic](../research/phase7/results/privacybench-plus-indirect-diagnostic.json)

On the Arabic Sitr 48-document regression, v1 achieved **75.56% character F1**, **63.25% exact span F1** and 22 fully covered documents. The contextual BIOES hybrid reached 75.32% character F1 and 62.87% exact span F1. The joint hybrid attained 63.89% character F1. These cohorts support keeping v1 for Arabic. [Sitr results](../research/phase7/results/detection-sitr-frozen.json)

On 24 Spanish MEDDOCAN test documents, v1 yielded **92.09% character F1 and 71.43% exact span F1**. V1 + multitask measured 89.77% and 68.21%, and v1 + contextual BIOES measured 88.98% and 68.40%. The close policy supervision from the English training corpora did not transfer into a clinical gain. [MEDDOCAN results](../research/phase7/results/detection-meddocan-frozen.json)

On 32 RedactionBench documents, v1 completed 31 and timed out on one long request on both attempts. Its all-request character F1 was 32.35%, with the timeout counted as empty. The frozen MiniLM multitask head alone completed all 32 and scored 48.72% character F1 and 2.39% exact span F1, compared with 6.78% exact span F1 for v1 including the failed request. The failed-baseline request makes the hybrid's 52.43% character F1 an incomplete end-to-end result. The corrected offline Presidio recipe completed 32/32 and scored 45.66% character F1. The benchmark uses its own mandatory and contextual labels and contains much denser masks than the multilingual challenge. [Frozen RedactionBench comparison](../research/phase7/results/detection-external-frozen.json) · [Presidio and baseline controls](../research/phase7/results/redactionbench-reference-controls.json) · [v1 timeout retry](../research/phase7/results/cache-v1-redactionbench-retry.json)

The matched single-model controls on SPIA measured **80.53% character F1** for Horizon + core, **81.79%** for Nym + core, **64.66%** for Yalen + core and **72.41%** for Privacy Filter + core. Default v1 obtained **83.10%**. Explicit affiliated roles made no change on that cohort or the hard challenge. These comparisons help explain why simple additions or one specialist alone failed to displace v1. [Matched model controls](../research/phase7/results/reference-controls.json)

The [development and holdout ledger](../research/phase7/results/detection-study.json), [TAB score file](../research/phase7/results/detection-tab-frozen.json), [external PrivacyBench+ file](../research/phase7/results/privacybench-plus.json) and [fusion follow-up](../research/phase7/results/fusion-exploratory.json) retain errors, policy-specific counts, timing, per-language results and per-run denominators. Historical Presidio SPIA rows in the first ledger are marked incomplete because the publisher's email recognizer attempted a public-suffix refresh. The isolated standalone adapter substitutes Veil's existing suffix-snapshot recognizer. Its retry completed all 24 SPIA test requests. The 12 unsupported non-English challenge rows are marked incomplete. [Offline retry](../research/phase7/results/detection-spia-challenge-frozen.json)

## Document structure and subject association

The 32 matched CSV/XLSX controls contained Unicode, literal pipes inside a cell and counterfactual stock-code headings. Veil v1 covered all 256 employee-ID characters but made **0 of 32 exact typed employee-ID matches**. The flattened-column replay offered 16 typed matches, and the parser-backed replay offered 32. Through the actual application pipeline, 27 exact-span category alternatives and five disjoint new review candidates were offered. Simulated acceptance yielded **29.83% exact typed F1** across the full control set, compared with 0% for v1 and 16.24% for flattened-column replay. The test verified identity of quick-processing spans for every matched document. This measures staff-code typing on the fixture schema. A separate DOCX research probe traversed actual XML cells behind the existing canonical text mapping. It recovered 8/8 staff ID spans with no false positives, against 4/8 for flattened columns, on 16 authored Word documents. It abstained when merged cells repeated the same XML node. DOCX geometry, broad column inference and inferred table ownership remain outside production integration. [Spreadsheet results](../research/phase7/results/spreadsheet-structure.json) · [Word diagnostic](../research/phase7/results/docx-structural-diagnostic.json)

TAB existing coreference was evaluated over 271 annotator views from 64 documents. Exact normalized name matching attained **97.55% pairwise precision and 77.25% recall**, with 23 false links. Unique alias candidate links attained **95.51% precision and 78.94% recall**, with 44 false links. The conservative distance-limited rule sacrificed recall and did not exceed exact-match precision. In the new 16-document multilingual diagnostic, consistency constraints using supplied cannot-links yielded 100% precision and 78.10% recall. Automatic conservative matching without those constraints gave 70.37% precision and 59.38% recall. These results support retaining user-confirmed links and explicit separation. No automatic identity merge was deployed. [Identity study](../research/phase7/results/identity-study.json)

## Replacement, consistency and restoration

The application currently assigns category tokens. Pseudonymization stores mappings in an encrypted project Vault and supports individually confirmed alias links and same-value separation. The occurrence ledger records the actual approved spans and tokens. The local study compared an occurrence placeholder control, a value-consistency proxy for the existing project behavior, category-specific Faker, a dependency graph with a single identity draw, bounded collision-aware graph draws, and contextual generalization and date shifting. It ran identical gold inputs first and then v1-selected spans with predicted associations. The value-consistency proxy does not reproduce every path through native Vault normalization and confirmed alias handling.

| Gold-scope check, 16 authored cases | Typed | Local Faker | Graph | Constrained graph | Context + graph |
|---|---:|---:|---:|---:|---:|
| Exact restorations | 16/16 | 16/16 | 16/16 | 16/16 | 16/16 |
| Alias coherence | 0/64 | 1/64 | 61/64 | **64/64** | **64/64** |
| Email and organization domain coherence | 0/16 | 0/16 | **16/16** | **16/16** | **16/16** |
| Same-output collisions for known different persons | 0/16 | 0/16 | 0/16 | 0/16 | 0/16 |
| Chronological intervals retained | 0/16 | 0/16 | 0/16 | 0/16 | **16/16** |
| Indirect spans replaced by a short generalization | 0/32 | 0/32 | 0/32 | 0/32 | **32/32** |

The original graph pilot produced name-derived email handles in 12 of 16 cases. Arabic used a generic ASCII fallback. The new code derives a Latin handle from the synthetic Arabic name and retains the original occurrence ledger. The constrained variant reduced cross-document display-name reuses from three to one in the authored pilot. With a small name pool, independently generated display names can still repeat. The dates in the preserve policy used a common per-subject nonzero ISO date shift including leap day. That preserves intervals and can preserve identifying patterns. Opaque placeholders remain useful when dependent replacements or policy-approved generalizations cannot be validated.

The v1 exact typed span score on the 16 documents was 45.56% before synthesis. All simulated predicted-span plans restored exactly, but the missed spans and unresolved links remained in the protected output. On 48 Tonic PrivacyBench documents with supported disjoint gold spans, every variant restored canonical text in 48 of 48 tests. The fixed-scope run measured 623 label-aligned replacements. The public evaluation code informed the metrics, and local counts have their own policy. These are not official Tonic or grammar-judge scores. [Identity study](../research/phase7/results/identity-study.json) · [Tonic local evaluation](../research/phase7/results/tonic-local.json)

## Generative proposals, residual privacy and optimization

The 396.7 MB Eternis Q4 model ran via llama.cpp CPU. In the strict publisher tool-call format, no complete wrapped call was accepted over 56 requests in four roles. A fictional diagnostic showed complete JSON inside a code fence. The modified adapter accepts an exact bounded JSON object, validates each original against a unique source occurrence and rejects altered or duplicate source coordinates. For the first ten challenge cases, the alternate parser accepted complete JSON on six standalone requests and eight indirect requests. The indirect prompt reached 33.98% indirect character recall and 38.32% overall character F1 in that slice. The verifier yielded no indirect character coverage. The replacement role passed zero of four requested replacements through syntax, source and safety checks. See the separate [strict](../research/phase7/results/eternis.json) and [adapted](../research/phase7/results/eternis-json-adapted.json) runs. Source text and suggestions were never exported by the model or written to the result files.

On 16 SPIA documents, repeating v1 over the visible residual recovered no additional spans, with 2.22 seconds additional p95. A Yalen rescan proposed two extra review items and moved quasi recall from **47.50% to 50.25%**. The two-pass BIOES rescan reached **52.25%** quasi recall while character F1 fell from 80.94% to 79.21%. Verified residual offsets excluded already protected ranges. The bounded char n-gram classifier for RAT-Bench fictional attribute inference equaled majority-class accuracy on unprotected text in all three levels. Its protected scores are inconclusive about anonymity. [Residual review and fictional inference](../research/phase7/results/residual.json)

For 68 hypothetical subject-level attribute pair constraints across the multilingual replacement fixture, protecting only direct identifiers spent 883 characters and left all 68 pairs uncovered. Protecting all selected spans spent 2,731 characters. Greedy and exact local hitting set each spent **1,288 characters** and covered all specified pairs with mandatory direct selections intact. This is 52.8% fewer changed characters than protecting every selected span in the fixture. The unmodified upstream CP-SAT component matched the exact independent cost on all 16 documents and satisfied all supplied constraints. [CP-SAT reproduction](../research/phase7/results/sanitizer-cpsat.json) The assumed pairs and costs determine the result. The optimizer has no authority to change user selections. [Optimization data](../research/phase7/results/identity-study.json)


### Combined detection and synthesis

| Simulated review choice, 16 authored documents | Exact typed detection F1 | Remaining direct characters | Remaining indirect characters | Exact restorations |
|---|---:|---:|---:|---:|
| Gold approved occurrences | 100.00% | 0 | 0 | 16/16 |
| v1 quick-eligible | 45.56% | 263 | 941 | 16/16 |
| v1 + shared multitask head | 45.18% | 244 | 941 | 16/16 |
| v1 + multitask + residual Yalen | 46.40% | 232 | 941 | 16/16 |

The simulated user accepts each disjoint displayed proposal. The complete combination saves 31 additional direct characters on this diagnostic, with no gain on its authored indirect descriptions. The original and revised graph runs support different populations of aliases and dates once the detector fragments the source span or leaves a subject unassigned. The full graph cannot repair those upstream gaps. [Combination results](../research/phase7/results/identity-combination.json)

## Performance

These live, fresh-process runs used the same ten SPIA family-holdout documents and two ONNX CPU threads. Warm p95 is the highest of nine warm requests. Setup includes artifact checks and eagerly loaded specialists. The v1 model sessions load lazily, so its first request includes their initialization. This machine was running other research tasks. Differences in concurrent load contributed to less time for some augmented requests. Cached component comparisons provide the marginal latency estimate, and the fresh-process peak RSS captures actual coexistence.

| Live configuration | Setup | First request | Warm median | Warm p95 | Peak RSS |
|---|---:|---:|---:|---:|---:|
| v1 | 0.06 s | 31.62 s | 764 ms | 1,771 ms | 1,851 MiB |
| Multitask MiniLM | 2.76 s | 0.09 s | 85 ms | 140 ms | 621 MiB |
| v1 + multitask | 2.26 s | 16.63 s | 713 ms | 854 ms | 2,221 MiB |
| v1 + Privacy Filter | 4.25 s | 10.52 s | 672 ms | 1,057 ms | 2,656 MiB |

No live request failed. In the cached 24-document SPIA comparison, v1 p95 was 3.64 s, the multitask hybrid 3.72 s and Privacy Filter union 4.37 s. In the larger TAB regression workload those p95 values were 28.68 s, 32.86 s and 50.44 s. The 127.5 MB MiniLM assets are much smaller than the approximately 945 MB Privacy Filter assets. Eternis used approximately 1,000 MiB peak RSS and its adapted indirect probe reached 19.59 s p95. The lightweight graph-constrained generator took roughly 1.1 ms median on the 16 gold cases, and context plus date shifting took about 10.5 ms in its initial run. [Live v1](../research/phase7/results/runtime-v1.json) · [Live MiniLM](../research/phase7/results/runtime-joint.json) · [Live multitask hybrid](../research/phase7/results/runtime-v1+joint.json) · [Live Privacy Filter hybrid](../research/phase7/results/runtime-v1+opf.json)

## Integration and guarantees

In Inference → Profiles, create a custom profile based on the Default steps and add **Spreadsheet staff ID suggestions** as a span-detection step. Confirm that employee IDs are among the selected categories. Import a CSV or XLSX and detect using the matching document language. The native parser records cell boundaries, retains them in memory for the current source, and passes them only when the source identifier and canonical-text SHA-256 agree. Truncated, stale or structurally inconsistent layouts are ignored. Source offsets, category selection, user rules, cancellation and non-overlap validation still apply. Project mappings, protected export and the Vault schema use their existing mechanisms.

The component supports English, French, Spanish and Arabic heading variants. It normalizes the Arabic heading for comparison while keeping original source offsets. A shape-limited candidate is an optional review item or a category alternative. The latter preserves the existing detection's quick eligibility until the user selects and explicitly accepts the new category. No model or configuration download is required for the spreadsheet extension.


## Validation

The Python suite passed 229 tests on NixOS, including imported parser offsets, worker cancellation and incompleteness, multilingual handling, document parsing/export and artifact ownership. Seven isolated research tests passed. The Rust suite passed 97 tests. Twelve optional local-engine tests passed in a separate run, including multilingual review and restoration, native DOCX and PDF, the new spreadsheet profile, the inherited role path and verified v1 IPC. The synthetic performance benchmark and release namespace fixture were not run. The new SQLCipher property-style round trip persisted 24 randomized Unicode documents, reopened the Vault and passed both complete and occurrence-selected restoration. Node's four test files, lint and the production build passed. Two earlier Rust suite attempts showed timing and executable-race failures in crash fixture subprocesses. The final run used bounded test concurrency and no competing build of the same target. [Test evidence](../research/phase7/results/validation.json)

## Family disposition

| Family | Highest evidenced status and coverage |
|---|---|
| A specialized training | **Evaluated**. Historical reproduction, corrected distributions and priors, losses, learning curves, hard contextual examples and neighboring tokens. Alternative embeddings and encoder fine-tuning were investigated through available detectors and publications. Fresh alternatives were not trained. |
| B boundaries | **Evaluated**. Typed BIOES/argmax, paired boundary marginals, local lattice, pooled span verification, weighted scheduling and diagnostic boundary ceilings. No learned CRF or separate nonlinear endpoint models. |
| C taxonomy | **Evaluated**. Typed head, policy and typed-boundary hierarchy and joint projection. No invented application taxonomy or independent subject loss. |
| D verification | **Evaluated**. Gold-trained random and hard candidate verifiers, bounded generative verification probe and conservative v1 preservation. No supervised cross-encoder. |
| E detector fusion | **Evaluated**. Existing core, Horizon ablation subset, v1, Privacy Filter, Yalen, Presidio and semantic heads. Category routing, agreement, logistic fusion, preference and union. No promoted language-specific routing or inference cascade. |
| F Eternis | **Evaluated**. CPU quantized 0.6B proposal, indirect, verification and replacement probes with exact occurrence checks. Larger weights were unnecessary for this test. |
| G adversarial training | **Evaluated** for independent gold-derived preference ranking and bounded second-pass review. **Investigated** for teacher distillation and DPO. |
| H document evidence | **Validated** for parser-backed CSV/XLSX suggestions. **Evaluated** for exact/normalized names in research. No production graph propagation or DOCX-cell detector. |
| I subject association | **Evaluated**. TAB and Tonic annotation views, authored conflicts and abstention. User-confirmed links remain authoritative. |
| J replacement baselines | **Evaluated**. Inspected native mapping, executed typed, value-consistent, Faker, dependency and context variants with gold and predicted input. |
| K identity graph | **Evaluated**. Root-dependent aliases and email/domain constraints, bounded search, protected assignment scope. No new Vault identity type or automatic graph persistence. |
| L multilingual replacements | **Evaluated** on 16 diagnostics. English, French, Spanish and Arabic name forms and neutral fallbacks. No independent grammatical judgments or demographic preservation claims. |
| M time and numeric | **Evaluated** for ISO intervals and collision-safe placeholders. **Investigated** for age/date and broader relationship constraints. |
| N multi-token replacement | **Evaluated** for short categorial generalizations and Eternis proposals. **Investigated** for specialized MLM and vocabulary expansion. |
| O subject-level privacy | **Evaluated** with supplied grouping and span exposure proxies. No verified population-risk or rarity estimate. |
| P residual inspection | **Evaluated**. Matched repeat-v1, Yalen, BIOES and one/two-pass scans plus fictional attacker controls. |
| Q optimization | **Evaluated**. Mandatory direct spans, deterministic greedy and exact hitting sets plus upstream optimizer control. Review-only research. |

## Limitations

The current evidence supports optional structural review in Veil. It supports further work on legal boundary specialization, conditional Privacy Filter augmentation and user-confirmed synthetic identity generation. It does not establish a stronger universal default. Effective indirect detection beyond known legal and subject domains remains the main research gap. Live multi-subject documents need independently adjudicated multilingual identities, hard negatives and cross-paragraph relationships before automated synthesis. Generative proposals need further tuning for valid output, evidence-grounded categories and physically safe replacements. The benchmark contains no human grammar or utility evaluation for these replacements. The numeric schemes only support narrow approved cases, and the invented identities have no anonymity guarantee.

Reproduction steps and known runtime requirements are in [REPRODUCE.md](../research/phase7/REPRODUCE.md). The handover archive contains source changes, report, checksums, aggregate experiment results and test evidence. Third-party source checkouts, model binaries, documents, embeddings, credentials and Vault files are excluded.
