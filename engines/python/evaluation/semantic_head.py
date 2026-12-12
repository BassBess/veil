"""Train token classifiers over frozen multilingual MiniLM representations."""

from time import perf_counter

import numpy as np

from evaluation.semantic_models import add_span


SEED = 71211
EPOCHS = 12
OUTSIDE_SAMPLE = 0.16
WEIGHT_DECAY = 0.001
LABELS = ("OUTSIDE", "DIRECT", "QUASI")
CLASS_WEIGHT = np.asarray([1.0, 1.0, 1.8], dtype=np.float32)


def labels_for(text, offsets, gold):
    labels = np.zeros(len(text), dtype=np.int8)
    for start, end, _, policy in gold:
        if policy == "QUASI":
            labels[start:end] = 2
    for start, end, _, policy in gold:
        if policy == "DIRECT":
            labels[start:end] = 1
    result = []
    for start, end in offsets:
        counts = np.bincount(labels[start:end], minlength=3)
        result.append(int(counts.argmax()))
    return np.asarray(result, dtype=np.int64)


def encoded(encoder, text):
    windows = list(encoder.windows(text, 160, 24))
    if not windows:
        return [], np.empty((0, 384), dtype=np.float32)
    return ([offset for positions, _ in windows for offset in positions],
            np.concatenate([vectors for _, vectors in windows]))


def train(encoder, rows, checkpoint=None):
    rng = np.random.default_rng(SEED)
    start = perf_counter()
    features, targets = [], []
    original_counts = np.zeros(3, dtype=np.int64)
    for index, row in enumerate(rows):
        offsets, vectors = encoded(encoder, row["text"])
        y = labels_for(row["text"], offsets, row["gold"])
        original_counts += np.bincount(y, minlength=3)
        keep = (y != 0) | (rng.random(len(y)) < OUTSIDE_SAMPLE)
        features.append(vectors[keep])
        targets.append(y[keep])
        if checkpoint and (index + 1) % 16 == 0:
            checkpoint(index + 1)
    x = np.concatenate(features).astype(np.float32)
    y = np.concatenate(targets)
    if set(y) != {0, 1, 2}:
        raise ValueError("Training requires all three annotated classes")
    x_mean = x.mean(axis=0)
    scale = np.maximum(x.std(axis=0), 0.1)
    x -= x_mean
    x /= scale
    bias = np.zeros(3, dtype=np.float32)
    weights = np.zeros((x.shape[1], 3), dtype=np.float32)
    first_moment = np.zeros_like(weights)
    second_moment = np.zeros_like(weights)
    step = 0
    losses = []
    for _ in range(EPOCHS):
        order = rng.permutation(len(y))
        total_loss = 0.0
        for pos in range(0, len(y), 768):
            indices = order[pos:pos + 768]
            batch, observed = x[indices], y[indices]
            probabilities = softmax(batch @ weights + bias)
            rows_index = np.arange(len(batch))
            importance = CLASS_WEIGHT[observed]
            total_loss -= float((importance * np.log(probabilities[rows_index, observed] + 1e-12)).sum())
            probabilities[rows_index, observed] -= 1
            gradient = probabilities * (importance / importance.sum())[:, None]
            update = batch.T @ gradient + WEIGHT_DECAY * weights
            step += 1
            first_moment = 0.9 * first_moment + 0.1 * update
            second_moment = 0.999 * second_moment + 0.001 * update ** 2
            correction = 0.007 * np.sqrt(1 - 0.999 ** step) / (1 - 0.9 ** step)
            weights -= correction * first_moment / (np.sqrt(second_moment) + 1e-8)
            bias -= 0.03 * gradient.sum(axis=0)
        losses.append(total_loss / len(y))
    head = {"mean": x_mean, "scale": scale, "weights": weights, "bias": bias}
    return head, {"train_documents": len(features), "seed": SEED, "epochs": EPOCHS,
                  "seconds": perf_counter() - start, "raw_class_counts": original_counts.tolist(),
                  "sampled_class_counts": np.bincount(y, minlength=3).tolist(), "losses": losses,
                  "outside_sample_probability": OUTSIDE_SAMPLE, "class_weights": CLASS_WEIGHT.tolist(),
                  "l2": WEIGHT_DECAY, "minibatch_size": 768,
                  "objective": "weighted cross-entropy + L2 on a frozen encoder"}


def softmax(logits):
    scores = np.exp(logits - logits.max(axis=1, keepdims=True))
    return scores / scores.sum(axis=1, keepdims=True)


def probabilities(encoder, head, text):
    offsets, features = encoded(encoder, text)
    standardized = (features - head["mean"]) / head["scale"]
    return offsets, softmax(standardized @ head["weights"] + head["bias"])


def extract(text, offsets, distribution, threshold):
    spans = set()
    start = end = klass = 0
    for (left, right), scores in zip(offsets, distribution, strict=True):
        best = int(scores.argmax())
        label = best if scores[best] >= threshold else 0
        if klass and (klass != label or (left > end and not text[end:left].isspace())):
            add_span(spans, text, start, end, LABELS[klass])
            klass = 0
        if label:
            if not klass:
                klass, start, end = label, left, right
            else:
                end = max(end, right)
    if klass:
        add_span(spans, text, start, end, LABELS[klass])
    return spans
