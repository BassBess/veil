"""Validate inherited inputs and preserve TAB annotator and SPIA family identities."""
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import re
import unicodedata

import numpy as np

from c3_reference import cache, frozen, read_inputs, root
from evaluation.semantic_cohorts import check_span, digest, load
from evaluation.semantic_models import ASSETS, verify_assets
from prepare import feature_path
from tokenizers import Tokenizer

ASSET_ROOT = root / "assets"
C3 = cache / "veil-74c3/31a758941b2a92c7"
C3_REPORT = Path(__file__).with_name("reports") / "veil-74c3-jnyto2v4.json"
SEEDS = (7302026, 7302027, 7302028)
# Case registration numbers in the heading link parallel ECHR judgments or decisions.
APPLICATION_HEADER = re.compile(
    r"\bapplications?\s+(?:nos?\.?\s*)?((?:\d{1,6}/\d{2,4})(?:\s*(?:,|and)\s*\d{1,6}/\d{2,4})*)", re.I)
CASE_ID = re.compile(r"\b\d{1,6}/\d{2,4}\b")


def hashed(value):
    return sha256(value.encode()).hexdigest()


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def tab_source(split):
    path = ASSET_ROOT / "tab-pinned" / f"echr_{split}.json"
    result = {}
    for row in json.loads(path.read_bytes()):
        identity, text = row["doc_id"], row["text"]
        if identity in result or row["dataset_type"] != split or not row["annotations"]:
            raise ValueError(f"Invalid TAB {split} identity or layers")
        entity_ids = set()
        for layer in row["annotations"].values():
            current_ids = set()
            for mention in layer["entity_mentions"]:
                start, end = mention["start_offset"], mention["end_offset"]
                check_span(text, start, end)
                if (text[start:end] != mention["span_text"] or
                        mention["identifier_type"] not in {"DIRECT", "QUASI", "NO_MASK"}):
                    raise ValueError("Invalid original TAB annotation")
                current_ids.add(mention["entity_id"])
            if current_ids & entity_ids:
                raise ValueError("TAB entity IDs overlap between annotation layers")
            entity_ids.update(current_ids)
        result[identity] = row
    return result


def layers(row):
    return [[(m["start_offset"], m["end_offset"]) for m in layer["entity_mentions"]
             if m["identifier_type"] in {"DIRECT", "QUASI"}]
            for layer in row["annotations"].values()]


class Families:
    def __init__(self):
        self.parents = {}

    def find(self, item):
        self.parents.setdefault(item, item)
        while self.parents[item] != item:
            item = self.parents[item]
        return item

    def link(self, left, right):
        self.parents[self.find(left)] = self.find(right)


def spia_families():
    family = Families()
    identities = set()
    for line in (ASSET_ROOT / "spia/entity_panorama_151.jsonl").read_text().splitlines():
        row = json.loads(line)
        metadata = row["metadata"]
        identity, provenance = metadata["data_id"], metadata["provenance"]
        if identity in identities:
            raise ValueError("Duplicate SPIA source ID")
        identities.add(identity)
        if any(row["text"][m["start_offset"]:m["end_offset"]] != m["span_text"]
               for m in row["entities"] if m["identifier_type"] != "NO_MASK"):
            continue
        family.link(("row", identity), ("family", provenance["content_type"], provenance["content_pair_index"]))
        family.link(("row", identity), ("profile", hashed(json.dumps(provenance["profile"], sort_keys=True))))
    return {identity: family.find(("row", identity)) for kind, identity, *_ in family.parents if kind == "row"}


def tab_families(items):
    families = Families()
    seen = Counter()
    for identity, row in items.items():
        families.find(("row", identity))
        for match in APPLICATION_HEADER.finditer(row["text"][:2500]):
            for number in CASE_ID.findall(match[1]):
                seen[identity] += 1
                families.link(("row", identity), ("application", number))
        families.link(("row", identity), ("text", hashed(normalized(row["text"]))))
    return {identity: families.find(("row", identity)) for identity in items}, len(seen)


def split_hash(rows):
    return hashed(json.dumps([r.get("official_id", hashed(r["text"])) for r in rows], ensure_ascii=True))


def historical_check(inputs):
    report = json.loads(C3_REPORT.read_bytes())
    cfg = report["config"]
    cfg["stages"] = {int(k): v for k, v in cfg["stages"].items()}
    if (cfg["split"] != frozen or cfg["inputs"] != inputs or
            hashed(json.dumps(cfg, sort_keys=True))[:16] != C3.name):
        raise ValueError("C3 input or configuration fingerprint mismatch")
    records = {}
    for row in report["runs"]:
        name = "{tab}-{kind}-{arm}-{seed}.npz".format(**row)
        with np.load(C3 / name, allow_pickle=False) as checkpoint:
            if (json.loads(checkpoint["record_json"].item()) != row or
                    not all(np.isfinite(checkpoint[k]).all() for k in checkpoint if k != "record_json")):
                raise ValueError("C3 checkpoint metadata or coefficients invalid")
        records[name] = digest(C3 / name)
    if len(records) != 48 or set(records) != {p.name for p in C3.glob("*.npz")}:
        raise ValueError("Incomplete C3 checkpoint set")
    return records


