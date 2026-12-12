"""Replay historical controls and select only on the fixed Phase 7.4 development rows."""
from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path

import numpy as np

from c3_reference import mask
from fits import CUTOFFS, SEEDS, fit_one, fingerprint
from inputs import C3, cache
from learning import joint_scores, scores, structured, token_features
from mask_head import design
from measurements import document_counts, project_ranges, raw_direct_entity_counts, render_ranges, summary
from phase75_profile import additions, decode, features, head_scores
from study import detector
from veil_engine.catalog import SUPPORTED_ENTITIES
from veil_engine.components import select_nonoverlapping
from veil_engine.detection_options import filter_candidates

REFERENCE = {"token_recall": .935, "direct_entity_recall": .993, "quasi_entity_recall": .936,
             "token_precision": .795, "weighted_token_precision": .811}


@dataclass(frozen=True)
class Setting:
    recipe: tuple
    cutoff: float
    mode: str


def cached_spans(row, variant="v1", folder=cache):
    hits, ms, memory, present = detector(folder, variant, row)
    spans = [{"start": c.start, "end": c.end, "confidence": c.confidence, "entity_type": c.category,
              "requires_review": c.review if variant == "v1" else False,
              "text": row["text"][c.start:c.end]} for c in hits]
    spans.sort(key=lambda s: (s["start"], s["end"], s["entity_type"]))
    return spans, ms, memory, present


def head_from_c3(kind, n, seed):
    with np.load(C3 / f"{n}-{kind}-capped-{seed}.npz", allow_pickle=False) as checkpoint:
        return {k: checkpoint[k] for k in checkpoint if k != "record_json"}


def evaluate_masks(rows, predictions, baseline, cohort, source=None):
    stats = [document_counts(row, hits, old) for row, hits, old in zip(rows, predictions, baseline, strict=True)]
    result = summary(stats)
    if source:
        counts = [raw_direct_entity_counts(source[row["official_id"]], mask(len(row["text"]), p))
                  for row, p in zip(rows, predictions, strict=True)]
        covered, total = map(sum, zip(*counts))
        result["strict_direct_entities"] = {"covered": int(covered), "total": int(total)}
    return result


def replay_c5(dev, base):
    historical = json.loads(Path(__file__).with_name("reports").joinpath("veil-74c5-ursjge3e.json").read_bytes())
    replays = {}
    for cohort, entries in dev.items():
        rows = [r for r, _, _ in entries]
        replays[cohort] = {}
        # Retain the historical candidate-union scoring for reproducibility.
        for n in (224, 448):
            for seed in SEEDS:
                joint = head_from_c3("joint", n, seed)
                bioes = head_from_c3("bioes-context", n, seed)
                variants = {name: [] for name in ("semantic_pair", "v1_joint", "v1_bioes", "extend", "all")}
                for (row, offsets, x), b in zip(entries, base[cohort], strict=True):
                    left = {(c.start, c.end, c.category) for c in
                            structured(row["text"], offsets, joint_scores(joint, x)[0], -1.25)}
                    right = {(c.start, c.end, c.category) for c in
                             structured(row["text"], offsets, scores(bioes, token_features(x, True)), -1.25)}
                    ext = {p for p in right if any(p[0] < q[1] and q[0] < p[1] for q in b)}
                    for name, hits in zip(variants, (left | right, b | left, b | right, b | left | ext,
                                                     b | left | right), strict=True):
                        variants[name].append(hits)
                record = {name: evaluate_masks(rows, values, base[cohort], cohort)
                          for name, values in variants.items()}
                expected = historical["cohorts"][cohort]["seeds"][str(seed)][str(n)]
                for mode in variants:
                    if any(record[mode]["counts"][metric] != expected[mode]["counts"][metric]
                           for metric in ("tp", "fp", "fn")):
                        raise ValueError(f"C5 control mask replay differs on {cohort} {n} {seed} {mode}")
                replays[cohort][f"{n}-{seed}"] = record
    return replays


def cached_controls(dev, base):
    results = {}
    for cohort, entries in dev.items():
        rows = [r for r, _, _ in entries]
        results[cohort] = {}
        for name in ("core", "presidio", "yalen", "opf"):
            evidence = [cached_spans(row, name) for row in rows]
            count = sum(ok for _, _, _, ok in evidence)
            if count == len(rows):
                stream = [project_ranges([(s["start"], s["end"], s["entity_type"]) for s in spans], cohort)
                          for spans, *_ in evidence]
                results[cohort][name] = {"present": count, "metrics": evaluate_masks(rows, stream, base[cohort], cohort)}
            else:
                results[cohort][name] = {"present": count, "missing": len(rows) - count}
    return results


def add_diagnostic(row, baseline, proposed):
    filtered, _ = filter_candidates(row["text"], proposed, {"language": row["language"]})
    return select_nonoverlapping([c for c in filtered if not c.get("requires_review")]
                                 + [c for c in filtered if c.get("requires_review")], reserved=baseline)


