"""Score the active built-in profile on the two local regression sets.

Run from the repository root with PYTHONPATH=engines/python. Use an existing
test catalog. No download, activation, document text or predictions in output.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from time import monotonic

from veil_engine.local_only import offline


def summary(values):
    tp, fp, fn = (values[name] for name in ("tp", "fp", "fn"))
    return dict(sorted(values.items()), precision=round(tp / max(tp + fp, 1), 4),
                recall=round(tp / max(tp + fn, 1), 4),
                f1=round(2 * tp / max(2 * tp + fp + fn, 1), 4))


def score(engine, row, categories):
    text = row["text"]
    hits = engine.dispatch(dict(action="detect", language=row["lang"], text=text,
                                entities=categories))["detections"]
    end = 0
    for hit in hits:
        if (not end <= hit["start"] < hit["end"] <= len(text)
                or text[hit["start"]:hit["end"]] != hit["text"]):
            raise ValueError("Invalid, overlapping or unsorted offsets")
        end = hit["end"]
    gold = {(g["start"], g["end"], g["type"]) for g in row["gold"]}
    actual = {(h["start"], h["end"], h["entity_type"]) for h in hits}
    values = Counter(cases=1, tp=len(gold & actual), fp=len(actual - gold), fn=len(gold - actual),
                     individual=sum(bool(h.get("requires_review")) for h in hits))
    for a, b, _ in gold:
        covered = sum(max(0, min(b, j) - max(a, i)) for i, j, _ in actual)
        values["full" if covered == b - a else "partial" if covered else "missed"] += 1
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path, help="test model directory containing engine.sqlite3")
    parser.add_argument("--expect", choices=("standard", "advanced"), required=True)
    parser.add_argument("--quick", action="store_true", help="one case per language to check the environment")
    args = parser.parse_args()
    offline()
    from veil_engine.catalog import SUPPORTED_ENTITIES
    from veil_engine.default_recipe import ADVANCED_RECIPE, RECIPE
    from veil_engine.model_store import Store
    from veil_engine.service import Engine

    directory = Path(__file__).resolve().parents[1] / "engines/python/evaluation"
    total, langs, ids = Counter(), {}, set()
    start = monotonic()
    with Store(args.catalog, readonly=True) as store:
        engine = Engine(store)
        try:
            profile_id = engine.profiles.active_id()
            expected = ADVANCED_RECIPE if args.expect == "advanced" else RECIPE
            if not profile_id or engine.profiles.get(profile_id).get("recipe") != expected:
                parser.error("Activate the requested built-in profile in the test catalog first.")
            for suite in ("challenge", "synthetic"):
                path = directory / f"heldout_{suite}.jsonl"
                for line in path.read_text(encoding="utf-8").splitlines():
                    row = json.loads(line)
                    language = row["lang"]
                    if args.quick and language in langs:
                        continue
                    if row["id"] in ids or engine.profiles.active_id() != profile_id:
                        raise RuntimeError("Duplicate case or changed profile")
                    ids.add(row["id"])
                    stats = score(engine, row, sorted(SUPPORTED_ENTITIES))
                    total.update(stats)
                    langs.setdefault(language, Counter()).update(stats)
            if len(ids) != (4 if args.quick else 96):
                raise RuntimeError("Unexpected case count")
        finally:
            if engine.tracer is not None:
                engine.tracer.close()
            engine.sessions.close()
    print(json.dumps(dict(profile=args.expect, quick=args.quick, seconds=round(monotonic() - start, 2),
                          total=summary(total), languages={k: summary(v) for k, v in langs.items()}), indent=2))


if __name__ == "__main__":
    main()
