"""Deterministic boundary and provenance reconciliation before final selection."""
from bisect import bisect_left, bisect_right
import re
from unicodedata import category as unicode_category, normalize as unicode_normalize

from veil_engine.catalog import PARENTS
from veil_engine.components import EVIDENCE_PRIORITY, ExactFusion, signal_priority
from veil_engine.document_references import REFERENCE_SOURCE
from veil_engine.phones import has_phone_boundary, phone_shape
from veil_engine.structured import OBFUSCATED_EMAIL_SOURCE, Exclusions, agrees_with_structure, normalize

NAME_PARTS = frozenset({"GIVEN_NAME", "FAMILY_NAME"})
ADDRESS_PARTS = frozenset({"STREET_NAME", "BUILDING_NUMBER", "SECONDARY_ADDRESS"})
ADDRESS_CATEGORIES = ADDRESS_PARTS | {"STREET_ADDRESS", "POSTAL_CODE"}
HORIZONTAL = " \t\u00a0\u202f\u2007"
NAME_TOKEN = re.compile(r"[^\W\d_](?:[^\W\d_]|[\u0300-\u036f\u064b-\u065f\u0670]|[-'’](?=[^\W\d_]))*")
ACRONYM_INTRO = re.compile(r"[ \t]{0,4}\([ \t]{0,2}([A-Z]{3,8})[ \t]{0,2}\)")
ACRONYM = re.compile(r"(?<![\w-])[A-Z]{3,8}(?![\w-])")
ARABIC_LETTERS = r"\u0620-\u063f\u0641-\u064a\u066e-\u06d3\u06fa-\u06ff\u0750-\u077f\u0870-\u08ff"
ARABIC_CONTEXT = re.compile(rf"[{ARABIC_LETTERS}][{ARABIC_LETTERS}\u064b-\u065f\u0670 \t]*")
LATIN_LETTER = re.compile(r"[a-z]", re.I)


def evidence(item):
    return EVIDENCE_PRIORITY.get(item.get("evidence"), 0)


def name_part(item):
    value = item["text"]
    words = value.split()
    return (len(value) <= 64 and 1 <= len(words) <= (3 if item["entity_type"] == "FAMILY_NAME" else 1)
            and sum(char.isalpha() for char in value) >= 2
            and all(char in HORIZONTAL or char.isalpha() or unicode_category(char).startswith("M")
                    or char in "-'’" for char in value))


def compatible_parent(code):
    parent = PARENTS.get(code)
    if parent == "PERSON" and code not in NAME_PARTS:
        return None
    return parent


def attach_support(item, others):
    models = sorted({model for span in (item, *others) for model in span.get("provenance", ())})
    labels = sorted({label for span in (item, *others) for label in span.get("native_labels", ())})
    return {**item, **({"provenance": models} if models else {}),
            **({"native_labels": labels} if labels else {})}


class TaxonomyFusion:
    """Resolve parent/child agreement on exact source ranges."""
    def fuse(self, spans):
        by_bounds = {}
        for item in ExactFusion().fuse(spans):
            by_bounds.setdefault((item["start"], item["end"]), {})[item["entity_type"]] = item
        for group in by_bounds.values():
            children_by_parent = {}
            for code, item in group.items():
                parent_code = compatible_parent(code)
                if parent_code in group:
                    children_by_parent.setdefault(parent_code, []).append(item)
            for parent_code, children in children_by_parent.items():
                parent = group[parent_code]
                child = max(children, key=signal_priority)
                combined = attach_support(child, [parent])
                # One distinct, model-supported subtype can refine its parent.
                # A structured parent or competing sibling needs stronger evidence.
                if (len(children) == 1 and evidence(parent) < 4 and child.get("provenance")
                        and parent.get("provenance") and len(combined.get("provenance", ())) >= 2
                        and (parent_code != "PERSON" or evidence(child) >= 3
                             or len(child["provenance"]) >= 2 and name_part(child))
                        and parent.get("source") != "custom phrase"):
                    group[child["entity_type"]] = combined
                    del group[parent_code]
                else:
                    group[parent_code] = attach_support(parent, [child])
        return [item for group in by_bounds.values() for item in group.values()]


