"""Read pinned numeric model parameters without executable deserialization."""
from dataclasses import dataclass
from hashlib import sha256
import json
from math import exp, isfinite

from veil_engine.components import EngineError

MAX_ARTIFACT_BYTES = 64 * 1024


@dataclass(frozen=True)
class LinearModel:
    weights: tuple[float, ...]
    intercept: float
    threshold: float

    def score(self, features):
        logit = self.intercept + sum(weight * value for weight, value in zip(self.weights, features, strict=True))
        return 1 / (1 + exp(-max(-40, min(40, logit))))


def load_linear(path, digest, kind, features):
    def finite_number(value):
        return type(value) in (float, int) and -100 < value < 100 and isfinite(value)

    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_ARTIFACT_BYTES + 1)
        if len(data) > MAX_ARTIFACT_BYTES or sha256(data).hexdigest() != digest:
            raise ValueError
        payload = json.loads(data)
        if (not isinstance(payload, dict)
                or set(payload) != {"schema", "kind", "features", "weights", "intercept", "threshold"}
                or type(payload["schema"]) is not int or payload["schema"] != 1
                or payload["kind"] != kind or payload["features"] != list(features)
                or not isinstance(payload["weights"], list) or len(payload["weights"]) != len(features)
                or not all(map(finite_number, payload["weights"]))
                or not finite_number(payload["intercept"])
                or not finite_number(payload["threshold"]) or not 0 < payload["threshold"] < 1):
            raise ValueError
    except (OSError, UnicodeError, ValueError, RecursionError):
        raise EngineError("The selected local classifier artifact is missing or invalid.") from None
    return LinearModel(tuple(payload["weights"]), payload["intercept"], payload["threshold"])
