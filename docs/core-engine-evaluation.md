# Phase 2 evaluation

## Design and reproduction

The baseline is Phase 1 commit `8b99e94`. It was measured before implementation. Both legacy modes were repeated with the same patched Stanza runtime and authorized temporary Arabic assets. The evaluation uses two fixed slices of previously generated fictional research data. The [challenge set](../engines/python/evaluation/heldout_challenge.jsonl) and [synthetic set](../engines/python/evaluation/heldout_synthetic.jsonl) each contain 48 documents. Each slice selected the 12 held-out IDs per language with the lowest SHA-256 sort keys. Together they contain 24 documents each for English, French, Spanish, and Arabic, including six explicitly mixed-language documents, 74 documents with sensitivity annotations, and 98 gold spans. Eleven separate development examples illustrate specific changes.

Every paired run used the same documents, language settings, hardware, available categories in that engine version, and CPU execution. Each mode opened a fresh copy of the existing model catalog and installed files. The catalog check verified both installed model IDs and hashes, native labels, four profile documents, and the active profile before the evaluator created its trial profile. Model activation uses the real graph, tokenizer, and runtime verification. The binaries were the existing Horizon Small quantized model at revision `a20835d` and Nym Small INT8 at `4348999`.

The Linux evaluation used a seccomp filter rejecting socket creation, connect, sendto, and sendmsg and verified the filter before importing the engine. The normal Python inference network guard was also active. This tested the native ONNX path without egress. Application confinement still relies on the process and runtime controls described in the [engine guide](modular-privacy-engine.md).

Run from the repository root with application Python dependencies and both models already installed:

```sh
mkdir -p /tmp/veil-baseline
git archive 8b99e94 engines/python/veil_engine | tar -x -C /tmp/veil-baseline
engine_python=engines/python/.venv/bin/python
library=/path/to/veil/app-data/privacy-engine
for mode in legacy rules horizon nym combined; do
  for source in /tmp/veil-baseline/engines/python engines/python; do
    "$engine_python" engines/python/evaluation/compare.py \
      --source "$source" --library "$library" --mode "$mode" --examples \
      --data engines/python/evaluation/heldout_challenge.jsonl engines/python/evaluation/heldout_synthetic.jsonl
  done
done
```

