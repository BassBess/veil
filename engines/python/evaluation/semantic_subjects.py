"""Local fictional PANORAMA subject coverage and closed-world linkage proxy."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re

from evaluation.phase7 import run_one, setup_profiles, write_report
from evaluation.realworld_metrics import union
from evaluation.semantic_cohorts import digest, load
from veil_engine.components import algorithms
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions


DIRECT_TAGS = {"NAME", "IDENTIFICATION_NUMBER", "EMAIL_ADDRESS", "DRIVER_LICENSE_NUMBER",
               "PHONE_NUMBER", "PASSPORT_NUMBER"}
CERTAINTY = 3
LINK_DISTANCE = 160


def observations(text, subjects):
    """Only exact, bounded keywords may act as evidence; never resolve an ambiguous owner."""
    owners = defaultdict(set)
    for subject in subjects:
        for pii in subject["PIIs"]:
            if pii["certainty"] < CERTAINTY:
                continue
            value = pii["keyword"].strip()
            if len(value) >= 2:
                owners[pii["tag"], value.casefold()].add(subject["id"])
    result = []
    for (tag, value), candidates in owners.items():
        if len(candidates) != 1:
            continue
        subject = next(iter(candidates))
        for match in re.finditer(r"(?<!\w)" + re.escape(value) + r"(?!\w)", text, re.I):
            result.append((match.start(), match.end(), tag, subject))
    return result


def covered(start, end, mask):
    return any(a <= start and end <= b for a, b in mask)


def outcome(evidence, mask):
    all_subjects = {subject for *_, subject in evidence}
    exposed_subjects = set()
    indirect = defaultdict(set)
    totals = Counter(subjects=len(all_subjects))
    for start, end, tag, subject in evidence:
        direct = tag in DIRECT_TAGS
        totals["direct_occurrences" if direct else "quasi_occurrences"] += 1
        if covered(start, end, mask):
            totals["covered_direct" if direct else "covered_quasi"] += 1
        else:
            exposed_subjects.add(subject)
            if not direct:
                indirect[subject].add(tag)
    totals["fully_covered_subjects"] = len(all_subjects - exposed_subjects)
    totals["subjects_with_multiple_visible_quasi_types"] = sum(len(tags) >= 2 for tags in indirect.values())
    return totals


def association(evidence, anchors):
    """Score local proximity against publisher subject labels, without merging identities."""
    names = [(start, end, subject) for start, end, tag, subject in evidence if tag == "NAME"
             and covered(start, end, anchors)]
    totals = Counter()
    for start, end, tag, owner in evidence:
        if tag in DIRECT_TAGS:
            continue
        totals["known_quasi_occurrences"] += 1
        distances = sorted((max(start - b, a - end, 0), subject) for a, b, subject in names)
        if not distances or distances[0][0] > LINK_DISTANCE:
            continue
        distance = distances[0][0]
        nearest = {subject for d, subject in distances if d == distance}
        if len(nearest) == 1:
            correct = owner in nearest
            totals["correct_links" if correct else "wrong_links"] += 1
    return totals


def oracle_mask(evidence):
    """Per-subject minimum source characters for masking all direct and all but one quasi type."""
    by_subject = defaultdict(list)
    for start, end, tag, subject in evidence:
        by_subject[subject].append((start, end, tag))
    selected = []
    for mentions in by_subject.values():
        direct = [(start, end) for start, end, tag in mentions if tag in DIRECT_TAGS]
        quasi = {tag for _, _, tag in mentions if tag not in DIRECT_TAGS}
        choices = [union((a, b) for a, b, tag in mentions if tag != keep) for keep in sorted(quasi)]
        selected.extend(min(choices, key=lambda mask: sum(b - a for a, b in mask)) if choices else direct)
    return union(selected)


def main(args):
    offline()
    rows, fingerprint = load(args.assets, "spia-test")
    subjects_file = args.assets / "spia" / "spia_panorama_151.jsonl"
    with subjects_file.open(encoding="utf-8") as stream:
        annotated = {item["metadata"]["data_id"]: item for item in map(json.loads, stream)}
    policy_totals = defaultdict(Counter)
    associations = Counter()
    errors = Counter()
    with Store(args.catalog) as store, ModelSessions() as sessions:
        registry = algorithms()
        profiles, _ = setup_profiles(store, registry)
        for row in rows:
            item = annotated[row["official_id"]]
            if row["text"] != item["text"]:
                raise ValueError("SPIA subject and span text disagree")
            evidence = observations(row["text"], item["subjects"])
            hits, _, _, _, error = run_one(row, profiles["v1"], store, sessions, registry)
            errors[error or "complete"] += 1
            displayed = union((h["start"], h["end"]) for h in hits)
            quick = union((h["start"], h["end"]) for h in hits if not h.get("requires_review"))
            associations.update(association(evidence, displayed))
            policies = (("unmasked", []), ("v1-displayed", displayed), ("v1-quick", quick),
                        ("oracle-all-visible", union(evidence)), ("oracle-limit-visible-quasi", oracle_mask(evidence)))
            for name, mask in policies:
                policy_totals[name].update(outcome(evidence, mask))
                policy_totals[name]["masked_characters"] += sum(b - a for a, b in mask)
    write_report(args.output, {
        "status": "complete", "cohort": "SPIA PANORAMA family-grouped holdout",
        "documents": len(rows), "dataset_sha256": fingerprint, "subject_data_sha256": digest(subjects_file),
        "method": "exact publisher keywords at certainty >=3 with unique owner per document",
        "association": associations, "association_max_character_distance": LINK_DISTANCE,
        "policy_metrics": policy_totals, "engine_status": errors,
        "limitation": "visible evidence proxy; oracle optimization uses gold, minimizes per subject independently, "
                      "and cannot estimate protection against latent inference",
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args())
