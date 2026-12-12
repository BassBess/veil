"""Re-fit the historical joint architecture on a metadata-screened 224-document TAB prefix."""
from time import perf_counter

import numpy as np

from fits import atomic, fingerprint
from inputs import SEEDS, digest
from learning import fit_joint, project


def clean_joint(docs, projected_gold, folder, input_key):
    key = fingerprint({"inputs": input_key, "seed": SEEDS[0], "tab": 224, "spia_draws": 20998,
                       "method": "C3 joint architecture on family-screened prefix"})
    path = folder / f"typing-{key}.npz"
    if path.exists():
        with np.load(path, allow_pickle=False) as values:
            return {k: values[k] for k in values.files}, {"sha256": digest(path), "checkpoint": str(path)}
    tab = [d for d in docs if d[0] == "tab"][:224]
    spia = [d for d in docs if d[0] == "spia"]
    rng = np.random.default_rng(SEEDS[0])
    started = perf_counter()
    total = sum(len(d[3]) for d in [*tab, *spia])
    tab_tokens = sum(len(d[3]) for d in tab)
    spia_draws = 20998
    sample = np.r_[rng.choice(tab_tokens, total - spia_draws, replace=False),
                   tab_tokens + rng.choice(total - tab_tokens, spia_draws, replace=True)]
    rng.shuffle(sample)
    destinations = np.argsort(sample)
    source = sample[destinations]
    values = np.empty((len(sample), 384), dtype=np.float32)
    policy = np.empty(len(sample), dtype=np.int64)
    tags = np.empty_like(policy)
    start = 0
    for _, _, text, offsets, x, *_ in [*tab, *spia]:
        end = start + len(offsets)
        a, b = np.searchsorted(source, [start, end])
        local, dest = source[a:b] - start, destinations[a:b]
        p, t = project(offsets, projected_gold[text])
        values[dest], policy[dest], tags[dest] = x[local], p[local], t[local]
        start = end
    print("fit family-screened joint typing head", total, flush=True)
    head, record = fit_joint(values, policy, tags, SEEDS[0])
    atomic(path, lambda stream: np.savez(stream, **head))
    return head, {**record, "tab_documents": len(tab), "spia_documents": len(spia), "spia_draws": spia_draws,
                  "seconds": perf_counter() - started, "sha256": digest(path), "checkpoint": str(path)}