The first command requires an empty `/tmp/veil-baseline` directory. For legacy Arabic, supply the same Stanza resources in both trees. Set `VEIL_STANZA_DIR` for the Phase 2 process. Place the resources under the Phase 1 tree’s `engines/python/models/stanza` and expose the installed `padt_nocharlm.pt` under the old `padt.pt` filename in that tree. Stanza itself resolves the newer filename through its resources. Use the same PyTorch environment and `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, and `TORCH_FORCE_WEIGHTS_ONLY_LOAD=1` for both legacy runs. When the ONNX modules live outside the application venv, pass `--dependencies /path/to/onnx/packages` to append them after the base dependencies.

The benchmark reports micro-averaged exact-boundary and Unicode character precision, recall and F1. Character recall is the fraction of annotated sensitive characters covered. Complete coverage counts only documents with sensitive spans. A gold span with some covered characters and some exposed ones counts as partial exposure. Multiple predictions touching the same gold span count as fragmentation. A prediction overlapping two gold spans is an incorrect-merge proxy. Category accuracy is conditional on exact boundaries and allows a compatible canonical subtype when a fixture has only a coarse category. An exact-span false positive is any predicted range without an identical gold range. This includes fragments or overextended detections.

Latency is the full detection call from a warmed worker, outside model activation and catalog copying. The reported memory is maximum RSS sampled at component boundaries, so short-lived allocation peaks can be higher. These are paired descriptive measurements on a synthetic convenience sample. Fixture correlations, annotation granularity, and hardware variance limit generalization.

## Paired results

Each arrow shows Phase 1 → Phase 2 on the 96 held-out documents. Scores are percentages.

| Mode | Exact precision / recall / F1 | Character precision / recall / F1 | Exact-range false positives |
| --- | --- | --- | ---: |
| Legacy | 50.0 / 61.2 / 55.0 → 53.3 / 65.3 / 58.7 | 82.8 / 78.1 / 80.4 → 83.0 / 78.4 / 80.6 | 60 → 56 |
| Rules only | 69.0 / 40.8 / 51.3 → 77.6 / 45.9 / 57.7 | 91.5 / 49.7 / 64.4 → 91.8 / 50.7 / 65.3 | 18 → 13 |
| Horizon Small | 52.9 / 65.3 / 58.4 → 57.5 / 70.4 / 63.3 | 90.8 / 74.4 / 81.8 → 91.0 / 75.3 / 82.4 | 57 → 51 |
| Nym Small INT8 | 35.2 / 52.0 / 42.0 → 50.8 / 68.4 / 58.3 | 86.0 / 76.9 / 81.2 → 86.3 / 78.3 / 82.1 | 94 → 65 |
| Horizon + Nym | 34.8 / 57.1 / 43.2 → 50.3 / 74.5 / 60.1 | 84.6 / 77.6 / 80.9 → 85.0 / 79.2 / 82.0 | 105 → 72 |

| Mode | Fully covered / 74 | Partial gold / 98 | Fragmented gold | Crossing two gold spans | Correct category on exact matches |
| --- | ---: | ---: | ---: | ---: | ---: |
| Legacy | 49 → 51 | 13 → 11 | 2 → 2 | 0 → 0 | 52/60 → 54/64 |
| Rules only | 33 → 35 | 7 → 4 | 2 → 2 | 0 → 0 | 38/40 → 39/45 |
| Horizon Small | 49 → 52 | 19 → 16 | 8 → 7 | 0 → 0 | 62/64 → 63/69 |
| Nym Small INT8 | 38 → 49 | 34 → 20 | 24 → 11 | 0 → 0 | 47/51 → 59/67 |
| Horizon + Nym | 42 → 56 | 30 → 14 | 22 → 8 | 0 → 0 | 52/56 → 65/73 |

| Mode | Median ms | p95 ms | Max sampled RSS MiB | New reconciliation median / p95 ms | Native model calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| Legacy | 483.7 → 487.9 | 1215.9 → 1274.5 | 2734.9 → 2773.0 | 0.00 / 0.00 | 0 → 0 |
| Rules only | 30.2 → 28.4 | 88.1 → 84.2 | 645.1 → 644.6 | 0.00 / 0.00 | 0 → 0 |
| Horizon Small | 56.9 → 56.2 | 123.7 → 116.4 | 1301.2 → 1301.6 | 0.02 / 0.05 | 119 → 119 |
| Nym Small INT8 | 52.1 → 51.4 | 112.5 → 111.9 | 1103.0 → 1102.7 | 0.02 / 0.04 | 119 → 119 |
| Horizon + Nym | 82.6 → 83.1 | 151.4 → 150.0 | 1738.7 → 1745.4 | 0.03 / 0.06 | 238 → 238 |

The combined profile has the highest full-document coverage in this sample. Horizon alone has higher exact-boundary F1 and character precision. The combined profile gained exact matches and had a lower category accuracy among them. Crossing ranges were absent in this sample and the targeted tests cover unsafe joining boundaries.

## Observed examples

| Input / detections | Phase 1 | Phase 2 |
| --- | --- | --- |
| `4111111111111111` | Missed | Whole payment card |
| `4111 1111 1111 1111` | First `4111` as phone | Whole payment card |
| `4111-1111-1111-1111` | Missed in this reproduction | Whole payment card |
| `192.168.1.105` | Phone | IPv4 address |
| `adam@example.com` | Email address | Email address |
| `Mira Vale` in a labeled name field | Separate custom given and family names | One `PERSON` span |
| `Passport: AB1234567` | Generic `ID_NUMBER` | Whole `PASSPORT` span |
| Fictional password and PIN fields | `CUSTOM_PASSWORD` and phone | Separate `PASSWORD` and `PIN` spans |
| `02:33:44:55:66:77` | Whole `CUSTOM_MAC_ADDRESS` span from a model | Whole canonical `MAC_ADDRESS` span from the shared rules |

The first five rows reproduce the desktop category defaults with deterministic detection. With all categories enabled, the Phase 1 rules already recognized the reported card variants and IPv4. The remaining examples used both models and all categories. The eleven development examples are excluded from the held-out measurements above.
