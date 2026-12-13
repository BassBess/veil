# Veil 7.7 English profile preview

This directory bridges the Phase 7.6 experiments to Veil's Python engine. Run only with fictional fixtures. The application does not register the preview components, load publisher code or change Default v1. No installation, training, Vault writes, uploads or desktop profile changes are required.

## Local check

Start in the checkout root on the R13C Linux machine. The engine uses its existing project environment. The model workers use the previous CPU environment at `~/.cache/veil-76-screen/env`, its `r13/tf5` overlay and the pinned R13C files under `~/.cache/veil-76-screen/r13`. A cache miss or changed asset fails locally. The model code from CobuildX-AI/cbx-pii-extractor-17M and perplexity-ai/PII-Tracer runs in a separate Python process after SHA-256 verification. The CBX rotary constructor is adapted in memory for Transformers 5.27.1. No model weights are included. This preview trusts the local Python environments. Offline flags and Python network guards do not provide a native sandbox.

```bash
nix develop --offline -c bash <<'BASH'
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export ORT_DISABLE_TELEMETRY=1 OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2
PY="$PWD/engines/python/.venv/bin/python"
(cd engines/python && "$PY" -m unittest discover -s tests -p test_preview_profiles.py -v)
"$PY" -I -B research/phase76/verify.py
BASH
```

Fast runs CBX. Accurate runs full precision Tracer. The runner saves and activates each recipe in a new temporary catalog, then queries Engine.dispatch. Each profile uses Veil's existing shared detection, policy, taxonomy fusion and ranking. Each adds one model and a checksum rule for wrapped card numbers in labelled prose or a card column. The new rule never joins spreadsheet rows. A model prediction crossing cells fails the fixture. A model confidence of 0.5 is a placeholder for ranking, without probability calibration. Tracer's other_pii goes to review. The detectors have different category coverage and English is the only enabled language.

The 17 in-memory cases per profile test the Python TXT, CSV, XLSX and DOCX parsers, including quoted line breaks, Unicode and three negative controls. Console arrows compare raw model coverage with automatic eligibility after reconciliation. They do not indicate that a document was redacted. The content-free JSON under ~/Downloads also separates review-only coverage and exact category matches. It records a model's cold load separately from each warm request. Verified execution does not mean detection was perfect. Read the missed cases, controls, exposed digits, raw coverage losses and exact types. Errors and exposed card digits yield a nonzero exit.

## Remaining work

The runner accepts no customer files. Its worker is deliberately bounded to short fixtures. Do not expose it to the desktop or use it for production redaction. The existing 170-second deadline remains in force. Tracer's historical long-document p95 exceeded that budget. Full-document handling, cancellation under load, model provisioning, cross-language quality, native imports, review, replacement and restoration still need integration tests. Measure complete profiles on independent documents before making a release decision. Raw RedactionBench results do not transfer automatically to these profiles.

## 7.7b update

The runner now invokes detect_preview around the Python engine and adds five context probes to the original 17. The wrapper retains ambiguous stock codes, explicitly public invoice references and counts as review suggestions. Ignore neither these suggestions nor missing values in exports. The JSON distinguishes automatic coverage, coverage including review and extra detected categories. This update uses the same test examples that motivated the rules. It is a regression check only. The desktop and unwrapped Engine.dispatch remain unchanged.
