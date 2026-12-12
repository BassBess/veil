"""Resumable Phase 7.5 training, selection, frozen evaluation and regression campaign."""
from collections import Counter
import fcntl
import json
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter

import numpy as np

from baseline import STATE, code_and_catalog, main as fill_baseline
from development import REFERENCE, Setting, screen
from evaluation.phase7 import setup_profiles
from evaluation.semantic_cohorts import load
from final_evaluation import EXTERNAL, run_final
from fits import FIT_STAGE, CUTOFFS, WEIGHTS, atomic, fingerprint, save_json, train_stage
from inputs import ASSET_ROOT, SEEDS, cache, digest, split_hash
from measurements import SCORER, TabProtocol
from phase75_profile import Masker, opt_in
from train_auxiliary import auxiliary
from veil_engine.components import algorithms
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions

HERE = Path("research/phase75")
REGRESSION = [
    ("phase75", ["-m", "unittest", "discover", "-s", str(HERE), "-p", "test_phase75*.py", "-v"]),
    ("phase7_research", ["-m", "unittest", "discover", "-s", "research/phase7/experiments",
                        "-p", "test_research.py", "-v"]),
    ("engine_python", ["-m", "unittest", "discover", "-s", "engines/python/tests", "-v"]),
]


def run_command(arguments, folder, name):
    log = folder / f"{name}.log"
    print("run", name, flush=True)
    started = perf_counter()
    # Keep prior logs available after an interruption or a repeated failing run.
    if log.exists():
        log = log.with_suffix(f".{len(list(folder.glob(name + '*.log')))}.log")
    with log.open("w") as stream:
        out = subprocess.run([sys.executable, "-u", *arguments], stdout=stream, stderr=subprocess.STDOUT,
                             check=False)
    return {"exit_status": out.returncode, "log": str(log), "sha256": digest(log),
            "seconds": perf_counter() - started}


def package(setting, models, joint, verifiers, path):
    w, b = models[setting.recipe][0]
    second_w, second_b = models[("mixed", "layers", 5)][0]
    context_w, context_b = models[("mixed", "projected", 5)][0]
    vw, vb = verifiers.get(setting.mode, (np.array(0.), 0.))
    atomic(path, lambda stream: np.savez(stream, mask_w=w, mask_b=b, second_w=second_w,
                                        second_b=second_b, context_w=context_w, context_b=context_b,
                                        cutoff=setting.cutoff, exact_typing=int(setting.mode == "exact-typing"),
                                        verify_w=vw, verify_b=vb, **{f"joint_{k}": v for k, v in joint.items()}))


def freeze(folder, setting, models, joint, typing_record, verifiers, oof, stage, run_config, store, v1, development):
    _, _, _, schedule, *_ = stage
    model = folder / "candidate.npz"
    package(setting, models, joint, verifiers, model)
    checkpoint = digest(model)
    registry = algorithms()
    profile = opt_in(v1, registry, store, Masker(model, checkpoint, ASSET_ROOT))
    cohorts = {}
    for cohort in ("tab-test", "spia-test", *EXTERNAL):
        rows = schedule[cohort] if cohort in schedule else load(ASSET_ROOT, cohort, EXTERNAL[cohort])[0]
        _, data_hash = load(ASSET_ROOT, cohort, len(rows))
        cohorts[cohort] = {"documents": len(rows), "ordered_ids_sha256": split_hash(rows), "source_sha256": data_hash}
    manifest = {"config": run_config, "reference_gate": REFERENCE,
                "selection": {"setting": vars(setting), "claim": development["selection"],
                              "development_report_sha256": digest(folder / "development.json"),
                              "fixed_model_seed": SEEDS[0], "confirmation_seeds": SEEDS},
                "candidate": {"profile": profile, "artifact": str(model), "sha256": checkpoint},
                "typing_head": typing_record, "retention": oof, "baseline_profile": v1,
                "evaluation_cohorts": cohorts, "scorer_sha256": digest(SCORER),
                "scorer_revision": "558e09e26d6b36f5f78440074e6a233946d98bd9"}
    path = folder / "frozen-manifest.json"
    save_json(path, manifest)
    print("frozen configuration", digest(path), vars(setting), flush=True)
    return path


