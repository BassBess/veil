"""Load public research cohorts with their own annotation policies."""

from collections import Counter, defaultdict
from hashlib import file_digest, md5, sha256
import json
from pathlib import Path, PurePosixPath
import re
from zipfile import ZipFile

from evaluation.phase7_meddocan import PUBLISHER_MD5
from evaluation.realworld_metrics import GOLD_MAPS, PREDICTION_MAPS


SEED = "veil-phase7-semantic-20261211"
SCHEDULE = {"tab-train": 192, "tab-dev": 32, "tab-test": 127,
            "meddocan": 125, "redactionbench": 200, "sitr": 96,
            "spia-train": 96, "spia-dev": 24, "spia-test": 31, "challenge": 16,
            "rat-en1": 32, "rat-en2": 32, "rat-en3": 32,
            "mapa-en": 2, "mapa-fr": 2, "mapa-es": 2}
TAB_PREDICTION_TYPES = {**PREDICTION_MAPS["tab"], "ADDRESS": "LOCATION",
                        "EMAIL_ADDRESS": "CODE", "URL": "CODE", "SECRET": "CODE"}


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def choose(rows, cohort, count=None):
    order = sorted(rows, key=lambda pair: sha256(f"{SEED}|{cohort}|{pair[0]}".encode()).digest())
    return [row for _, row in order[:SCHEDULE[cohort] if count is None else count]]


def check_span(text, start, end):
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        raise ValueError("Annotation is outside the source code-point boundaries")


def tab_rows(path, cohort, count):
    rows = []
    for item in json.loads(path.read_bytes()):
        text = item["text"]
        annotators = []
        no_mask = set()
        for annotation in item["annotations"].values():
            labels = set()
            for mention in annotation["entity_mentions"]:
                policy = mention["identifier_type"]
                if policy == "NO_MASK":
                    start, end = mention["start_offset"], mention["end_offset"]
                    check_span(text, start, end)
                    no_mask.add((start, end))
                    continue
                if policy not in {"DIRECT", "QUASI"}:
                    raise ValueError("Unknown TAB masking policy")
                start, end = mention["start_offset"], mention["end_offset"]
                check_span(text, start, end)
                if text[start:end] != mention["span_text"]:
                    raise ValueError("TAB annotation does not match source")
                label = GOLD_MAPS["tab"][mention["entity_type"]]
                labels.add((start, end, label, policy))
            annotators.append(labels)
        if not annotators:
            raise ValueError("TAB document has no annotators")
        votes = Counter(label for labels in annotators for label in labels)
        gold = {label for label, votes_for in votes.items() if 2 * votes_for >= len(annotators)}
        rows.append((item["doc_id"], {"text": text, "language": "en", "gold": gold,
                                     "annotators": annotators, "official_id": item["doc_id"], "no_mask": no_mask}))
    return choose(rows, cohort, count)


def redaction_rows(path, count):
    if digest(path) != "0656c4cd644cf323751b61f49c4587934ea5c0e1df0f8aa9a71eefe31138610f":
        raise ValueError("RedactionBench file differs from its pinned publisher checksum")
    rows = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            item = json.loads(line)
            text = item["text"]
            if (item["offset_unit"] != "unicode_codepoint" or item["annotation_status"] != "complete"
                    or sha256(text.encode()).hexdigest() != item["text_sha256"]):
                raise ValueError("Unverified RedactionBench document")
            gold = set()
            for entity in item["entities"]:
                policy = entity["policy_class"]
                if policy not in {"mandatory", "contextual", "benign"}:
                    raise ValueError("Unknown RedactionBench policy")
                if policy == "benign":
                    continue
                for span in entity["content_spans"]:
                    start, end = span["start"], span["end"]
                    check_span(text, start, end)
                    gold.add((start, end, None, policy))
            rows.append((item["document_id"], {"text": text, "language": "en", "gold": gold}))
    return choose(rows, "redactionbench", count)


