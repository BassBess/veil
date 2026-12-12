"""Start the campaign or verify and reuse a manifest frozen by an earlier invocation."""
import fcntl
import json
from pathlib import Path

from baseline import STATE, code_and_catalog
from campaign import HERE, stage_run
from fits import FIT_STAGE, fingerprint, save_json
from inputs import ASSET_ROOT, digest
from veil_engine.local_only import offline
from veil_engine.model_store import Store


def main():
    offline()
    FIT_STAGE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (STATE / "campaign.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        published = HERE / "frozen-manifest.json"
        if published.exists():
            manifests = [published]
        else:
            manifests = sorted((STATE / "campaigns").glob("*/frozen-manifest.json"))
        if not manifests:
            stage_run()
            return
        if len(manifests) != 1:
            raise SystemExit("Several frozen runs exist. Choose a manifest explicitly for replay.")
        manifest_path = manifests[0]
        manifest = json.loads(manifest_path.read_bytes())
        config = manifest["config"]
        for name, expected in config["code"].items():
            if digest(Path(name)) != expected:
                raise SystemExit(f"Frozen code changed: {name}")
        with Store(ASSET_ROOT / "v1-catalog", readonly=True) as store:
            if config["engine"] != code_and_catalog(store):
                raise SystemExit("Frozen engine or local catalog changed")
        model = Path(manifest["candidate"]["artifact"])
        if digest(model) != manifest["candidate"]["sha256"]:
            raise SystemExit("Frozen model changed")
        # stage_run computes the same key for active source hashes. The shipped
        # run was frozen before the test and latency entry points were written,
        # so they do not form part of the selection identity.
        folder = STATE / "campaigns" / fingerprint(config)
        evidence = folder / "aggregate.json"
        if evidence.exists():
            report = json.loads(evidence.read_bytes())
            if report["frozen_manifest_sha256"] != digest(manifest_path):
                raise SystemExit("Frozen report manifest hash mismatch")
            if not published.exists():
                save_json(published, manifest)
            if not (HERE / "aggregate.json").exists():
                save_json(HERE / "aggregate.json", report)
            print("Verified frozen completed run", digest(manifest_path), report["decision"]["recommendation"])
        else:
            # Resume a partial run using the recorded code list and candidate.
            # The harness checks all frozen inputs again before scoring.
            from campaign import run_final, REGRESSION, run_command
            from fits import load_stage
            from veil_engine.components import algorithms
            from veil_engine.runtime import ModelSessions

            stage = load_stage()
            if fingerprint(stage[-1]) != config["training_key"]:
                raise SystemExit("Frozen inputs changed")
            registry = algorithms()
            with Store(ASSET_ROOT / "v1-catalog", readonly=True) as store, ModelSessions() as sessions:
                report = {"scope": "Resumed frozen aggregate diagnostics",
                          "frozen_manifest_sha256": digest(manifest_path), "evaluation": {},
                          "development": json.loads((folder / "development.json").read_bytes()),
                          "training": {"preflight": stage[-1]}, "tests": {}, "live": {}}
                run_final(stage, manifest_path, folder, store, sessions, registry, manifest["baseline_profile"],
                          report)
            for name in ("v1", "candidate"):
                result = folder / f"live-{name}.json"
                if not result.exists():
                    report["tests"][f"live_{name}"] = run_command(
                        ["-m", "live_checks", str(manifest_path), name, str(result)], folder, f"live-{name}")
                if result.exists():
                    report["live"][name] = json.loads(result.read_bytes())
            for name, command in REGRESSION:
                result = folder / f"{name}-status.json"
                if not result.exists():
                    save_json(result, run_command(command, folder, name))
                report["tests"][name] = json.loads(result.read_bytes())
            report["decision"] = {"recommendation": "retain v1",
                                  "blockers": ["Partial run resumed for audit; no promotion requested"],
                                  "automatic_activation": False}
            save_json(folder / "aggregate.json", report)
            save_json(HERE / "aggregate.json", report)
            save_json(published, manifest)
            print("Completed frozen diagnostics", digest(manifest_path))


if __name__ == "__main__":
    main()
