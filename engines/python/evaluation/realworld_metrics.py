"""Offset-based scoring for exposed regression data and future locked cohorts."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from hashlib import sha256
import json

VERSION = "veil-realworld-v2.1"

NAMES = "PERSON PER PERS GIVEN_NAME FAMILY_NAME FIRST_NAME LAST_NAME SURNAME NAME"
PLACES = ("LOCATION STREET_ADDRESS POSTAL_CODE CITY COUNTRY STATE_PROVINCE COORDINATE "
          "STREET_NAME BUILDING_NUMBER SECONDARY_ADDRESS STATE REGION GPS_COORDINATES ADDRESS "
          "POSTCODE ZIP_CODE PRIVATE_ADDRESS")
ORGS = "ORGANIZATION ORGANISATION ORG"
DATES = "DATE_TIME DATE_OF_BIRTH DATE YEAR"
CODES = ("ID_NUMBER EMPLOYEE_ID CUSTOMER_ID GOVERNMENT_ID NATIONAL_ID SSN TAX_ID PASSPORT "
         "DRIVER_LICENSE LICENSE_NUMBER MEDICAL_ID MEDICAL_RECORD_NUMBER VEHICLE_ID LICENSE_PLATE "
         "PHONE_NUMBER FAX_NUMBER BANK_ACCOUNT ACCOUNT_NUMBER ACCOUNT_ID CREDIT_CARD IBAN_CODE "
         "ROUTING_NUMBER SWIFT_BIC DEVICE_ID IP_ADDRESS MAC_ADDRESS CVV CREDIT_CARD_CVV")


def mapping(**groups):
    return {alias: label for label, aliases in groups.items() for alias in aliases.split()}


# MAPA coarse PERSON includes some attributes in the corpus. This conservative
# projection maps name predictions only. Fine attributes have separate coverage.
PREDICTION_MAPS = {
    "mapa": mapping(PERSON=NAMES, ORGANIZATION=ORGS, STREET_ADDRESS=PLACES,
                    DATE_TIME=DATES, TIME="TIME", AMOUNT="AMOUNT MONEY"),
    "tab": mapping(PERSON=NAMES, ORGANIZATION=ORGS, LOCATION=PLACES,
                   DATE_TIME=DATES + " TIME", CODE=CODES, DEM="AGE GENDER",
                   QUANTITY="QUANTITY", MISC="MISC"),
    "ner": mapping(PERSON=NAMES, ORGANIZATION=ORGS,
                   LOCATION="LOCATION CITY COUNTRY STATE_PROVINCE STATE REGION"),
}
GOLD_MAPS = {
    "mapa": mapping(PERSON="PERSON", ORGANIZATION="ORGANIZATION ORGANISATION",
                    STREET_ADDRESS="STREET_ADDRESS ADDRESS", DATE_TIME="DATE_TIME DATE",
                    TIME="TIME", AMOUNT="AMOUNT"),
    "tab": mapping(PERSON="PERSON", ORGANIZATION="ORG", LOCATION="LOC", DATE_TIME="DATETIME",
                   CODE="CODE", DEM="DEM", QUANTITY="QUANTITY", MISC="MISC"),
    "ner": mapping(PERSON="PER PERS PERSON", ORGANIZATION="ORG ORGANIZATION",
                   LOCATION="LOC GPE FAC LOCATION"),
}
MAPPING_HASH = sha256(json.dumps([GOLD_MAPS, PREDICTION_MAPS], sort_keys=True).encode()).hexdigest()
DOMAINS = {"tab": "legal", "mapa": "legal", "arabic-ner": "general-ner", "multinerd-ner": "general-ner"}


def policy(suite):
    return "mapa" if suite.startswith("mapa-") else "ner" if suite.endswith("-ner") else suite


def key_spans(spans, length, label, aliases=None, *, project=False):
    result = set()
    for span in spans:
        start, end, code = span["start"], span["end"], span[label]
        if (type(start) is not int or type(end) is not int or not 0 <= start < end <= length
                or not isinstance(code, str)):
            raise ValueError("Invalid labeled offset")
        if aliases is None:
            mapped = code
        else:
            mapped = aliases.get(code.removeprefix("UNMAPPED:"), None if project else "unmapped:" + code)
        if mapped is not None:
            result.add((start, end, mapped))
    return result


def union(spans):
    ranges = []
    for start, end, *_ in sorted(spans):
        if ranges and start <= ranges[-1][1]:
            ranges[-1] = (ranges[-1][0], max(end, ranges[-1][1]))
        else:
            ranges.append((start, end))
    return ranges


def intersect(left, right):
    a = b = 0
    while a < len(left) and b < len(right):
        start, end = max(left[a][0], right[b][0]), min(left[a][1], right[b][1])
        if start < end:
            yield start, end
        if left[a][1] <= right[b][1]:
            a += 1
        else:
            b += 1


def covered_length(ranges):
    return sum(end - start for start, end in ranges)


def counts(gold, pred):
    return [len(gold & pred), len(pred - gold), len(gold - pred)]


def ratio(n, d):
    return n / d if d else None


def prf(values):
    tp, fp, fn = values
    return {"tp": tp, "fp": fp, "fn": fn, "precision": ratio(tp, tp + fp),
            "recall": ratio(tp, tp + fn), "f1": ratio(2 * tp, 2 * tp + fp + fn),
            "f2": ratio(5 * tp, 5 * tp + fp + 4 * fn)}


def char_counts(gold, pred, text=None, select=None):
    def size(ranges):
        if select is None:
            return covered_length(ranges)
        return sum(sum(map(select, text[start:end])) for start, end in ranges)

    tp = size(intersect(gold, pred))
    return [tp, size(pred) - tp, size(gold) - tp]


def offset_boundaries(text, encoding):
    """Map source code-point boundaries into byte or JavaScript UTF-16 units."""
    if encoding not in {"utf-8", "utf-16-le"}:
        raise ValueError("Unsupported offset encoding")
    result = [0]
    unit = 1 if encoding == "utf-8" else 2
    for char in text:
        result.append(result[-1] + len(char.encode(encoding)) // unit)
    return result


def mention_counts(spans, pred, pred_union, text):
    totals = Counter()
    starts = [start for start, _ in pred_union]
    exact_ranges = {(start, end) for start, end, _ in pred}
    exact_starts = sorted(a for a, _ in exact_ranges)
    exact_ends = sorted(b for _, b in exact_ranges)
    for start, end, code in spans:
        totals["mentions"] += 1
        index = max(0, bisect_right(starts, start) - 1)
        overlaps = []
        for i in range(index, len(pred_union)):
            left, right = pred_union[i]
            if left >= end:
                break
            if right > start:
                overlaps.append((max(left, start), min(right, end)))
        covered = covered_length(overlaps)
        totals["full"] += covered == end - start
        totals["exact_range"] += (start, end) in exact_ranges
        totals["exact_type"] += (start, end, code) in pred
        totals["partial"] += 0 < covered < end - start
        for name, select in (("alnum", str.isalnum), ("digits", str.isdecimal)):
            total = sum(map(select, text[start:end]))
            got = sum(sum(map(select, text[a:b])) for a, b in overlaps)
            totals[name] += total
            totals[name + "_missed"] += total - got
            totals["mentions_with_" + name] += total > 0
            totals["all_" + name] += total > 0 and got == total
            if name == "alnum":
                totals["nonalnum_only_gap"] += covered < end - start and total > 0 and got == total
        # Adjacent selections may cover a mention yet result in separate pseudonyms.
        if covered:
            totals["fragmented"] += bisect_left(exact_starts, end) - bisect_right(exact_ends, start) > 1
    return dict(totals)


def flat(spans):
    """Drop strictly contained spans. Keep distinct same-range native labels."""
    result = set()
    furthest, outer_start = -1, -1
    for start, end, code in sorted(spans, key=lambda x: (x[0], -x[1], x[2])):
        if end < furthest or (end == furthest and start > outer_start):
            continue
        if end > furthest:
            furthest, outer_start = end, start
        result.add((start, end, code))
    return result


def score(row, predictions, historical=None):
    text, suite = row["text"], row["suite"]
    benchmark = policy(suite)
    size = len(text)
    unknown = row.get("ambiguous", ())
    unknown_hits = sum(any(span["start"] < end and span["end"] > start for start, end in unknown)
                       for span in predictions) if unknown else 0
    if unknown:
        predictions = [span for span in predictions
                       if not any(start <= span["start"] < span["end"] <= end for start, end in unknown)]
    gold = key_spans(row["gold"], size, "type")
    pred = key_spans(predictions, size, "entity_type")
    gc, pc = union(gold), union(pred)
    gold_map, pred_map = GOLD_MAPS.get(benchmark, {}), PREDICTION_MAPS.get(benchmark, {})
    hg = key_spans(row["gold"], size, "type", gold_map or None)
    hp = key_spans(predictions, size, "entity_type", pred_map or None)
    projected = {x for x in hp if not x[2].startswith("unmapped:")}
    projected_gold, projected_pred = union(hg), union(projected)
    result = {
        "scores": {
            "literal_exact": counts(gold, pred),
            "corrected_exact": counts(hg, hp),
            "exact_boundary": counts({x[:2] for x in gold}, {x[:2] for x in pred}),
            "character": char_counts(gc, pc),
            "nonspace": char_counts(gc, pc, text, lambda c: not c.isspace()),
            "alnum": char_counts(gc, pc, text, str.isalnum),
            "projected_character": char_counts(projected_gold, projected_pred),
            "projected_nonspace": char_counts(projected_gold, projected_pred, text, lambda c: not c.isspace()),
            "projected_alnum": char_counts(projected_gold, projected_pred, text, str.isalnum),
            "projected_exact": counts(hg, projected),
        },
        "mentions": {"all": mention_counts(hg, hp, pc, text),
                     "literal": mention_counts(gold, pred, pc, text)},
        "documents": {"positive": int(bool(gc)), "full": int(bool(gc) and char_counts(gc, pc)[2] == 0),
                      "negative": int(not gc), "negative_with_mask": int(not gc and bool(pc))},
        "categories": {},
        "labels": {"gold": dict(Counter(k for _, _, k in gold)),
                   "predicted": dict(Counter(k for _, _, k in pred)),
                   "unmapped_prediction": dict(Counter(k for _, _, k in pred
                                                       if pred_map and k.removeprefix("UNMAPPED:") not in pred_map)),
                   "unmapped_gold": dict(Counter(k for _, _, k in gold if gold_map and k not in gold_map)),
                   "ignored_native_gold": dict(Counter(g.get("native", g["type"])
                                                       for g in row.get("other_gold", ())))},
        "errors": {},
    }
    if historical:
        for view, metrics in historical.items():
            for metric in ("strict", "boundary", "character", "nonspace", "alnum"):
                values = metrics.get(metric)
                if isinstance(values, list) and len(values) == 3:
                    result["scores"][f"v1_{view}_{metric}"] = values

    g_by, p_by = defaultdict(set), defaultdict(set)
    for entry in hg:
        g_by[entry[2]].add(entry)
    for entry in hp:
        p_by[entry[2]].add(entry)
    for label in g_by.keys() | p_by.keys():
        result["categories"][label] = {
            "exact": counts(g_by[label], p_by[label]),
            "character": char_counts(union(g_by[label]), union(p_by[label])),
        }

    types_at = defaultdict(set)
    for a, b, code in hp:
        types_at[(a, b)].add(code)
    confusion, boundary_errors = Counter(), Counter()
    for a, b, code in hg - hp:
        observed = types_at[(a, b)]
        if observed:
            confusion.update(f"{code} -> {other}" for other in observed)
        else:
            boundary_errors["boundary_overlap" if covered_length(intersect([(a, b)], pc)) else "miss"] += 1
    result["errors"] = {**boundary_errors, "same_range_class_confusion": dict(confusion)}

    if benchmark == "ner":
        result["scores"]["outermost_projected_exact"] = counts(flat(hg), projected)
    if suite == "phase5-manual":
        result["unknown"] = {"mentions": len(unknown), "intersecting_predictions": unknown_hits}
        coarse = PREDICTION_MAPS["ner"]
        gold_ner = {(start, end, coarse[code]) for start, end, code in gold if code in coarse}
        pred_ner = {(start, end, coarse[code]) for start, end, code in pred if code in coarse}
        result["scores"]["coarse_ner_exact"] = counts(gold_ner, pred_ner)
        for kind in ("DIRECT", "QUASI", "INDIRECT"):
            marked = key_spans((g for g in row["gold"] if g["identifier"] == kind), size, "type")
            hits, _, misses = char_counts(union(marked), pc)
            result["mentions"][kind] = {**mention_counts(marked, pred, pc, text),
                                        "gold_chars_covered": hits, "gold_chars_missed": misses}
    if "token_offsets" in row:
        # This compares corresponding original token indices, independent of layout.
        offsets = row["token_offsets"]
        def token_mask(ranges):
            return {i for i, (a, b) in enumerate(offsets) if covered_length(intersect([(a, b)], ranges))}
        result["scores"]["any_overlap_token_index"] = counts(token_mask(gc), token_mask(pc))
    for label in {g["type"] for g in row.get("fine", ())}:
        fine = key_spans((g for g in row["fine"] if g["type"] == label), size, "type")
        result["mentions"]["mapa_fine:" + label] = mention_counts(fine, hp, pc, text)
    if suite == "tab":
        tab_scores(row, result, hp, pc)
    return result


def tab_scores(row, result, pred, mask):
    text = row["text"]
    gold = row["gold"]
    positives = union((g["start"], g["end"]) for g in gold)
    for label in ("DIRECT", "QUASI"):
        selected = key_spans((g for g in gold if g["identifier"] == label), len(text), "type", GOLD_MAPS["tab"])
        result["mentions"][label] = mention_counts(selected, pred, mask, text)
        ranges = union(selected)
        result["mentions"][label].update(gold_chars=covered_length(ranges),
                                         covered_chars=covered_length(intersect(ranges, mask)))
        if label == "DIRECT":
            result["mentions"]["DIRECT_CODE"] = mention_counts(
                {x for x in selected if x[2] == "CODE"}, pred, mask, text)

    annotator_masks = row.get("annotator_masks")
    if annotator_masks:
        for name, required in (("majority_char_votes", len(annotator_masks) // 2 + 1),
                               ("unanimous_char_votes", len(annotator_masks))):
            result["scores"][name] = char_counts(voted_ranges(annotator_masks, required), mask)
        result["scores"]["annotator_micro_character"] = [
            sum(counts_by_annotator) for counts_by_annotator in
            zip(*(char_counts(annotator, mask) for annotator in annotator_masks), strict=True)
        ]

    # Legacy sensitivity masks compare votes on identical annotated ranges.
    votes = defaultdict(int)
    for item in gold:
        bounds = item["start"], item["end"]
        votes[bounds] = max(votes[bounds], item["votes"])
    for name, required in (("majority_ranges", row["annotators"] // 2 + 1),
                           ("unanimous_ranges", row["annotators"])):
        result["scores"][name] = char_counts(union(k for k, n in votes.items() if n >= required), mask)
    no = union((g["start"], g["end"]) for g in row["no_mask"])
    result["no_mask"] = {
        "annotated": covered_length(no),
        "masked": covered_length(intersect(no, mask)),
        "uncontested": covered_length(no) - covered_length(intersect(no, positives)),
        "uncontested_masked": covered_length(intersect(no, mask))
        - covered_length(intersect(union(intersect(no, positives)), mask)),
    }
    groups = defaultdict(Counter)
    for group in row["entity_groups"]:
        label = "DIRECT" if any(g["identifier"] == "DIRECT" for g in group) else "QUASI"
        groups[label]["total"] += 1
        groups[label]["full"] += char_counts(union((g["start"], g["end"]) for g in group), mask)[2] == 0
    result["custom_tab_groups"] = dict(groups)


def voted_ranges(masks, required):
    endpoints = Counter()
    for mask in masks:
        for start, end in mask:
            endpoints[start] += 1
            endpoints[end] -= 1
    active, previous = 0, 0
    passing = []
    for offset, delta in sorted(endpoints.items()):
        if offset > previous and active >= required:
            passing.append((previous, offset))
        active += delta
        previous = offset
    return union(passing)
