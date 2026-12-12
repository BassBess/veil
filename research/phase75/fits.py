"""Sequential, deterministic binary fits on verified cached representations."""
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from time import perf_counter

import numpy as np
from sklearn.linear_model import SGDClassifier

from inputs import C3_REPORT, SEEDS, audit, cache, digest, training_data, verified_input
from mask_head import design

WEIGHTS = (1, 5, 10)
CUTOFFS = (-2, -1, 0, 1, 2)
FIT_STAGE = cache / "phase75" / "fits"


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def atomic(path, save):
    if shutil.disk_usage(cache).free < 5 * 1024**3 + 64 * 1024**2:
        raise RuntimeError("Disk floor reached (5 GiB plus checkpoint margin)")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            save(handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def save_json(path, value):
    atomic(path, lambda handle: handle.write((json.dumps(value, sort_keys=True, indent=2, allow_nan=False)
                                               + "\n").encode()))


def environment():
    return {"python": sys.version, "executable": digest(Path(sys.executable).resolve()),
            "runtime_libraries": os.environ.get("LD_LIBRARY_PATH", ""),
            "threads": {key: os.getenv(key) for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS",
                                                        "RAYON_NUM_THREADS", "MKL_NUM_THREADS")},
            "packages": {key: version(key) for key in
                         ("numpy", "scipy", "scikit-learn", "onnx", "onnxruntime",
                          "tokenizers", "spacy", "en-core-web-sm", "presidio-analyzer")}}


def read_model(path, key):
    with np.load(path, allow_pickle=False) as values:
        record = json.loads(values["record"].item())
        coef, intercept = values["coef"], float(values["intercept"])
        if (record["checkpoint_key"] != key or coef.shape != (768,) or
                not np.isfinite(coef).all() or not np.isfinite(intercept)):
            raise ValueError("Invalid binary head round trip")
        return (coef, intercept), record


def fit_one(docs, recipe, input_key, folder, seed=SEEDS[0]):
    domain, target, weight = recipe
    docs = [d for d in docs if domain == "mixed" or d[0] == domain]
    key = fingerprint({"inputs": input_key, "recipe": recipe, "seed": seed, "epochs": 5})
    path = folder / f"{key}.npz"
    if path.exists():
        model, record = read_model(path, key)
        return model, {**record, "sha256": digest(path), "filename": str(path)}
    print("fit", domain, target, weight, seed, len(docs), flush=True)
    start = perf_counter()
    rng = np.random.default_rng(seed)
    clf = SGDClassifier(loss="log_loss", alpha=1e-5, average=True, random_state=seed,
                        learning_rate="constant", eta0=0.05, shuffle=False)
    mean_layers = np.mean([d[7] for d in docs]) if target == "layers" else 1.0
    for _ in range(5):
        for i in rng.permutation(len(docs)):
            _, _, _, _, x, p, a, count = docs[i]
            probabilities = a if target == "layers" else p
            scale = count / mean_layers if target == "layers" else 1.0
            pos, neg = np.flatnonzero(probabilities > 0), np.flatnonzero(probabilities < 1)
            idx = np.r_[pos, neg]
            y = np.r_[np.ones(len(pos), dtype=np.int32), np.zeros(len(neg), dtype=np.int32)]
            w = np.r_[weight * probabilities[pos], 1 - probabilities[neg]]
            take = rng.permutation(len(idx))
            features = design(x)
            clf.partial_fit(features[idx[take]], y[take], classes=np.array([0, 1]),
                            sample_weight=(w[take] * scale).astype(features.dtype))
    record = {"checkpoint_key": key, "recipe": recipe, "seed": seed, "documents": len(docs),
              "tokens_per_epoch": sum(len(d[3]) for d in docs), "mean_layer_count_scale": float(mean_layers),
              "seconds": perf_counter() - start}
    atomic(path, lambda stream: np.savez(stream, coef=clf.coef_[0], intercept=clf.intercept_[0],
                                        record=np.array(json.dumps(record, sort_keys=True))))
    model, record = read_model(path, key)
    return model, {**record, "sha256": digest(path), "filename": str(path)}


def load_stage():
    train, dev, embedding_hash, historical = verified_input()
    src, schedule, tgroup, sgroup, audits = audit(train, dev)
    protected = {tgroup[row["official_id"]] for cohort in ("tab-dev", "tab-test")
                 for row in schedule[cohort]}
    excluded = [i for i, row in enumerate(train[0]) if tgroup[row["official_id"]] in protected]
    audits["tab_training_families_excluded"] = len(excluded)
    audits["c3_224_training_rows_linking_dev_or_test"] = sum(i < 224 for i in excluded)
    audits["c3_448_training_rows_linking_dev_or_test"] = len(excluded)
    eligible = [[r for r in train[0] if tgroup[r["official_id"]] not in protected], train[1]]
    docs, token_stats = training_data(eligible, src, tgroup, sgroup)
    hashes = {split: digest(Path("research/phase7/assets/tab-pinned") / f"echr_{split}.json")
              for split in ("train", "dev", "test")}
    provenance = {"code": {str(p): digest(p) for p in (Path(__file__), Path(__file__).with_name("inputs.py"),
                                                       Path(__file__).with_name("mask_head.py"),
                                                       Path(__file__).with_name("c3_reference.py"))},
                  "environment": environment(), "c3_checkpoints": historical,
                  "c3_reference_report": digest(C3_REPORT), "embeddings_sha256": embedding_hash,
                  "raw_tab": hashes, "audit": audits, "tokens": token_stats}
    return docs, dev, src, schedule, tgroup, sgroup, provenance


def recipes():
    return [(domain, target, w) for domain, target in
            (("tab", "projected"), ("mixed", "projected"), ("mixed", "layers")) for w in WEIGHTS]


def train_stage():
    print("validate split, checkpoints, annotator layers and source offsets", flush=True)
    stage = load_stage()
    docs, *_, provenance = stage
    key = fingerprint(provenance)
    folder = FIT_STAGE / key
    save_json(folder / "preflight.json", provenance)
    print("verified", len(docs), "documents", provenance["tokens"], provenance["audit"]["cross_split_overlap"],
          flush=True)
    models = {recipe: fit_one(docs, recipe, key, folder) for recipe in recipes()}
    save_json(folder / "complete.json", [record for _, record in models.values()])
    return stage, key, folder, models


if __name__ == "__main__":
    import fcntl

    FIT_STAGE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (FIT_STAGE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        train_stage()
