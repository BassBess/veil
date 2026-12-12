"""Measure whether missed TAB mentions have a covered coreferent outside a local window."""
from collections import Counter, defaultdict
import json
from pathlib import Path

import numpy as np

from baseline import STATE, source_key
from c3_reference import mask
from evaluation.semantic_cohorts import load
from fits import save_json
from inputs import ASSET_ROOT, digest, normalized, tab_source
from prepare import path_for


def main(manifest):
    test, _ = load(ASSET_ROOT, "tab-test", 127)
    source = tab_source("test")
    root = manifest.parent / "predictions" / digest(manifest)
    outcomes = {"v1": Counter(), "candidate": Counter()}
    for row in test:
        file = path_for(root, "tab-test", source_key(row)).with_suffix(".json")
        record = json.loads(file.read_bytes())
        encoding = np.asarray(record["offsets"])
        if not len(encoding) or record["error"]:
            continue
        text = row["text"]
        groups = defaultdict(list)
        original = source[row["official_id"]]
        for name, layer in original["annotations"].items():
            for m in layer["entity_mentions"]:
                if m["identifier_type"] in ("DIRECT", "QUASI"):
                    groups[name, m["entity_id"]].append((m["start_offset"], m["end_offset"], m["identifier_type"]))
        starts = encoding[:, 0]
        for name, field in (("v1", "base"), ("candidate", "candidate")):
            masked = mask(len(text), record[field])
            outcomes[name]["documents"] += 1
            outcomes[name]["documents_with_more_than_160_embeddings"] += int(len(starts) > 160)
            for mentions in groups.values():
                covered = [(a, b) for a, b, _ in mentions if masked[a:b].all()]
                for a, b, policy in mentions:
                    if masked[a:b].all():
                        continue
                    same = normalized(text[a:b])
                    if covered:
                        here = np.searchsorted(starts, a)
                        closest = min(abs(int(np.searchsorted(starts, x) - here)) for x, _ in covered)
                        bucket = "covered_coreferent_beyond_160_tokens" if closest > 160 else "covered_coreferent_within_160_tokens"
                        same_surface = any(same == normalized(text[x:y]) for x, y in covered)
                        outcomes[name][f"{policy}/{bucket}/same_surface"] += int(same_surface)
                        outcomes[name][f"{policy}/{bucket}/different_surface_only"] += int(not same_surface)
                    else:
                        outcomes[name][f"{policy}/no_fully_covered_coreferent"] += 1
    save_json(STATE / "coreference-errors.json", {"frozen_manifest_sha256": digest(manifest),
                                                 "annotation_unit": "source annotator mention of entity ID",
                                                 "counts": outcomes})


if __name__ == "__main__":
    import sys
    main(Path(sys.argv[1]))