def screen(stage, fit_key, folder, models, joint, verifiers, tab_protocol=None):
    docs, dev, source, schedule, *_ = stage
    baseline_spans, baseline, typing, transformed, verification = {}, {}, {}, {}, {}
    for cohort, rows in dev.items():
        baseline_spans[cohort] = []
        for row, _, _ in rows:
            spans, _, _, present = cached_spans(row)
            if not present:
                raise ValueError("Development baseline cache incomplete")
            baseline_spans[cohort].append(spans)
        baseline[cohort] = [project_ranges(render_ranges(row["text"], p), cohort)
                            for p, (row, _, _) in zip(baseline_spans[cohort], rows, strict=True)]
        typing[cohort] = [structured(row["text"], offsets, joint_scores(joint, x)[0], -1.25)
                          for row, offsets, x in rows]
        transformed[cohort] = [design(x) for _, _, x in rows]
        verification[cohort] = [(head_scores(x, models[("mixed", "projected", 5)][0]),
                                 head_scores(x, models[("mixed", "layers", 5)][0])) for x in transformed[cohort]]
    baseline_stats = {k: evaluate_masks(schedule[k], predictions, predictions, k,
                                        source["dev"] if k == "tab-dev" else None)
                      for k, predictions in baseline.items()}
    if tab_protocol:
        baseline_stats["tab-dev"]["tab"] = tab_protocol.metrics(schedule["tab-dev"], baseline["tab-dev"])

    def score_setting(setting, model, detailed=False):
        stats = {}
        for cohort, rows in dev.items():
            predictions = []
            for i, (row, offsets, _) in enumerate(rows):
                text = row["text"]
                x = transformed[cohort][i]
                logits = head_scores(x, model)
                proposed = decode(text, offsets, logits, setting.cutoff)
                base = baseline_spans[cohort][i]
                if setting.mode == "binary-only":
                    stream = {(p.start, p.end, "UNKNOWN") for p in proposed}
                else:
                    keep = None
                    if setting.mode in verifiers:
                        w, b = verifiers[setting.mode]
                        info = features(text, proposed, *verification[cohort][i])
                        keep = info[:, :len(w)] @ w + b >= 0
                    found = additions(text, proposed, base, typing[cohort][i], SUPPORTED_ENTITIES,
                                      exact_typing=setting.mode == "exact-typing", keep=keep)
                    stream = project_ranges(render_ranges(text, add_diagnostic(row, base, found)), cohort)
                predictions.append(stream)
            stats[cohort] = evaluate_masks(schedule[cohort], predictions, baseline[cohort], cohort,
                                           source["dev"] if cohort == "tab-dev" else None)
            if tab_protocol is not None and cohort == "tab-dev":
                stats[cohort]["tab"] = tab_protocol.metrics(schedule[cohort], predictions)
        return stats

    def gates(stats):
        return (all(s["counts"]["DIRECT_lost"] == 0 and s["counts"]["DIRECT_complete_lost"] == 0
                    for s in stats.values())
                and stats["tab-dev"]["strict_direct_entities"]["covered"] >=
                baseline_stats["tab-dev"]["strict_direct_entities"]["covered"]
                and stats["spia-dev"]["character_f1"] >= baseline_stats["spia-dev"]["character_f1"])

    def rank(stats):
        if tab_protocol is not None:
            m = stats["tab-dev"]["tab"]
            worst = min(m[k] - ref for k, ref in REFERENCE.items())
            return (gates(stats), worst >= 0, worst)
        return (gates(stats), min(s["character_f1"] for s in stats.values()))

    print("development baseline and C5 replay", flush=True)
    c5 = replay_c5(dev, baseline)
    single = cached_controls(dev, baseline)
    grid = {}
    print("screen fixed binary cutoffs and additive modes", flush=True)
    for recipe, (model, _) in models.items():
        for threshold in CUTOFFS:
            for mode in ("binary-only", "additive", "exact-typing"):
                setting = Setting(recipe, threshold, mode)
                grid[setting] = score_setting(setting, model)
    # Retention feature ablations run at the fixed mixed projected weight 5 and
    # five cutoffs. The retained training columns and thresholds are predeclared.
    for threshold in CUTOFFS:
        recipe = ("mixed", "projected", 5)
        for group in verifiers:
            setting = Setting(recipe, threshold, group)
            grid[setting] = score_setting(setting, models[recipe][0])
    ranked = sorted((s for s in grid if s.mode != "binary-only"),
                    key=lambda s: (rank(grid[s]), s.mode in {"exact-typing", "additive"}), reverse=True)
    first = ranked[0]
    second = next(s for s in ranked if (s.recipe, s.mode) != (first.recipe, first.mode))
    finalists = []
    for setting in (first, second):
        confirmations = {str(SEEDS[0]): grid[setting]}
        artifacts = [models[setting.recipe][1]]
        for seed in SEEDS[1:]:
            model, record = fit_one(docs, setting.recipe, fit_key, folder, seed=seed)
            artifacts.append(record)
            confirmations[str(seed)] = score_setting(setting, model)
        finalists.append({"setting": vars(setting), "seeds": confirmations, "checkpoints": artifacts,
                          "eligible_all_seeds": all(gates(s) for s in confirmations.values())})
    index = max(range(len(finalists)),
                key=lambda j: min(rank(s) for s in finalists[j]["seeds"].values()))
    pick = (first, second)[index]
    modes = list(verifiers)
    final_report = {"baseline": baseline_stats, "c5": c5, "other_cached_controls": single,
                    "grid_size": len(grid), "grid": [{"setting": vars(s), "scores": out, "local_gates": gates(out)}
                                                    for s, out in grid.items()],
                    "feature_group_order": modes, "finalists": finalists,
                    "selected": vars(pick), "selected_local_gates_all_seeds": finalists[index]["eligible_all_seeds"],
                    "selection": "Full development published metrics" if tab_protocol else
                    "Provisional local direct safety and SPIA F1 gate, then worst cohort character F1"}
    return pick, final_report