def merge_names(text, spans, enabled):
    if not (NAME_PARTS | {"PERSON"}).issubset(enabled):
        return spans
    return ExactFusion().fuse([*spans, *paired_name_spans(text, spans)])


def paired_name_spans(text, spans):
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
            "confidence": first["confidence"], "source": "local model",
            "provenance": sorted(support), "native_labels": sorted(set(
                [*first.get("native_labels", ()), *second.get("native_labels", ())])),
            "evidence": "combined name",
        })
    return merges


def corroborated_full_names(text, candidates, parts):
    """Use hidden subtypes as boundary evidence without emitting subtype hits."""
    observed = {}
    for item in candidates:
        if item["entity_type"] == "PERSON" and item.get("provenance"):
            for edge in (item["start"], item["end"]):
                observed.setdefault(edge, []).append(item)

    paired = paired_name_spans(text, [*candidates, *parts])
    supported = set()
    for item in paired:
        start, end = item["start"], item["end"]
        if any(start <= hit["start"] < hit["end"] <= end
               and set(hit["provenance"]) - set(item["provenance"])
               for edge in (start, end) for hit in observed.get(edge, ())):
            supported.add(unicode_normalize("NFC", item["text"]).casefold())

    return [item for item in paired if unicode_normalize("NFC", item["text"]).casefold() in supported]


def recover_arabic_names(text, candidates, parts, detect):
    """Rescan bounded Arabic passages when mixed context hid a supported name."""
    if not parts or not LATIN_LETTER.search(text):
        return []
    parts = sorted((item for item in parts if item.get("provenance")),
                   key=lambda item: item["start"])
    starts = [item["start"] for item in parts]
    people = Exclusions((hit["start"], hit["end"]) for hit in candidates
                        if hit["entity_type"] == "PERSON")
    recovered = []
    scans = 0
    for match in ARABIC_CONTEXT.finditer(text):
        start, end = match.span()
        if not 12 <= end - start <= 512 or len(match[0].split()) < 4:
            continue
        support = [item for item in parts[bisect_left(starts, start):bisect_left(starts, end)]
                   if item["end"] <= end and not people.overlaps(item)]
        if not support:
            continue
        for hit in detect(match[0]):
            candidate = {**hit, "start": start + hit["start"], "end": start + hit["end"]}
            if len(hit["text"].split()) < 2 or people.overlaps(candidate):
                continue
            evidence = [
                item for item in support
                if candidate["start"] <= item["start"] < item["end"] <= candidate["end"]
                and (candidate["start"] == item["start"] or candidate["end"] == item["end"])
                and set(item["provenance"]) - set(hit["provenance"])
            ]
            if evidence:
                recovered.append(attach_support(candidate, evidence))
        scans += 1
        if scans == 6:
            break
    return recovered


def shared_bounds(candidates):
    """Prefer an independently supported containing boundary of the same class.
    A crossing pair cannot establish coverage across its unobserved union.
    """
    by_category = {}
    for item in candidates:
        if item.get("provenance") or item.get("evidence") == "context":
            by_category.setdefault(item["entity_type"], []).append(item)
    for code, items in by_category.items():
        if code == "STREET_ADDRESS":
            items = [*items, *(span for part in ADDRESS_PARTS for span in by_category.get(part, ()))]
        items.sort(key=lambda item: (item["start"], -item["end"]))
        for index, outer in enumerate(items):
            if outer["entity_type"] != code:
                continue
            original = outer.get("provenance", ())
            supporting = set(original)
            labels = set(outer.get("native_labels", ()))
            # A bounded sweep avoids quadratic work on dense/adversarial predictions.
            for inner in items[index + 1:index + 17]:
                if inner["start"] >= outer["end"]:
                    break
                if inner["end"] <= outer["end"] and (inner["start"] == outer["start"]
                                                    or inner["end"] == outer["end"]):
                    supporting.update(inner.get("provenance", ()))
                    labels.update(inner.get("native_labels", ()))
            if len(supporting) > len(original):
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
    candidates = merge_names(text, candidates, enabled)
    shared_bounds(candidates)
    if "ORGANIZATION" in enabled:
        candidates = complete_organization_acronyms(text, candidates)
    return complete_repeated_names(text, candidates) if "PERSON" in enabled else candidates


