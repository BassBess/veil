"""Run a single local request using the frozen Phase 7.5 profile and read-only catalog."""
import argparse
import json
from pathlib import Path
import sys

from evaluation.phase7 import setup_profiles
from inputs import ASSET_ROOT
from phase75_profile import Masker, opt_in
from veil_engine.components import EngineError, algorithms
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.pipeline import run_detection
from veil_engine.runtime import ModelSessions
from veil_engine.service import Engine, MAX_REQUEST


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    offline()
    try:
        manifest = json.loads(args.manifest.read_bytes())
        candidate = manifest["candidate"]
        raw = sys.stdin.buffer.readline(MAX_REQUEST + 1)
        if len(raw) > MAX_REQUEST:
            raise ValueError("Request too large")
        request = json.loads(raw)
        registry = algorithms()
        masker = Masker(candidate["artifact"], candidate["sha256"], ASSET_ROOT)
        with Store(ASSET_ROOT / "v1-catalog", readonly=True) as store, ModelSessions() as sessions:
            profiles, _ = setup_profiles(store, registry)
            if manifest["baseline_profile"] != profiles["v1"]:
                raise EngineError("The local model catalog differs from the frozen Default recipe.")
            profile = opt_in(profiles["v1"], registry, store, masker)
            if profile != candidate["profile"]:
                raise EngineError("The experimental profile differs from its manifest.")
            engine = Engine(store, sessions, registry=registry)
            result = run_detection(request["text"], request.get("entities"), request.get("language", "en"),
                                   request.get("rules"), request.get("options"), profile=profile,
                                   store=engine.store, sessions=engine.sessions, registry=engine.registry)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except EngineError as exc:
        print(json.dumps({"error": exc.code, "message": str(exc)}), file=sys.stderr)
        raise SystemExit(1) from None
    except (KeyError, TypeError, ValueError, OSError):
        print("Invalid manifest or request", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
