# Reproduce Veil Phase 7.5

Run from the repository root with the existing Phase 7 assets and environments.

```bash
research/phase75/run.sh
```

The command uses the pinned Nix shell, the native Python environment plus `.venv/extra`, two CPU threads, and the read-only research catalog. Where the Nix daemon socket is restricted, point to the already installed `veil-run` from the matching Nix build. This checkout ran with the following launcher.

```bash
export VEIL75_RUNTIME_LAUNCHER=/nix/store/zsyxbh13p506fvas70xfswh16bfpk4ff-veil-desktop-runtime/bin/veil-run
research/phase75/run.sh
```

The command validates the historical inputs, runs the finite development campaign, freezes the choice, and checkpoints the final predictions before aggregating metrics. The same command verifies an existing completed run or continues from its frozen artifact. Missing v1 predictions can also be prepared blind with `research/phase75/run.sh -m campaign --prepare-blind-v1`. That stage uses only the source text and document IDs and produces private predictions for reuse after the freeze. Checkpoints, logs, and local model files live under the ignored `research/phase7/private-cache/phase75` directory. A write guard keeps at least 5 GiB free with space for a checkpoint.

The model and manifest are local. The public manifest references a private checkpoint that the campaign builds from verified caches. For a one-request smoke test, send a single JSON line containing a fictional example to the opt-in runner.

```bash
printf '%s\n' '{"text":"Contact Mara Vale at mara@example.org.","language":"en"}' |
  research/phase75/run.sh research/phase75/checks/detect.py research/phase75/frozen-manifest.json
```

The opt-in runner validates the frozen profile against the research catalog and calls the ordinary Python engine with that profile. It uses source-code-point boundaries. `requires_review` marks suggestions that require a decision before protection. The runner opens the catalog read-only and leaves the Desktop Default recipe active.

The reporting follow-ups reuse the frozen predictions. To repeat them, pass the **private** frozen manifest to the context diagnostic so it can locate its sibling predictions directory.

```bash
research/phase75/run.sh -m unittest discover -s research/phase75 -p 'test_phase75*.py' -v
research/phase75/run.sh -m unittest discover -s research/phase75/checks -v
VEIL_STANZA_DIR="$PWD/research/phase7/assets/stanza" \
  research/phase75/run.sh -m unittest discover -s engines/python/tests -v
research/phase75/run.sh research/phase75/checks/independence.py
phase75_manifest="$(find research/phase7/private-cache/phase75/campaigns -maxdepth 2 -name frozen-manifest.json -print -quit)"
research/phase75/run.sh research/phase75/checks/context_errors.py "$phase75_manifest"
research/phase75/run.sh research/phase75/checks/consolidate.py
```

The TAB publisher scorer requires local `en_core_web_md`, `transformers` and an available offline `bert-base-uncased` masked-language-model snapshot. The inherited asset manifest contains the TAB data and code. The published [decision report](REPORT.md) describes the actual scorer dependencies and limitations of the completed run.