def complete_organization_acronyms(text, candidates):
    definitions = {}
    for item in candidates:
        if item["entity_type"] != "ORGANIZATION" or len(item.get("provenance", ())) < 2:
            continue
        end = item["end"]
        declared = ACRONYM_INTRO.match(text, end)
        if declared and len(item["text"]) <= 128:
            initials = "".join(word[0].upper() for word in NAME_TOKEN.findall(item["text"]))
            if initials == declared[1]:
                name = unicode_normalize("NFC", item["text"]).casefold()
                expansions = definitions.setdefault(declared[1], {})
                expansions[name] = min(expansions.get(name, declared.start(1)), declared.start(1))
    if not definitions:
        return candidates
    occupied = Exclusions((item["start"], item["end"]) for item in candidates)
    appended = []
    for hit in ACRONYM.finditer(text):
        known = definitions.get(hit[0], {})
        item = {"start": hit.start(), "end": hit.end()}
        if len(known) == 1 and hit.start() >= next(iter(known.values())) and not occupied.overlaps(item):
            appended.append({**item, "entity_type": "ORGANIZATION", "text": hit[0], "confidence": .75,
                             "source": "document acronym", "evidence": "context"})
    return [*candidates, *appended]


def complete_repeated_names(text, candidates):
    names = set()
    widths = {}
    complete = set()
    fragments = []
    anchors = Exclusions((item["start"], item["end"]) for item in candidates
                         if evidence(item) >= 4 or item.get("source") == "custom phrase")

    def normalized(value):
        return unicode_normalize("NFC", value).casefold().replace("’", "'")

    for item in candidates:
        code = item["entity_type"]
        if code != "PERSON" and code not in NAME_PARTS:
            continue
        start, end = item["start"], item["end"]
        parts = tuple(normalized(match[0]) for match in NAME_TOKEN.finditer(item["text"][:129]))
        if code != "PERSON" or len(parts) < 2:
            fragments.append((start, end))
            continue
        complete.add((start, end))
        if (2 <= len(parts) <= 6 and len(item["text"]) <= 128
                and all(NAME_TOKEN.fullmatch(word) for word in item["text"].split())
                and (len(item.get("provenance", ())) >= 2 or item.get("evidence") == "combined name")):
            names.add(parts)
            widths.setdefault(parts[0], set()).add(len(parts))
    if not names or not fragments:
        return candidates

    fragments.sort()
    fragment_starts = [start for start, _ in fragments]
    earliest_end = len(text) + 1
    fragment_min_ends = []
    for _, end in reversed(fragments):
        earliest_end = min(end, earliest_end)
        fragment_min_ends.append(earliest_end)
    fragment_min_ends.reverse()
    source_words = list(NAME_TOKEN.finditer(text))
    values = [normalized(match[0]) for match in source_words]
    additions = []
    for index, word in enumerate(source_words):
        for width in sorted(widths.get(values[index], ())):
            last = index + width - 1
            if last >= len(source_words) or tuple(values[index:last + 1]) not in names:
                continue
            start, end = word.start(), source_words[last].end()
            item = {"start": start, "end": end}
            nearest = bisect_left(fragment_starts, start)
            if ((start, end) in complete or nearest == len(fragments) or fragment_min_ends[nearest] > end
                    or anchors.overlaps(item)
                    or any(text[source_words[i].end():source_words[i + 1].start()].strip(HORIZONTAL)
                           for i in range(index, last))):
                continue
            additions.append({**item, "entity_type": "PERSON", "text": text[start:end], "confidence": .75,
                              "source": "document name consistency", "evidence": "context"})
    return [*candidates, *additions]


