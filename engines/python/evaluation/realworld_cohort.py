"""Private input adapters. Exported cohort IDs contain no document text."""
from collections import Counter
from functools import lru_cache
from hashlib import sha256
import json
from zipfile import ZipFile

from realworld_metrics import GOLD_MAPS, union


def opaque(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:24]


def audit_rows(path):
    with ZipFile(path) as archive, archive.open("fixtures/all.jsonl") as f:
        for row in map(json.loads, f):
            row["id"] = "audit-" + opaque(row["id"])
            row["cluster"] = row["id"]
            row["suite"] = "fictional-" + row["suite"]
            yield row


def reference_fixtures():
    variants = {
        "en": ("Application (no. {}); repeat {}.", "Article 47120/09; ratio 082/24."),
        "fr": ("Requête n° {} ; rappel {}.", "Article 47120/09 ; version 8.2."),
        "es": ("Expediente n.º {}. Referencia {}.", "Artículo 47120/09. Fracción 18/24."),
        "ar": ("رقم القضية {} ثم {}.", "المادة ٤٧١٢٠/٠٩ والنسبة ١٨/٢٤."),
    }
    for lang, (positive, negative) in variants.items():
        value = "٤٧١٢٠\u200f/\u200f٠٩" if lang == "ar" else "47120/09"
        for label, text, targets in (
            ("repeat", "🧪 " + positive.format(value, value), (value, value)),
            ("negative", negative, ()),
            ("long", ("معلومات عامة. " if lang == "ar" else "General information. ") * 150
             + positive.format(value, value), (value, value)),
        ):
            spans = []
            end = 0
            for target in targets:
                start = text.index(target, end)
                end = start + len(target)
                spans.append({"start": start, "end": end, "type": "ID_NUMBER"})
            row_id = "authored-" + opaque(lang, label)
            yield {"id": row_id, "cluster": row_id, "suite": "fictional-reference",
                   "lang": lang, "text": text, "gold": spans}


def stress_fixture():
    value = "٠٠٨١٢/٢٦"
    text = "س " * 166_000 + "رقم القضية " + value + "."
    key = "authored-" + opaque("near-byte-limit", "ar")
    start = text.index(value)
    return {"id": key, "cluster": key, "suite": "fictional-stress", "lang": "ar", "text": text,
            "gold": [{"start": start, "end": start + len(value), "type": "ID_NUMBER"}]}


def bio(tags, offsets):
    spans = []
    for tag, (start, end) in zip(tags, offsets, strict=True):
        if tag == "O":
            continue
        marker, _, name = tag.partition("-")
        if (marker == "I" and spans and spans[-1]["type"] == name
                and spans[-1]["end"] == start - 1):
            spans[-1]["end"] = end
        elif marker in {"B", "I"} and name:
            spans.append({"type": name, "start": start, "end": end})
        else:
            raise ValueError("Unexpected MAPA BIO label")
    return spans


def mapa_development(root, prepared_path):
    """Keep translations together and exclude any source or text seen in MAPA test."""
    base = root / "MAPA"
    if (base / "SOURCE_COMMIT.txt").read_text().strip() != "bbb2a0157b760465002fd12a61af81b475cd387a":
        raise ValueError("MAPA development source revision differs")
    # V1 derives this opaque cluster by stripping the translation suffix and
    # hashing the original filename string. Reuse that method to test overlap.
    test_clusters, test_hashes = set(), set()
    with prepared_path.open() as f:
        for row in map(json.loads, f):
            if row["suite"] == "mapa-spaced":
                test_clusters.add(row["cluster"])
                test_hashes.add(opaque(row["text"]))

    aliases = GOLD_MAPS["mapa"]
    with (base / "validation.jsonl").open() as f:
        for row in map(json.loads, f):
            lang = row["language"]
            if lang not in {"en", "fr", "es"}:
                continue
            name = row["file_name"]
            parent = name.rsplit("_", 1)[0] if name.rpartition("_")[2] == lang else name
            cluster = sha256(parent.encode()).hexdigest()[:24]
            text = " ".join(row["tokens"])
            if cluster in test_clusters or opaque(text) in test_hashes:
                continue
            offsets, start = [], 0
            for token in row["tokens"]:
                if not token:
                    raise ValueError("Empty MAPA token")
                offsets.append((start, start + len(token)))
                start += len(token) + 1
            gold = bio(row["coarse_grained"], offsets)
            for g in gold:
                g["type"] = aliases[g["type"]]
            yield {"id": "mapa-dev-" + opaque(lang, name, row["sentence_number"]), "cluster": cluster,
                   "suite": "mapa-validation", "lang": lang, "text": text, "gold": gold,
                   "fine": bio(row["fine_grained"], offsets), "token_offsets": offsets}


def iahlt_inventory(path):
    duplicates = differing = 0
    native, seen = Counter(), {}
    with path.open() as f:
        for row in map(json.loads, f):
            key = opaque(row["text"])
            annotations = frozenset(tuple(item) for item in row["label"])
            native.update(item[2] for item in annotations)
            if key in seen:
                duplicates += 1
                differing += annotations != seen[key]
            else:
                seen[key] = annotations
    return {"duplicate_text_rows": duplicates, "with_different_annotations": differing,
            "native_label_mentions_before_deduplication": dict(native)}


@lru_cache(maxsize=1)
def tab_annotators(path):
    """Read native masks without exporting annotator IDs or source text."""
    result = {}
    for row in json.loads(path.read_text()):
        masks = []
        for annotation in row["annotations"].values():
            ranges = []
            for m in annotation["entity_mentions"]:
                if m["identifier_type"] not in {"DIRECT", "QUASI", "NO_MASK"}:
                    raise ValueError("TAB contains an unknown annotation decision")
                if m["identifier_type"] != "NO_MASK":
                    start, end = m["start_offset"], m["end_offset"]
                    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(row["text"]):
                        raise ValueError("TAB contains an invalid annotation offset")
                    ranges.append((start, end))
            masks.append(union(ranges))
        key = sha256(("tab|" + str(row["doc_id"])).encode()).hexdigest()[:24]
        result[key] = masks
    return result