def audit(train, dev):
    source = {name: tab_source(name) for name in ("train", "dev", "test")}
    all_tab = {}
    for rows in source.values():
        if set(all_tab) & set(rows):
            raise ValueError("TAB official split IDs overlap")
        all_tab.update(rows)
    tgroup, registered = tab_families(all_tab)
    sgroup = spia_families()
    scheduled = {**{name: [r for r, _, _ in cohort] for name, cohort in dev.items()},
                 "tab-train": train[0], "spia-train": train[1]}
    for name, limit in (("tab-train", 512), ("spia-train", 92),
                        ("tab-test", 127), ("spia-test", None), ("challenge", 16)):
        rows, _ = load(ASSET_ROOT, name, limit)
        if name.endswith("train"):
            scheduled[name.replace("train", "reserved" if name.startswith("tab-") else "quarantine")] = (
                rows[len(scheduled[name]):])
        else:
            scheduled[name] = rows
    official_test = {r["official_id"] for r in scheduled["tab-test"]}
    if len(scheduled["tab-test"]) != 127 or official_test != source["test"].keys():
        raise ValueError("Incomplete or duplicated official TAB test")
    original, exact, identity, grouped = {}, {}, {}, {}
    for name, rows in scheduled.items():
        original[name], exact[name], identity[name], grouped[name] = set(), set(), set(), set()
        for row in rows:
            value = row["text"]
            original[name].add(hashed(value))
            exact[name].add(hashed(normalized(value)))
            if name.startswith("tab-"):
                split = "train" if name == "tab-reserved" else name.split("-")[1]
                key = row["official_id"]
                if value != source[split][key]["text"]:
                    raise ValueError("TAB scheduled text differs from the source ID")
                identity[name].add(key)
                grouped[name].add(tgroup[key])
            if name.startswith("spia-"):
                key = row["official_id"]
                identity[name].add(key)
                grouped[name].add(sgroup[key])
    cross = {}
    for a, b in combinations(scheduled, 2):
        values = {"same_id": len(identity[a] & identity[b]),
                  "exact_text": len(original[a] & original[b]),
                  "normalized_text": len(exact[a] & exact[b]),
                  "linked_families": len(grouped[a] & grouped[b])}
        if any(values.values()):
            cross[f"{a}/{b}"] = values
    # Some editions of the same court case have independent annotation records.
    # Keep reproducibility of earlier fits and disqualify promotion if they cross a split.
    contamination = [k for k, v in cross.items() if any(v.values())
                     and k != "spia-train/spia-quarantine"]
    historical_reserve_accounts = ("C2 separated reserve, C3 used only tab_pool, "
                                   "earlier deterministic TAB loaders capped at 192 or fewer")
    summary = {"cohorts": {k: {"documents": len(r), "ordered_ids_sha256": split_hash(r),
                               "distinct_normalized_texts": len(exact[k]), "families": len(grouped[k])}
                          for k, r in scheduled.items()},
               "official_tab_split_sizes": {k: len(r) for k, r in source.items()},
               "tab_case_header_ids_resolved": registered,
               "cross_split_overlap": cross, "unresolved_leakage": contamination,
               "spia_quarantine_rows_linked_to_training": sum(
                   sgroup[r["official_id"]] in grouped["spia-train"] for r in scheduled["spia-quarantine"]),
               "reserve_history": historical_reserve_accounts,
               "earlier_tab_test_count": 32, "earlier_spia_test_count": 24,
               "earlier_challenge_count": 16, "tab_test_exact_ids_verified": official_test == source["test"].keys()}
    return source, scheduled, tgroup, sgroup, summary


def training_data(train, source, tgroup, sgroup):
    tokenizer_path = verify_assets(ASSET_ROOT / "minilm", ASSETS["minilm"]) / "tokenizer.json"
    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    special = tokenizer.encode("", add_special_tokens=True)
    if len(special.ids) != 2 or special.offsets != [(0, 0), (0, 0)]:
        raise ValueError("Unexpected MiniLM special tokens")
    tokens = Counter()
    documents = []
    from mask_head import checked, votes

    for domain, rows in zip(("tab", "spia"), train, strict=True):
        for row in rows:
            identity, text = row["official_id"], row["text"]
            group = (tgroup if domain == "tab" else sgroup)[identity]
            annotation = layers(source["train"][identity]) if domain == "tab" else [row["gold"]]
            with np.load(feature_path(cache, text), allow_pickle=False) as arrays:
                off, x = arrays["offsets"], arrays["features"]
            expected = [(a, b) for a, b in tokenizer.encode(text, add_special_tokens=False).offsets
                        if 0 <= a < b <= len(text)]
            if (off.dtype != np.int32 or x.dtype != np.float16 or x.shape != (len(off), 384) or
                    not np.isfinite(x).all() or not np.array_equal(off, expected)):
                raise ValueError("Training embedding does not align with the complete pinned tokenizer output")
            checked(off, len(text))
            projected = votes(off, len(text), [row["gold"]]).astype(np.float32)
            per_layer = votes(off, len(text), annotation).astype(np.float32)
            tokens.update({domain: len(off), "annotations": len(annotation),
                           "empty_mask_layers": sum(not layer for layer in annotation),
                           "disputed_tokens": int(((per_layer > 0) & (per_layer < 1)).sum()),
                           "tokens_different_from_projected": int((projected != per_layer).sum()),
                           "unicode_documents": int(not text.isascii())})
            documents.append((domain, group, text, off, x, projected, per_layer, len(annotation)))
    return documents, dict(tokens)


def verified_input():
    train, dev, _, fingerprint = read_inputs()
    return train, dev, fingerprint, historical_check(fingerprint)
