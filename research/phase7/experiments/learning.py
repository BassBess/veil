"""Frozen-encoder privacy heads, legal BIOES paths and span verification."""
from bisect import bisect_right
from dataclasses import dataclass
from time import perf_counter

import numpy as np

from evaluation.semantic_models import bioes_path

POLICIES = ("OUTSIDE", "DIRECT", "QUASI")
TYPES = ("PERSON", "ORGANIZATION", "LOCATION", "CODE", "DEM", "DATE_TIME", "QUANTITY", "MISC")
BIOES = ("B", "I", "E", "S")


@dataclass(frozen=True)
class Candidate:
    start: int
    end: int
    category: str | None
    confidence: float
    provenance: str
    review: bool = True
    policy: str | None = None


def project(offsets, gold):
    """Resolve intersecting gold spans deterministically before constructing BIOES targets."""
    policies = np.zeros(len(offsets), dtype=np.int64)
    typed = np.zeros_like(policies)
    owners = np.full(len(offsets), -1, dtype=np.int64)
    if not len(offsets):
        return policies, typed
    for index, (a, b, label, policy) in enumerate(sorted(
            gold, key=lambda s: (s[3] == "DIRECT", s[1] - s[0], s[0], s[1], str(s[2])))):
        # Start/end offsets of fast tokenizers can repeat for Unicode byte fallbacks.
        hits = (offsets[:, 0] < b) & (offsets[:, 1] > a)
        if policy in POLICIES:
            policies[hits] = POLICIES.index(policy)
        if label in TYPES:
            owners[hits] = index
            typed[hits] = 1 + 4 * TYPES.index(label)
    begin = 0
    while begin < len(owners):
        if owners[begin] < 0:
            begin += 1
            continue
        end = begin + 1
        while end < len(owners) and owners[end] == owners[begin]:
            end += 1
        if end - begin == 1:
            typed[begin] += 3
        else:
            typed[begin + 1:end - 1] += 1
            typed[end - 1] += 2
        begin = end
    return policies, typed


def token_features(features, context):
    values = np.asarray(features, dtype=np.float32)
    if not context or not len(values):
        return values
    previous = np.concatenate((values[:1], values[:-1]))
    following = np.concatenate((values[1:], values[-1:]))
    return np.concatenate((values, (previous + following) / 2), axis=1)


def softmax(values):
    values = np.exp(values - values.max(axis=1, keepdims=True))
    return values / values.sum(axis=1, keepdims=True)


