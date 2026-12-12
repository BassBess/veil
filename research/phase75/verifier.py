"""Fit retention on predictions made by binary heads that did not see the family."""
from collections import Counter
import json

import numpy as np
from sklearn.linear_model import LogisticRegression

from fits import FIT_STAGE, SEEDS, atomic, fit_one, fingerprint
from mask_head import design
from phase75_profile import FEATURE_GROUPS, decode, features, head_scores

FOLDS = 3
FIXED_CUTOFF = -2


def fit_verifiers(documents, input_key, folder):
    key = fingerprint({"inputs": input_key, "folds": FOLDS, "seed": SEEDS[0], "proposal_cutoff": FIXED_CUTOFF})
    path = folder / f"verifiers-{key}.npz"
    if path.exists():
        with np.load(path, allow_pickle=False) as result:
            return {name: (result[name], float(result[f"{name}_b"])) for name in FEATURE_GROUPS}, json.loads(
                str(result["record"].item()))
    groups = sorted({d[1] for d in documents}, key=lambda group: fingerprint((SEEDS[0], group)))
    assignment = {group: i % FOLDS for i, group in enumerate(groups)}
    design_rows, targets = [], []
    fold_stats = []
    for fold in range(FOLDS):
        train = [d for d in documents if assignment[d[1]] != fold]
        held = [d for d in documents if assignment[d[1]] == fold]
        fold_key = fingerprint({"inputs": input_key, "groups": groups, "fold": fold})
        projected, _ = fit_one(train, ("mixed", "projected", 5), fold_key, FIT_STAGE / input_key)
        annotator, _ = fit_one(train, ("mixed", "layers", 5), fold_key, FIT_STAGE / input_key)
        counts = Counter()
        for _, _, text, offsets, values, gold, *_ in held:
            x = design(values)
            first, second = head_scores(x, projected), head_scores(x, annotator)
            proposals = decode(text, offsets, first, FIXED_CUTOFF)
            design_rows.append(features(text, proposals, first, second))
            for span in proposals:
                token_gold = gold[span.first:span.last]
                # Mixed or high-margin rejections supply challenging negatives.
                positive = float(token_gold.mean()) >= .80
                targets.append(int(positive))
                counts.update(positive=int(positive), negative=int(not positive),
                              hard_negative=int(not positive and first[span.first:span.last].mean() >= 0))
        fold_stats.append({"held_groups": len({d[1] for d in held}), "held_documents": len(held),
                           "train_documents": len(train), **counts})
    x, y = np.concatenate(design_rows), np.asarray(targets)
    fitted = {}
    for group, columns in FEATURE_GROUPS.items():
        classifier = LogisticRegression(C=1.0, solver="lbfgs", max_iter=400)
        classifier.fit(x[:, :columns], y)
        fitted[group] = classifier.coef_[0].astype(np.float32), float(classifier.intercept_[0])
    info = {"folds": fold_stats, "features_cumulative": FEATURE_GROUPS, "checkpoint_key": key,
            "fold_group_assignment_sha256": fingerprint(list(assignment.items())),
            "proposals": len(x), "positive_token_fraction_threshold": .80, "retention_probability": .5}
    atomic(path, lambda stream: np.savez(stream, record=np.array(json.dumps(info)),
                                         **{name: w for name, (w, _) in fitted.items()},
                                         **{f"{name}_b": b for name, (_, b) in fitted.items()}))
    return fitted, info