def stage_run():
    if shutil.disk_usage(cache).free < 5 * 1024**3 + 64 * 1024**2:
        raise RuntimeError("Less than the configured disk reserve")
    tests_folder = STATE / "test-logs"
    tests_folder.mkdir(mode=0o700, exist_ok=True)
    test_result = run_command(REGRESSION[0][1], tests_folder, "preflight_phase75")
    if test_result["exit_status"]:
        raise RuntimeError("Phase 7.5 preflight tests failed")
    with (FIT_STAGE / "lock").open("a") as fit_lock:
        fcntl.flock(fit_lock, fcntl.LOCK_EX)
        stage, fit_key, model_dir, models = train_stage()
        joint, typing_record, verifiers, oof = auxiliary(stage, fit_key, model_dir)
    _, _, source, schedule, *_, provenance = stage
    registry = algorithms()
    with Store(ASSET_ROOT / "v1-catalog", readonly=True) as store, ModelSessions() as sessions:
        profiles, _ = setup_profiles(store, registry)
        v1 = profiles["v1"]
        code = {str(p): digest(p) for p in sorted(HERE.glob("*.py"))}
        run_config = {"training_key": fit_key, "code": code, "engine": code_and_catalog(store),
                      "encoder": provenance["embeddings_sha256"], "environment": provenance["environment"],
                      "fit_grid": {"weights": WEIGHTS, "logit_cutoffs": CUTOFFS, "seeds": SEEDS},
                      "baseline_v1_catalog_only": True, "selection_partitions": ["tab-dev", "spia-dev"],
                      "test_exposure": provenance["audit"],
                      "scorer": {"hash": digest(SCORER), "published_reference": "Pilán et al. Table 8"}}
        folder = STATE / "campaigns" / fingerprint(run_config)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        manifest_path = folder / "frozen-manifest.json"
        if manifest_path.exists():
            print("resume frozen run", digest(manifest_path), flush=True)
            development = json.loads((folder / "development.json").read_bytes())
            frozen = json.loads(manifest_path.read_bytes())
            if frozen["selection"]["development_report_sha256"] != digest(folder / "development.json"):
                raise ValueError("Frozen development record changed")
        else:
            tab_dev = None
            # The C2 English development cohort uses 18 of the publisher's 126 rows.
            # Its comparison with the printed development numbers is provisional.
            if len(schedule["tab-dev"]) == len(source["dev"]):
                tab_dev = TabProtocol("dev", [r["official_id"] for r in schedule["tab-dev"]])
                tab_dev.load_weighting()
                if tab_dev.weighting is None or not tab_dev.exact_split:
                    tab_dev = None
            if (folder / "development.json").exists():
                development = json.loads((folder / "development.json").read_bytes())
                selected = development["selected"]
                setting = Setting(tuple(selected["recipe"]), selected["cutoff"], selected["mode"])
            else:
                with (FIT_STAGE / "lock").open("a") as fit_lock:
                    fcntl.flock(fit_lock, fcntl.LOCK_EX)
                    setting, development = screen(stage, fit_key, model_dir, models, joint, verifiers, tab_dev)
                save_json(folder / "development.json", development)
            manifest_path = freeze(folder, setting, models, joint, typing_record, verifiers, oof, stage,
                                   run_config, store, v1, development)
        report = {"scope": "Local offline Phase 7.5 detection research", "frozen_manifest_sha256": digest(manifest_path),
                  "training": {"preflight": provenance, "binary_checkpoints": [item[1] for item in models.values()],
                               "typing": typing_record, "oof": oof},
                  "development": development, "evaluation": {}, "tests": {"preflight": test_result}}
        run_final(stage, manifest_path, folder, store, sessions, registry, v1, report)
    # Running each recipe in a separate process isolates session startup and memory.
    report["live"] = {}
    for name in ("v1", "candidate"):
        result = folder / f"live-{name}.json"
        if not result.exists():
            report["tests"][f"live_{name}"] = run_command(
                ["-m", "live_checks", str(manifest_path), name, str(result)], folder, f"live-{name}")
        if result.exists():
            report["live"][name] = json.loads(result.read_bytes())
    for name, command in REGRESSION[1:]:
        result = folder / f"{name}-status.json"
        if not result.exists():
            save_json(result, run_command(command, folder, name))
        report["tests"][name] = json.loads(result.read_bytes())
    blockers = []
    if report["tab_publisher"]["candidate"]["gate"]["status"] != "meets_printed_targets":
        blockers.append("TAB published metric gate")
    if not development["selected_local_gates_all_seeds"]:
        blockers.append("local development gate")
    if any(v["candidate_failures"] or v["v1_failures"] for v in report["evaluation"].values()):
        blockers.append("recorded detection failure")
    if any(r["candidate"]["counts"]["DIRECT_lost"] or r["candidate"]["counts"]["DIRECT_complete_lost"]
           for r in report["evaluation"].values()):
        blockers.append("previously covered direct offset lost")
    if any(r["candidate"]["character_f1"] < r["v1"]["character_f1"] for r in report["evaluation"].values()):
        blockers.append("character F1 regression in at least one cohort")
    if not report["live"] or any(value.get("mismatches") or value.get("failures") for value in report["live"].values()):
        blockers.append("live integration mismatches or failures")
    if any(value["exit_status"] for value in report["tests"].values()):
        blockers.append("regression test failure")
    if provenance["audit"]["unresolved_leakage"]:
        blockers.append("historical case family overlap and incomplete independence evidence")
    report["decision"] = {"recommendation": "retain v1" if blockers else "candidate ready for review",
                          "blockers": blockers, "automatic_activation": False}
    save_json(folder / "aggregate.json", report)
    save_json(HERE / "aggregate.json", report)
    save_json(HERE / "frozen-manifest.json", json.loads(manifest_path.read_bytes()))
    print("complete", folder, report["decision"], flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--prepare-blind-v1"]:
        fill_baseline()
    elif sys.argv[1:]:
        raise SystemExit("Usage: python -m campaign [--prepare-blind-v1]")
    else:
        offline()
        FIT_STAGE.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (STATE / "campaign.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            stage_run()