def meddocan_rows(path, count):
    with path.open("rb") as stream:
        if file_digest(stream, lambda: md5(usedforsecurity=False)).hexdigest() != PUBLISHER_MD5:
            raise ValueError("MEDDOCAN archive differs from the official publisher checksum")
    rows = []
    with ZipFile(path) as archive:
        names = set(archive.namelist())
        for name in names:
            if not (name.endswith(".ann") and name[:-4] + ".txt" in names
                    and "test" in map(str.lower, PurePosixPath(name).parts)):
                continue
            text = archive.read(name[:-4] + ".txt").decode("utf-8")
            gold = set()
            for line in archive.read(name).decode("utf-8").splitlines():
                if not line.startswith("T"):
                    continue
                annotation = line.split("\t", 2)[1]
                label, fragments = annotation.split(" ", 1)
                for fragment in fragments.split(";"):
                    start, end = map(int, fragment.split())
                    check_span(text, start, end)
                    gold.add((start, end, None, label))
            rows.append((name, {"text": text, "language": "es", "gold": gold}))
    return choose(rows, "meddocan", count)


def sitr_rows(path, count):
    rows = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            item = json.loads(line)
            text = item["text"]
            gold = set()
            for span in item["entities"]:
                start, end = span["start"], span["end"]
                check_span(text, start, end)
                if text[start:end] != span["text"]:
                    raise ValueError("Sitr annotation does not match source")
                gold.add((start, end, None, span["label"]))
            rows.append((sha256(text.encode()).hexdigest(), {"text": text, "language": "ar", "gold": gold}))
    return choose(rows, "sitr", count)


def spia_rows(path, cohort, count):
    rows = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            item = json.loads(line)
            text = item["text"]
            gold = set()
            aligned = True
            for mention in item["entities"]:
                policy = mention["identifier_type"]
                if policy == "NO_MASK":
                    continue
                if policy not in {"DIRECT", "QUASI"}:
                    raise ValueError("Unknown SPIA masking policy")
                start, end = mention["start_offset"], mention["end_offset"]
                check_span(text, start, end)
                if text[start:end] != mention["span_text"]:
                    aligned = False
                gold.add((start, end, GOLD_MAPS["tab"][mention["entity_type"]], policy))
            provenance = item["metadata"]["provenance"]
            family = provenance["content_type"], provenance["content_pair_index"]
            profile = sha256(json.dumps(provenance["profile"], sort_keys=True).encode()).hexdigest()
            if aligned:
                rows.append((item["metadata"]["data_id"], family, profile,
                             {"text": text, "language": "en", "gold": gold,
                              "official_id": item["metadata"]["data_id"]}))
    if len({row["text"] for *_, row in rows}) != len(rows):
        raise ValueError("SPIA exact duplicate would contaminate document splits")
    by_profile = defaultdict(set)
    for _, family, profile, _ in rows:
        by_profile[profile].add(family)
    neighbors = defaultdict(set)
    for families in by_profile.values():
        for family in families:
            neighbors[family].update(families)
    partitions = {}
    training_components = []
    for family in sorted(neighbors):
        if family in partitions:
            continue
        component = set()
        pending = [family]
        while pending:
            linked = pending.pop()
            if linked not in component:
                component.add(linked)
                pending.extend(neighbors[linked] - component)
        key = str(min(component))
        bucket = int.from_bytes(sha256(f"{SEED}|spia-family|{key}".encode()).digest()[:4], "big") % 100
        partition = "spia-train" if bucket < 65 else "spia-dev" if bucket < 80 else "spia-test"
        partitions.update({linked: partition for linked in component})
        if partition == "spia-train":
            reserve_key = sha256(f"{SEED}|spia-calibration-reserve|{key}".encode()).digest()
            training_components.append((reserve_key, component))
    size_by_family = Counter(family for _, family, _, _ in rows)
    calibration_size = sum(size_by_family[family] for family in partitions if partitions[family] == "spia-dev")
    for _, component in sorted(training_components, key=lambda item: item[0]):
        if calibration_size >= SCHEDULE["spia-dev"]:
            break
        partitions.update({family: "spia-dev" for family in component})
        calibration_size += sum(size_by_family[family] for family in component)
    selected = [(key, row) for key, family, _, row in rows if partitions[family] == cohort]
    return choose(selected, cohort, len(selected) if count is None else count)


