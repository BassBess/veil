"""Deterministic boundary and provenance reconciliation before final selection."""
from bisect import bisect_right
import re
from unicodedata import category as unicode_category

from veil_engine.catalog import PARENTS
from veil_engine.components import EVIDENCE_PRIORITY, ExactFusion
from veil_engine.structured import Exclusions, agrees_with_structure, normalize

NAME_PARTS = frozenset({"GIVEN_NAME", "FAMILY_NAME"})
HORIZONTAL = " \t\u00a0\u202f\u2007"


def evidence(item):
    return EVIDENCE_PRIORITY.get(item.get("evidence"), 0)


def name_part(item):
    value = item["text"]
    return (len(value) <= 64 and sum(char.isalpha() for char in value) >= 2
            and all(char.isalpha() or unicode_category(char).startswith("M") or char in "-'’" for char in value))


def merge_names(text, spans, enabled):
    if not (NAME_PARTS | {"PERSON"}).issubset(enabled):
        return spans
    names = sorted((item for item in spans if item["entity_type"] in NAME_PARTS and name_part(item)),
                   key=lambda item: (item["start"], item["end"], item["entity_type"]))
    blockers = Exclusions((item["start"], item["end"]) for item in spans if evidence(item) >= 2)
    edges = {}
    for index, (first, second) in enumerate(zip(names, names[1:])):
        gap = text[first["end"]:second["start"]]
        support = set(first.get("provenance", ())) & set(second.get("provenance", ()))
        if (first["entity_type"] != second["entity_type"] and 0 < len(gap) <= 4
                and not gap.strip(HORIZONTAL) and support
                and not blockers.overlaps({"start": first["start"], "end": second["end"]})):
            edges[index] = support

    # Resolve an alternating run only when the complete sequence is Given Family
    # pairs. A lone, isolated Family Given pair is also valid in either script.
    merges = []
    for index, support in edges.items():
        first, second = names[index:index + 2]
        if first["entity_type"] == "FAMILY_NAME" and (index - 1 in edges or index + 1 in edges):
            continue
        start, end = first["start"], second["end"]
        merges.append({
            "entity_type": "PERSON", "start": start, "end": end, "text": text[start:end],
            "confidence": min(first["confidence"], second["confidence"]), "source": "local model",
            "provenance": sorted(support), "native_labels": sorted(set(
                [*first.get("native_labels", ()), *second.get("native_labels", ())])),
            "evidence": "combined name",
        })
    return ExactFusion().fuse([*spans, *merges])


def shared_bounds(candidates):
    """Prefer an independently supported containing boundary of the same class.
    A crossing pair cannot establish coverage across its unobserved union.
    """
    by_category = {}
    for item in candidates:
        if item.get("provenance"):
            by_category.setdefault(item["entity_type"], []).append(item)
    for items in by_category.values():
        items.sort(key=lambda item: (item["start"], -item["end"]))
        for index, outer in enumerate(items):
            supporting = set(outer["provenance"])
            labels = set(outer.get("native_labels", ()))
            # A bounded sweep avoids quadratic work on dense/adversarial predictions.
            for inner in items[index + 1:index + 17]:
                if inner["start"] >= outer["end"]:
                    break
                if inner["end"] <= outer["end"] and (inner["start"] == outer["start"]
                                                    or inner["end"] == outer["end"]):
                    supporting.update(inner["provenance"])
                    labels.update(inner.get("native_labels", ()))
            if len(supporting) > len(outer["provenance"]):
                outer["provenance"] = sorted(supporting)
                outer["native_labels"] = sorted(labels)


DOCUMENT_TYPES = frozenset({"PASSPORT", "DRIVER_LICENSE", "NATIONAL_ID", "GOVERNMENT_ID"})
DOCUMENT_SHAPE = re.compile(r"(?<![\w-])[A-Z]{1,3}[0-9]{5,10}(?![\w-])", re.I | re.ASCII)


def repair_document_bounds(text, candidates):
    if not any(item.get("provenance") and item["entity_type"] in DOCUMENT_TYPES for item in candidates):
        return
    matches = list(DOCUMENT_SHAPE.finditer(normalize(text)))
    starts = [match.start() for match in matches]
    for item in candidates:
        if not item.get("provenance") or item["entity_type"] not in DOCUMENT_TYPES:
            continue
        index = bisect_right(starts, item["start"]) - 1
        if index < 0:
            continue
        start, end = matches[index].span()
        if (end == item["end"] and 1 <= item["start"] - start <= 3
                and item["text"][0].isdecimal() and len(item["text"]) >= 5
                and (start == 0 or not text[start - 1].isalnum())
                and (end == len(text) or not text[end].isalnum())):
            item.update(start=start, text=text[start:end], evidence="structured boundary")


def reconcile(text, spans, enabled):
    candidates = [dict(item) for item in ExactFusion().fuse(spans)]
    repair_document_bounds(text, candidates)
    candidates = ExactFusion().fuse(candidates)
    shared_bounds(candidates)
    return merge_names(text, candidates, enabled)


def respect_anchors(candidates, anchors, extra_phone_ranges=()):
    by_type = {}
    for anchor in anchors:
        by_type.setdefault(anchor["entity_type"], []).append((anchor["start"], anchor["end"]))
    phone_exclusions = Exclusions([
        *extra_phone_ranges, *(pair for code, ranges in by_type.items() if code != "PHONE_NUMBER" for pair in ranges),
    ])
    # Only context-marked values exclude alternative categories when their category
    # was deselected. Ordinary URL or email containment remains user-selectable.
    fields = {}
    for anchor in anchors:
        if anchor.get("evidence") == "field":
            fields.setdefault(anchor["entity_type"], []).append((anchor["start"], anchor["end"]))
    field_indexes = {code: Exclusions(ranges) for code, ranges in fields.items()}

    return [item for item in candidates if item.get("evidence") in {"field", "validated"} or item.get("source") == "custom phrase"
            or (item["entity_type"] != "PHONE_NUMBER" or not phone_exclusions.overlaps(item))
            and all(code == item["entity_type"] or code == PARENTS.get(item["entity_type"])
                    or PARENTS.get(code) == item["entity_type"]
                    or (code == "DATE_OF_BIRTH" and item["entity_type"] == "DATE_TIME")
                    or not index.contains(item) for code, index in field_indexes.items())
            and agrees_with_structure(item)]