def fit(x, y, classes, seed, keep=1., loss="ce", epochs=8):
    """Fit a small linear head with Adam. Apply sampling to whole ordinary tokens."""
    started = perf_counter()
    rng = np.random.default_rng(seed)
    original = np.bincount(y, minlength=classes)
    selected = np.flatnonzero((y > 0) | (rng.random(len(y)) < keep))
    x, y = x[selected], y[selected]
    sampled = np.bincount(y, minlength=classes)
    correction = np.log((original + .5) / (original.sum() + .5 * classes))
    correction -= np.log((sampled + .5) / (sampled.sum() + .5 * classes))
    weights = np.ones(classes, dtype=np.float32)
    if loss in {"weighted", "boundary", "asymmetric"}:
        if loss == "boundary":
            weights[1:] = np.tile([1.5, 1., 1.5, 1.5], (classes - 1) // 4)
        elif loss == "asymmetric":
            weights[1:] = 1.8
        else:
            weights = np.minimum(5, np.sqrt(sampled.max() / np.maximum(sampled, 1))).astype(np.float32)
    weights /= weights[y].mean()
    adjustment = (np.log(np.maximum(sampled, 1) / sampled.sum()).astype(np.float32)
                  if loss == "balanced-softmax" else np.zeros(classes, dtype=np.float32))
    W = np.zeros((x.shape[1], classes), dtype=np.float32)
    bias = np.zeros(classes, dtype=np.float32)
    m, v = np.zeros_like(W), np.zeros_like(W)
    mb, vb = np.zeros_like(bias), np.zeros_like(bias)
    step = 0
    for _ in range(epochs):
        if loss == "balanced-batches":
            q = np.sqrt(np.maximum(sampled, 1))
            probs = q[y] / sampled[y]
            order = rng.choice(len(y), size=len(y), replace=True, p=probs / probs.sum())
        else:
            order = rng.permutation(len(y))
        for first in range(0, len(order), 512):
            step += 1
            batch = order[first:first + 512]
            data, target = x[batch], y[batch]
            probs = softmax(data @ W + bias + adjustment)
            positions = np.arange(len(target))
            correct = probs[positions, target].copy()
            probs[positions, target] -= 1
            multiplier = weights[target]
            if loss == "focal":
                p = np.clip(correct, 1e-8, 1.)
                multiplier *= (1 - p) ** 2 - 2 * p * (1 - p) * np.log(p)
            probs *= (multiplier / len(target))[:, None]
            grad = data.T @ probs + .0003 * W
            db = probs.sum(axis=0)
            m = .9 * m + .1 * grad
            v = .999 * v + .001 * grad ** 2
            mb = .9 * mb + .1 * db
            vb = .999 * vb + .001 * db ** 2
            lr = .003 * np.sqrt(1 - .999 ** step) / (1 - .9 ** step)
            W -= lr * m / (np.sqrt(v) + 1e-8)
            bias -= lr * mb / (np.sqrt(vb) + 1e-8)
    # A balanced-softmax objective exposes a likelihood-style score. Restore the sampled prior.
    return {"W": W, "bias": bias + adjustment, "correction": correction}, {
        "tokens": len(y), "original_counts": original.tolist(), "sampled_counts": sampled.tolist(),
        "parameters": int(W.size + bias.size), "seconds": perf_counter() - started}


def scores(head, features, prior=False):
    result = features @ head["W"] + head["bias"]
    if prior:
        result += head["correction"].astype(np.float32)
    return result


def token_candidates(text, offsets, logits, threshold, kind):
    from evaluation.semantic_head import extract

    distribution = softmax(logits)
    if kind == "policy":
        return [Candidate(int(a), int(b), None, threshold, "token-policy", policy=label)
                for a, b, label in sorted(extract(text, offsets, distribution, threshold))]
    if not len(offsets):
        return []
    labels = logits.argmax(axis=1)
    labels *= distribution.max(axis=1) >= threshold
    spans = []
    i = 0
    while i < len(labels):
        if not labels[i]:
            i += 1
            continue
        label = int(labels[i] - 1)
        end = i + 1
        while end < len(labels) and labels[end] == labels[i]:
            end += 1
        add(spans, text, offsets, i, end, TYPES[label], float(distribution[i:end, label + 1].mean()),
            "category-tokens")
        i = end
    return spans


def add(output, text, offsets, i, j, category, confidence, provenance):
    start, end = int(offsets[i, 0]), int(offsets[j - 1, 1])
    value = text[start:end]
    start += len(value) - len(value.lstrip())
    end -= len(value) - len(value.rstrip())
    if start < end:
        output.append(Candidate(start, end, category, confidence, provenance))


def structured(text, offsets, logits, outside_bias=0., constrained=True):
    if not len(offsets):
        return []
    biased = logits.copy()
    biased[:, 0] += outside_bias
    distribution = softmax(biased)
    path = bioes_path(biased) if constrained else biased.argmax(axis=1)
    spans = []
    start = None
    active = None
    for i, tag in enumerate(path):
        if not tag:
            start = active = None
            continue
        label, state = divmod(tag - 1, 4)
        if state == 3:
            add(spans, text, offsets, i, i + 1, TYPES[label], float(distribution[i, tag]), "bioes")
            start = active = None
        elif state == 0:
            start, active = i, label
        elif active != label:
            start = active = None
        elif state == 2 and start is not None:
            evidence = float(np.mean([distribution[j, path[j]] for j in range(start, i + 1)]))
            add(spans, text, offsets, start, i + 1, TYPES[label], evidence, "bioes")
            start = active = None
    return spans


def boundary_pairs(text, offsets, logits, threshold, maximum=12):
    """Pair typed onset and ending marginals with bounded candidate alternatives."""
    dist = softmax(logits)
    labels = dist[:, 1:].reshape(len(dist), len(TYPES), 4)
    starts = labels[:, :, 0] + labels[:, :, 3]
    ends = labels[:, :, 2] + labels[:, :, 3]
    spans = []
    for i, category in zip(*np.where(starts >= threshold), strict=True):
        j = min(len(offsets), i + maximum)
        eligible = np.argsort(-ends[i:j, category], kind="stable")[:2] + i
        for end in eligible:
            if ends[end, category] >= threshold:
                confidence = float(np.sqrt(starts[i, category] * ends[end, category]))
                add(spans, text, offsets, i, end + 1, TYPES[category], confidence, "boundary-pair")
    return spans


def merge_candidates(*streams):
    unique = {}
    for stream in streams:
        for candidate in stream:
            key = candidate.start, candidate.end, candidate.category
            if key not in unique or unique[key].confidence < candidate.confidence:
                unique[key] = candidate
    return list(unique.values())


def select(candidates, reserved=()):
    """Choose a non-overlapping maximum-weight set with immutable baseline spans."""
    if reserved:
        prefix = sorted(reserved, key=lambda c: c.start)
        starts = [c.start for c in prefix]
        ends = np.maximum.accumulate([c.end for c in prefix])
        def free(candidate):
            preceding = bisect_right(starts, candidate.end - 1) - 1
            return preceding < 0 or ends[preceding] <= candidate.start
        candidates = [c for c in candidates if free(c)]
    ordered = sorted(candidates, key=lambda c: (c.end, c.start, str(c.category)))
    ends = [c.end for c in ordered]
    values = [0.]
    jumps = []
    for i, candidate in enumerate(ordered):
        left = bisect_right(ends, candidate.start, hi=i)
        # Per-span charge discourages fragmented alternatives with weak evidence.
        weight = (candidate.confidence - .20) * np.sqrt(candidate.end - candidate.start)
        proposed = weight + values[left]
        jumps.append(left if proposed > values[-1] else None)
        values.append(max(proposed, values[-1]))
    chosen = []
    position = len(ordered)
    while position:
        jump = jumps[position - 1]
        if jump is None:
            position -= 1
        else:
            chosen.append(ordered[position - 1])
            position = jump
    return sorted([*reserved, *chosen], key=lambda c: (c.start, c.end))


def span_features(offsets, features, candidates):
    width = features.shape[1]
    matrix = np.zeros((len(candidates), 4 * width + len(TYPES) + 3), dtype=np.float32)
    if not len(offsets):
        return matrix
    values = np.asarray(features, dtype=np.float32)
    left = np.maximum.accumulate(offsets[:, 0])
    right = np.maximum.accumulate(offsets[:, 1])
    pooled = np.concatenate((np.zeros((1, width), dtype=np.float32), np.cumsum(values, axis=0)))
    for row, c in zip(matrix, candidates, strict=True):
        first = min(len(values) - 1, int(np.searchsorted(right, c.start, side="right")))
        last = max(first + 1, int(np.searchsorted(left, c.end)))
        row[:4 * width] = np.concatenate((
            (pooled[last] - pooled[first]) / (last - first), values[first], values[last - 1],
            (values[max(0, first - 1)] + values[min(len(values) - 1, last)]) / 2))
        if c.category in TYPES:
            row[4 * width + TYPES.index(c.category)] = 1
        row[-3:] = (np.log1p(c.end - c.start), np.log1p(last - first), c.confidence)
    return matrix


def fit_joint(x, policy, tags, seed, width=48, epochs=7):
    """Share a learned contextual projection between policy and typed boundaries."""
    rng = np.random.default_rng(seed)
    started = perf_counter()
    center = x.mean(axis=0)
    scale = np.maximum(x.std(axis=0), .1)
    normal = (x - center) / scale
    classes = 4 * len(TYPES) + 1
    A = rng.normal(0., .035, (x.shape[1], width)).astype(np.float32)
    a = np.zeros(width, dtype=np.float32)
    W = rng.normal(0., .025, (width, classes + 3)).astype(np.float32)
    b = np.zeros(classes + 3, dtype=np.float32)
    params = [A, a, W, b]
    moments = [np.zeros_like(p) for p in params]
    variances = [np.zeros_like(p) for p in params]
    step = 0
    for _ in range(epochs):
        order = rng.permutation(len(tags))
        for start in range(0, len(order), 512):
            batch = order[start:start + 512]
            data = normal[batch]
            hidden = np.tanh(data @ A + a)
            logits = hidden @ W + b
            by_tag = softmax(logits[:, :classes])
            by_policy = softmax(logits[:, classes:])
            indices = np.arange(len(batch))
            by_tag[indices, tags[batch]] -= 1
            by_policy[indices, policy[batch]] -= 1
            gradient = np.concatenate((by_tag, .4 * by_policy), axis=1) / len(batch)
            dh = (gradient @ W.T) * (1 - hidden ** 2)
            grads = (data.T @ dh + .00025 * A, dh.sum(axis=0),
                     hidden.T @ gradient + .00025 * W, gradient.sum(axis=0))
            step += 1
            rate = .003 * np.sqrt(1 - .999 ** step) / (1 - .9 ** step)
            for p, m, v, g in zip(params, moments, variances, grads, strict=True):
                m[:] = .9 * m + .1 * g
                v[:] = .999 * v + .001 * g ** 2
                p -= rate * m / (np.sqrt(v) + 1e-8)
    return {"center": center, "scale": scale, "A": A, "a": a, "W": W, "bias": b}, {
        "tokens": len(tags), "parameters": sum(int(p.size) for p in params), "seconds": perf_counter() - started,
        "shared_width": width, "epochs": epochs, "loss_weights": {"typed_boundary": 1., "policy": .4}}


def joint_scores(head, x):
    logits = np.tanh(((x - head["center"]) / head["scale"]) @ head["A"] + head["a"])
    logits = logits @ head["W"] + head["bias"]
    return logits[:, :-3], logits[:, -3:]