def challenge_rows(path, count):
    rows = []
    for item in json.loads(path.read_bytes()):
        chunks = []
        pos = size = 0
        gold = set()
        for match in re.finditer(r"\[\[([A-Z_]+):(.+?)\]\]", item["text"]):
            prefix, value = item["text"][pos:match.start()], match[2]
            start = size + len(prefix)
            end = start + len(value)
            policy = "INDIRECT" if match[1] == "QUASI" else "DIRECT"
            label = "INDIRECT_IDENTIFIER" if policy == "INDIRECT" else match[1]
            gold.add((start, end, label, policy))
            chunks.extend((prefix, value))
            pos, size = match.end(), end
        chunks.append(item["text"][pos:])
        rows.append((item["id"], {"text": "".join(chunks), "language": item["language"], "gold": gold}))
    return choose(rows, "challenge", count)


def rat_rows(path, cohort, count):
    rows = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            item = json.loads(line)
            text = item["text"]
            gold = set()
            declared = 0
            for key, policy in (("direct_identifiers", "DIRECT"), ("indirect_identifiers", "QUASI")):
                for value in item[key].values():
                    needle = value.strip()
                    if not needle:
                        continue
                    declared += 1
                    for match in re.finditer(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", text, re.I):
                        gold.add((match.start(), match.end(), None, policy))
            rows.append((item["id"], {"text": text, "language": "en", "gold": gold,
                                      "declared_profile_fields": declared}))
    return choose(rows, cohort, count)


def mapa_rows(path, cohort, count):
    language = cohort[5:]
    families = defaultdict(list)
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            item = json.loads(line)
            if item["language"] == language:
                families[item["file_name"]].append(item)
    rows = []
    for key, items in families.items():
        chunks, gold = [], set()
        offset = 0
        for item in sorted(items, key=lambda item: item["sentence_number"]):
            sentence = item["sentence"]
            for mention in item["entities"]:
                start, end = mention["start"], mention["end"]
                check_span(sentence, start, end)
                label = mention["label"]
                gold.add((offset + start, offset + end, label, label))
            chunks.append(sentence)
            offset += len(sentence) + 1
        rows.append((key, {"text": "\n".join(chunks), "language": language, "gold": gold}))
    return choose(rows, cohort, count)


def load(assets, cohort, count=None):
    if cohort.startswith("tab-"):
        path = assets / "tab-pinned" / f"echr_{cohort[4:]}.json"
        rows = tab_rows(path, cohort, count)
    elif cohort == "redactionbench":
        path = assets / "redactionbench" / "documents.ndjson"
        rows = redaction_rows(path, count)
    elif cohort == "meddocan":
        path = assets.parent / "phase7-meddocan.zip"
        rows = meddocan_rows(path, count)
    elif cohort == "sitr":
        path = assets / "sitr" / "test.jsonl"
        rows = sitr_rows(path, count)
    elif cohort.startswith("spia-"):
        path = assets / "spia" / "entity_panorama_151.jsonl"
        rows = spia_rows(path, cohort, count)
    elif cohort == "challenge":
        path = Path(__file__).with_name("semantic_challenge.json")
        rows = challenge_rows(path, count)
    elif cohort.startswith("rat-"):
        path = assets / "rat" / f"{cohort[4:]}.jsonl"
        rows = rat_rows(path, cohort, count)
    elif cohort.startswith("mapa-"):
        path = assets / "mapa" / "mapa.jsonl"
        rows = mapa_rows(path, cohort, count)
    else:
        raise ValueError("Unknown research cohort")
    return rows, digest(path)
