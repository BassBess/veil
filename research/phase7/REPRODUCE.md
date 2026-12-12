# Reproduce Veil Phase 7.3 on Linux and NixOS

Use the Phase 7.3 working tree or apply the handover overlay to the recorded starting commit `bc857c59acd8595c18e8f52207938b63ec5e562d`. From the checkout, open the pinned Nix development shell with `nix develop`. The commands below run from the checkout root inside that shell.

## Environment and inputs

```bash
export VEIL73_ROOT="$PWD"
export VEIL73_WORK="$VEIL73_ROOT/research/phase7"
python -m venv "$VEIL73_WORK/.venv"
source "$VEIL73_WORK/.venv/bin/activate"
python -m pip install --require-hashes -r engines/python/requirements-linux-x86_64.lock
python -m pip install --require-hashes -r engines/python/requirements-test-linux-x86_64.lock
python -m pip install --only-binary=:all:   'scikit-learn==1.9.0' 'scipy==1.18.1' 'Faker==40.21.0'   'intervaltree==3.2.1' 'sortedcontainers==2.4.0' 'numpy==2.4.6'
export PYTHONPATH="$VEIL73_ROOT/engines/python:$VEIL73_WORK/experiments"
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 ORT_DISABLE_TELEMETRY=1
export VEIL_DEV_PYTHON="$VEIL73_WORK/.venv/bin/python"
export VEIL_PHASE7_TEST_CATALOG="$VEIL73_WORK/assets/v1-catalog"
```

Fetch only the public inputs needed for the selected runs. This is the network-enabled step. The repo clone and asset downloader use explicit public addresses, a temporary credential-free home, disabled clone hooks and SHA-256 verification. Model integration benchmarks can also use an existing disposable v1 catalog matching the curated model hashes.

```bash
python -m fetch_assets upstream minilm yalen opf sitr redactionbench meddocan tonic rat privacybench-plus
python -m evaluation.phase7_assets --catalog "$VEIL_PHASE7_TEST_CATALOG" --download
```

Yalen, Privacy Filter and MiniLM execute in local offline research adapters. All local reports omit document text and replacement values. The ignored feature/prediction caches are derived from the public research corpora, and can be regenerated. Keep asset directories separate from private documents and ordinary application data. PrivacyBench+ is Tracer's CC BY 4.0 adaptation of Tonic PrivacyBench v2.5. The manifests record both sources and the exact exported files used. The benchmark command does not accept restricted REDACT terms.

## Detection study

```bash
cd "$VEIL73_WORK"
python -m prepare v1 tab-dev spia-dev tab-test spia-test challenge sitr redactionbench meddocan --output results/cache-v1.json
python -m prepare core tab-dev spia-dev tab-test spia-test challenge sitr redactionbench meddocan --output results/cache-core.json
python -m prepare horizon tab-dev spia-dev challenge spia-test --output results/cache-horizon.json
python -m prepare nym challenge spia-test --output results/cache-nym-complete.json
python -m prepare v1-roles challenge spia-test --output results/cache-v1-roles-complete.json
python -m prepare yalen tab-dev spia-dev tab-test spia-test challenge sitr redactionbench meddocan --output results/cache-yalen.json
python -m prepare opf tab-dev spia-dev tab-test spia-test challenge --output results/cache-opf.json
python -m prepare presidio tab-dev spia-dev tab-test spia-test challenge redactionbench --output results/cache-presidio-offline.json
python -m prepare minilm spia-train spia-dev spia-test challenge tab-train tab-dev tab-test sitr redactionbench meddocan --output results/cache-minilm-full.json
python -m prepare minilm-legacy tab-dev spia-dev tab-test spia-test challenge --output results/cache-minilm-legacy.json
for cohort in tab spia; do
  python -m evaluation.semantic_train --assets assets --corpus "$cohort"     --train-count 112 --calibration-count 24 --legacy-tokenizer     --head "artifacts/previous-$cohort.npz" --output "results/previous-$cohort-training.json"
done
python -m study --evaluate spia-test challenge --output results/detection-study.json
python -m evaluate_frozen tab-test --official-tab --output results/detection-tab-frozen.json
python -m evaluate_frozen sitr --output results/detection-sitr-frozen.json
python -m reference_controls
python -m evaluate_frozen meddocan redactionbench --output results/detection-external-frozen.json
python -m reference_controls --redactionbench --output results/redactionbench-reference-controls.json
python -m fusion_study
python -m diagnostics
python -m privacybench_plus
python -m privacybench_plus --documents-overlay --per-company 8 --output results/privacybench-plus-indirect-diagnostic.json
```

