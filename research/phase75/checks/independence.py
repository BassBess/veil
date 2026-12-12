"""Run the stricter metadata and near-duplicate audit without changing the frozen fit."""
from collections import Counter, defaultdict
import json
from hashlib import blake2b
from itertools import combinations
import re

from evaluation.semantic_cohorts import load
from fits import save_json
from inputs import ASSET_ROOT, Families, CASE_ID, hashed, normalized, tab_source
from baseline import STATE

APPLICATION = re.compile(
    r"\bapplications?\s*\(?\s*(?:nos?\.?\s*)?("
    r"(?:\d{1,6}/\d{2,4})(?:\s*(?:,|and)\s*\d{1,6}/\d{2,4})*)", re.I)
WORD = re.compile(r"\w+")
CAPACITY = 128
THRESHOLD = .80


def sketch(text):
    words = WORD.findall(normalized(text))
    return set(sorted({blake2b(" ".join(words[i:i+5]).encode(), digest_size=8).digest()
                       for i in range(len(words) - 4)})[:CAPACITY])


def main():
    source = {key: tab_source(key) for key in ("train", "dev", "test")}
    rows = {identity: r for values in source.values() for identity, r in values.items()}
    rounded, applicants, header_coverage = Families(), defaultdict(set), Counter()
    for identity, row in rows.items():
        rounded.find(("row", identity))
        registration = {n for hit in APPLICATION.finditer(row["text"][:2500]) for n in CASE_ID.findall(hit[1])}
        header_coverage[row["dataset_type"]] += int(bool(registration))
        for number in registration:
            rounded.link(("row", identity), ("application", number))
        applicant = normalized(row["meta"]["applicant"])
        if len(applicant) >= 5:
            applicants[hashed(applicant)].add(identity)
    sketches = {identity: sketch(r["text"]) for identity, r in rows.items()}
    owners = defaultdict(list)
    for identity, keys in sketches.items():
        for key in keys:
            owners[key].append(identity)
    pairs = Counter(pair for documents in owners.values() if len(documents) <= 32
                    for pair in combinations(sorted(documents), 2))
    near = set()
    for (left, right), match in pairs.items():
        if match < 20:
            continue
        first, second = sketches[left], sketches[right]
        sample = set(sorted(first | second)[:CAPACITY])
        estimated = len(sample & first & second) / len(sample)
        if estimated >= THRESHOLD:
            near.add((left, right))
            rounded.link(("row", left), ("row", right))
    def ids(values):
        return {r["official_id"] for r in values}
    scheduled = load(ASSET_ROOT, "tab-train", 512)[0]
    subsets = {"prior_pool": ids(scheduled[:448]), "reserve": ids(scheduled[448:]),
               "selection": ids(load(ASSET_ROOT, "tab-dev", 18)[0]),
               "official_test": set(source["test"])}
    from fits import FIT_STAGE
    for desktop in FIT_STAGE.glob("*/preflight.json"):
        pre = json.loads(desktop.read_bytes())
        removed = pre["audit"].get("tab_training_families_excluded")
        if removed:
            from inputs import tab_families
            original, _ = tab_families(rows)
            protected = {original[key] for key in subsets["selection"] | subsets["official_test"]}
            subsets["frozen_fit"] = {key for key in subsets["prior_pool"] if original[key] not in protected}
            if len(subsets["prior_pool"] - subsets["frozen_fit"]) != removed:
                raise ValueError("Frozen partition cannot be reconstructed")
            break
    groups = {name: {rounded.find(("row", key)) for key in ids} for name, ids in subsets.items()}
    output = {}
    for first, second in combinations(subsets, 2):
        if first == "prior_pool" and second == "frozen_fit":
            continue
        a, b = subsets[first], subsets[second]
        common = groups[first] & groups[second]
        output[f"{first}/{second}"] = {
            "linked_application_or_near_duplicate_families": len(common),
            "first_rows_linked": sum(rounded.find(("row", k)) in common for k in a),
            "second_rows_linked": sum(rounded.find(("row", k)) in common for k in b),
            "near_duplicate_pairs": sum((l in a and r in b) or (l in b and r in a) for l, r in near),
            "applicant_field_collision_buckets": sum(bool(k & a) and bool(k & b) for k in applicants.values()),
        }
    result = {"heading_application_number_coverage": dict(header_coverage),
              "near_duplicate_method": {"word_shingle_size": 5, "bottom_k": CAPACITY,
                                        "estimated_Jaccard_threshold": THRESHOLD,
                                        "candidate_key_document_frequency_cap": 32},
              "near_duplicate_pairs_in_official_corpus": len(near),
              "cross_partition": output,
              "stage": "post-freeze diagnostic; no refitting, rescoring or candidate reselection"}
    manifests = sorted((STATE / "campaigns").glob("*/frozen-manifest.json"))
    if len(manifests) == 1:
        from baseline import source_key
        from inputs import digest
        from measurements import document_counts, paired, project_ranges, summary
        from prepare import path_for

        manifest = manifests[0]
        predictions = manifest.parent / "predictions" / digest(manifest)
        test, _ = load(ASSET_ROOT, "tab-test", 127)
        blocked = groups["prior_pool"] | groups["selection"] | groups["reserve"]
        blocked |= {rounded.find(("row", row["official_id"])) for row in test[:32]}
        baseline, candidate, families = [], [], []
        for row in test[32:]:
            group = rounded.find(("row", row["official_id"]))
            if group in blocked:
                continue
            joined = path_for(predictions, "tab-test", source_key(row)).with_suffix(".json")
            if not joined.is_file():
                break
            record = json.loads(joined.read_bytes())
            a = project_ranges(record["base"], "tab-test")
            b = project_ranges(record["candidate"], "tab-test")
            baseline.append(document_counts(row, a, a))
            candidate.append(document_counts(row, b, a))
            families.append(group)
        else:
            result["no_prior_span_scores_or_detected_cross_family_link"] = {
                "v1": summary(baseline), "candidate": summary(candidate),
                "paired": paired(baseline, candidate, families), "documents": len(baseline),
                "note": "Descriptive audit using saved predictions; unavailable case numbers and pretraining overlap remain unknown."}
    save_json(STATE / "independence-after-freeze.json", result)
    print("expanded TAB heading coverage", dict(header_coverage), flush=True)


if __name__ == "__main__":
    main()
