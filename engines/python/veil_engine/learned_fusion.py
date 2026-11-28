"""Optional logistic ranking of conflicting labels on verified source ranges."""
from bisect import bisect_left, bisect_right
from collections import Counter
from pathlib import Path

from veil_engine.catalog import PARENTS
from veil_engine.linear import load_linear
from veil_engine.reconciliation import NAME_PARTS, TaxonomyFusion, evidence

FEATURES = ("length", "words", "digits", "letters", "numeric_only", "model_votes", "same_range_conflicts",
            "other_overlaps", "context", "boundary_repair", "recognizer", "name", "location", "identifier",
            "street_address", "organization", "subtype")
ARTIFACT = Path(__file__).with_name("fusion-v1.json")
DIGEST = "f13b768921b8c7c1166f90390765057bee2f8fad7f4c4ed82bb6c0a59e021e2e"


def fusion_examples(spans, *, exact_only=False):
    candidates = TaxonomyFusion().fuse(spans)
    starts = sorted(item["start"] for item in candidates)
    ends = sorted(item["end"] for item in candidates)
    exact = Counter((item["start"], item["end"]) for item in candidates)
    for item in candidates:
        start, end = item["start"], item["end"]
        boundary = exact[start, end] - 1
        neighbors = bisect_left(starts, end) - bisect_right(ends, start) - 1
        if (neighbors <= 0 or exact_only and boundary == 0
                or evidence(item) >= 4 or item.get("source") == "custom phrase"):
            yield item, None
            continue
        value = item["text"][:128]
        code = item["entity_type"]
        parent = PARENTS.get(code)
        kind = item.get("evidence")
        digits = sum(char.isdecimal() for char in value)
        letters = sum(char.isalpha() for char in value)
        yield item, (
            len(value) / 128, min(8, len(value.split())) / 8, digits / len(value), letters / len(value),
            float(value.isdecimal()), min(4, len(item.get("provenance", ()))) / 4,
            min(4, boundary) / 4, min(8, neighbors - boundary) / 8,
            float(kind == "context"), float(kind in {"combined name", "structured boundary"}),
            float(item.get("source") in {"recognizer", "context rule", "phone recognizer", "structured rule"}),
            float(code in NAME_PARTS or code == "PERSON"), float(parent == "LOCATION" or code == "LOCATION"),
            float(parent == "ID_NUMBER" or code == "ID_NUMBER"), float(code == "STREET_ADDRESS"),
            float(code == "ORGANIZATION"), float(parent is not None),
        )


class LearnedFusion:
    def __init__(self, path=ARTIFACT, digest=None):
        self.path = path
        self.digest = DIGEST if digest is None else digest

    def ensure_available(self):
        return load_linear(self.path, self.digest, "fusion", FEATURES)

    def fuse(self, spans):
        model = self.ensure_available()
        return [{**item, "fusion_score": model.score(features)} if features is not None else item
                for item, features in fusion_examples(spans, exact_only=True)]