The first report for the historically truncated adapter and the first Presidio run are preserved as earlier evidence. Presidio needs English spaCy small. Current preparation uses an offline public-suffix recognizer and reports unsupported languages. Measured row times reflect load and the order of the original runs. For a fresh performance comparison execute each recipe as a separate process with other workloads idle.

```bash
for config in v1 joint v1+joint v1+opf; do
  python -m performance "$config" --output "results/runtime-$config.json"
done
```

## Spreadsheet and replacement workflows

```bash
python -m evaluation.semantic_structure --catalog "$VEIL_PHASE7_TEST_CATALOG" --output results/spreadsheet-structure.json
python -m docx_structure
python -m identity_study
python -m identity_combination
python -m tonic_probe
python -m residual
```

For the optional NeuralTextSanitizer CP-SAT reproduction, create a separate environment and expose only its dependencies to the solver process. It executes the checked source file from the pinned checkout with approved fictional constraints.

```bash
python -m venv "$VEIL73_WORK/.venv/ortools-env"
"$VEIL73_WORK/.venv/ortools-env/bin/python" -m pip install --only-binary=:all: 'ortools==9.15.6755'
PYTHONPATH="$VEIL73_WORK/.venv/ortools-env/lib/python3.12/site-packages:$PYTHONPATH" python -m sanitizer_solver
```

For the optional noncommercial Eternis probe, fetch the Q4 model and install the public CPython-compatible binary wheel. Keep local model assets out of any distributed archive. CPU latencies for these probes are appreciably longer.

```bash
python -m fetch_assets eternis
python -m pip install --only-binary=:all:   --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu 'llama-cpp-python==0.3.38' 'numpy==2.4.6'
python -m eternis_probe
python -m eternis_probe --allow-json --count 10 --max-tokens 144 --output results/eternis-json-adapted.json
```

Input checks require unique exact source occurrences and a bounded structure. The graph runners simulate approved replacement plans and restore canonical text in memory. Application pseudonymization still uses the native Vault and occurrence ledger.

## Application profile and tests

In the desktop **Profiles** page, create a new profile using the Default v1 steps, add **Spreadsheet staff ID suggestions** under span detectors, and save and activate the new profile. Import a CSV or XLSX, select its language and enable employee IDs. The adjacent stock-code control is a useful check. A detected code may offer **Use employee ID category**, which selects the alternative and keeps the item pending until accepted. For a fresh CLI activation example see the native IPC test in [engine.rs](../../apps/desktop/src-tauri/src/engine.rs).

```bash
cd "$VEIL73_ROOT"
python -m unittest discover -s research/phase7/experiments -p test_research.py -v
(cd engines/python && python -m unittest discover -s tests -v)
npm ci --prefix apps/desktop
npm --prefix apps/desktop run lint
npm --prefix apps/desktop run build
node --test apps/desktop/tests/*.test.mjs
cargo test --jobs 2 --manifest-path apps/desktop/src-tauri/Cargo.toml -- --test-threads=2
for test in spreadsheet_review_flows_through_native_import_and_engine   affiliated_role_profile_returns_review_only_spans_through_ipc verified_v1_models_run_through_native_ipc; do
  cargo test --jobs 2 --manifest-path apps/desktop/src-tauri/Cargo.toml "$test" -- --ignored --test-threads=1
done
cargo test --jobs 2 --manifest-path apps/desktop/src-tauri/Cargo.toml --lib --   --ignored --test-threads=2 --skip database::benchmark --skip process::namespace_tests
```

The Python language tests need installed multilingual assets. With the repository-supported Stanza and PyTorch versions, use `VEIL_STANZA_DIR="$VEIL73_WORK/assets/stanza" python -m veil_engine.setup_models --languages ar` for the optional legacy Arabic tests. French and Spanish spaCy models can be installed with the same setup command. Export tests need the local Nix document libraries and suitable fonts. The lifecycle tests need loopback sockets for a local fixture server. Run Rust crash tests with a stable test binary and avoid another build of the same Cargo target during the suite.

## Continuing a run

`prepare` writes one atomic result per document and reuses verified cache keys. Failed documents remain visible in aggregate preparation summaries. Training artifacts are saved after each head. `evaluate_frozen` checks their hashes and uses the recorded development selections. Re-running it with a new output filename adds a cohort without recalibrating. Keep the historical truncated feature cache separate from the complete-document cache. Write public aggregate outputs under `results/`. Store model files, source clones, private caches and experimental environments under the ignored directories. The handover uses an overlay and a separate patch for tracked files. The archive includes no live Vault, dataset, model weights, third-party source or credentials.
