# Unified candidate

This snapshot starts from main 8055c1f and Office 422da4f. It includes the local research overlay and the Windows 01297ac changes. The superseded 1d66910 preview workflow is excluded. The Windows Full workflow still requires the dedicated preview repository and branch. Office is work in progress. Keep Default v1. This consolidation makes no new performance claims.

## Fresh Linux x86_64 checkout

From the root, use the pinned shell. The first and third commands need network access if inputs are missing. The second runs source checks only.

    nix develop
    bash scripts/setup/check-source.sh
    bash scripts/setup/bootstrap.sh
    bash scripts/setup/research.sh

The bootstrap creates the debug engine environment, installs locked runtime dependencies, refreshes node_modules with npm ci, and runs lint, build, Node and Rust library tests. The research script creates the separate native environment and the numerical overlay, then runs targeted tests. Full multilingual tests and research corpora need additional inputs. Follow research/phase7/REPRODUCE.md and the asset catalog instructions. Avoid running two builds concurrently. Start the desktop using the existing development instructions once its prerequisites are available.

## Historical evidence

Phase 7.4 scripts and reports live in research/phase75/history and reports. Some old scripts assume the original Downloads paths. Phase 7.5 aggregate metrics describe the historical run. Local absolute workspace prefixes in reports were shortened. The integrated Windows engine changes model_store.py and profiles.py. The separate optional fragment correction also changes the research model. Neither revision can claim historical replay by skipping hashes. In a disposable checkout of this integration revision, reverse the fragment patch if applied, then reverse windows-engine.patch from the integration kit. Restore matching assets, the catalog, caches and checkpoints privately before attempting replay. Preserve the original frozen manifest. Never publish Vault contents, secrets, virtual environments, private predictions or restricted corpora.

## Acceptance

Verify a separate fresh clone from the actual remote after review and publication. Match the accepted tree, build, exercise Office and Windows in their target environments, restore data from independent backups, and test model inference and research replay without reading the old workspace. Keep the old linked worktrees and backups until these checks pass.