def _serial_character(char):
    return char.isdecimal() or "a" <= char.lower() <= "z"


def respect_anchors(candidates, anchors, extra_phone_ranges=(), normalized="", technical=None, memory_values=None):
    by_type = {}
    for anchor in anchors:
        by_type.setdefault(anchor["entity_type"], []).append((anchor["start"], anchor["end"]))
    phone_exclusions = Exclusions([*extra_phone_ranges,
        *(pair for code, ranges in by_type.items() if code != "PHONE_NUMBER" for pair in ranges)])
    numeric_exclusions = Exclusions(extra_phone_ranges)
    # Only context-marked values exclude alternative categories when their category
    # was deselected. Ordinary URL or email containment remains user-selectable.
    fields = {}
    for anchor in anchors:
        if anchor.get("evidence") == "field":
            fields.setdefault(anchor["entity_type"], []).append((anchor["start"], anchor["end"]))
    field_indexes = {code: Exclusions(ranges) for code, ranges in fields.items()}
    references = Exclusions((item["start"], item["end"]) for item in anchors
                            if item.get("source") == REFERENCE_SOURCE)
    obfuscated = Exclusions((item["start"], item["end"]) for item in anchors
                            if item.get("source") == OBFUSCATED_EMAIL_SOURCE)

    # Keep the generic date available when birth dates are deselected. When
    # both are requested, the validated field is more specific on this span.
    births = {(i["start"], i["end"]) for i in candidates
              if i["entity_type"] == "DATE_OF_BIRTH" and i.get("evidence") == "field"}

    def accepted(item):
        code = item["entity_type"]
        if item.get("evidence") == "field" or item.get("source") == "custom phrase":
            return True
        if code == "DATE_TIME" and (item["start"], item["end"]) in births:
            return False
        if code == "EMAIL_ADDRESS" and item.get("source") != OBFUSCATED_EMAIL_SOURCE and obfuscated.contains(item):
            return False
        if technical is not None and technical.contains(item):
            return False
        if code == "NATIONAL_ID" and (numeric_exclusions.contains(item)
                                      or len(item["text"].strip()) < 2
                                      or not any(char.isalnum() for char in item["text"])):
            return False
        if code == "PHONE_NUMBER":
            start, end = item["start"], item["end"]
            if phone_exclusions.overlaps(item) or not phone_shape(normalize(item["text"])):
                return False
            if normalized and not has_phone_boundary(normalized, start, end):
                return False
        if item.get("evidence") == "validated":
            return True
        # A subword model can label the middle of a serial or a batch
        # number. Do not discard short standalone values or explicit fields.
        if normalized and code in {"POSTAL_CODE", "STREET_ADDRESS"}:
            start, end = item["start"], item["end"]
            value = normalized[start:end]
            if len(value) <= 10 and value.isalnum():
                if start and value[0].isdecimal() and _serial_character(normalized[start - 1]):
                    return False
                if end < len(normalized) and value[-1].isdecimal() and _serial_character(normalized[end]):
                    return False
        if memory_values is not None and code in ADDRESS_CATEGORIES and memory_values.contains(item):
            return False
        if references.contains(item):
            return False
        return (all(field == code or field == compatible_parent(code) or compatible_parent(field) == code
                    or (field == "DATE_OF_BIRTH" and code == "DATE_TIME")
                    or not index.contains(item) for field, index in field_indexes.items())
                and agrees_with_structure(item))

    return [item for item in candidates if accepted(item)]
