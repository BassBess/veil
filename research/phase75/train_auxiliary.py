"""Resume the sequential clean typing and out-of-fold retention fits."""
from pathlib import Path

from fits import fingerprint, save_json
from inputs import ASSET_ROOT
from evaluation.semantic_cohorts import load
from typing_head import clean_joint
from verifier import fit_verifiers


def auxiliary(stage, fit_key, folder):
    docs, *_, provenance = stage
    code = (Path(__file__), Path(__file__).with_name("typing_head.py"),
            Path(__file__).with_name("verifier.py"), Path(__file__).with_name("phase75_profile.py"),
            Path("research/phase7/experiments/learning.py"))
    from inputs import digest
    key = fingerprint({"training": fit_key, "code": {str(p): digest(p) for p in code}})
    training = [*load(ASSET_ROOT, "tab-train", 448)[0], *load(ASSET_ROOT, "spia-train", 72)[0]]
    projected_gold = {row["text"]: row["gold"] for row in training}
    head, record = clean_joint(docs, projected_gold, folder, key)
    verifiers, provenance = fit_verifiers(docs, key, folder)
    save_json(folder / "auxiliary.json", {"typing": record, "retention": provenance})
    return head, record, verifiers, provenance


if __name__ == "__main__":
    import fcntl
    from fits import FIT_STAGE, train_stage
    FIT_STAGE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (FIT_STAGE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stage, key, folder, _ = train_stage()
        auxiliary(stage, key, folder)
