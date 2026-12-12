"""Run the configured semantic adaptation study and save aggregate evidence."""
import argparse
from collections import Counter
from dataclasses import replace
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from resource import getrusage, RUSAGE_SELF
import subprocess
from time import perf_counter

import numpy as np

from evaluation.phase7 import write_report
from evaluation.realworld_metrics import char_counts, counts, mention_counts, prf, union
from evaluation.semantic_bench import measure, official_tab, paired_delta, summarize
from evaluation.semantic_cohorts import TAB_PREDICTION_TYPES, load
from learning import (Candidate, TYPES, boundary_pairs, fit, fit_joint, joint_scores, merge_candidates, project, scores,
                      select, softmax, span_features, structured, token_candidates, token_features)
from prepare import PROTOCOL, ROOT, feature_path, path_for, write_arrays
from veil_engine.controller import memory_bytes
from veil_engine.local_only import offline


def representations(cache, row, legacy=False):
    file = feature_path(cache, row["text"], "" if legacy else "-complete")
    with np.load(file, allow_pickle=False) as entry:
        return entry["offsets"], entry["features"].astype(np.float32), float(entry["ms"])


def detector(cache, key, row):
    path = path_for(cache, key, row["language"] + "\n" + row["text"])
    if not path.exists():
        return [], 0., 0, False
    with np.load(path, allow_pickle=False) as data:
        results = []
        for i, (a, b, label) in enumerate(data["spans"]):
            results.append(Candidate(int(a), int(b), str(label),
                                     float(data["score"][i]) if "score" in data else .5,
                                     key, bool(data["review"][i]) if "review" in data else key != "v1"))
        return results, float(data["ms"]), int(data["memory"]) if "memory" in data else 0, True


def sample_training(cache, rows):
    output = []
    for row in rows:
        offsets, x, _ = representations(cache, row)
        policy, typed = project(offsets, row["gold"])
        output.append((x, policy, typed))
    return output


def dataset(samples, cap, context):
    selected = []
    remaining = cap
    for features, policy, tags in samples:
        take = min(remaining, len(features))
        if take:
            selected.append((token_features(features[:take], context), policy[:take], tags[:take]))
            remaining -= take
        if not remaining:
            break
    return [np.concatenate(parts) for parts in zip(*selected, strict=True)]


def typed_category(tags):
    return np.where(tags > 0, (tags - 1) // 4 + 1, 0)


def proposals(text, offsets, logits):
    return merge_candidates(structured(text, offsets, logits, -1.0),
                            structured(text, offsets, logits, 0.),
                            boundary_pairs(text, offsets, logits, .14))


def fit_verifier(cache, rows, head, hard, seed):
    xs, ys = [], []
    rng = np.random.default_rng(seed)
    for row in rows:
        offsets, x, _ = representations(cache, row)
        candidates = proposals(row["text"], offsets, scores(head, x))
        gold = {(a, b, label) for a, b, label, _ in row["gold"]}
        rng.shuffle(candidates)
        positive, negative = [], []
        for c in candidates:
            if (c.start, c.end, c.category) in gold:
                positive.append(c)
            else:
                negative.append(c)
        if hard:
            negative.sort(key=lambda c: ((c.start, c.end) not in row.get("no_mask", ()),
                                         -c.confidence))
        kept = [*positive, *negative[:max(10, min(150, len(positive) * 3))]]
        if kept:
            xs.append(span_features(offsets, x, kept))
            ys.extend([1] * len(positive) + [0] * (len(kept) - len(positive)))
    return fit(np.concatenate(xs), np.asarray(ys), 2, seed, epochs=12)


def prepare_models(args, protocol, matrix, datasets):
    mixed, verifier_rows = [], []
    for name, (rows, _) in datasets.items():
        if name in protocol["train"]:
            limit = int(.8 * len(rows))
            mixed.append(sample_training(args.cache, rows[:limit]))
            verifier_rows.extend(rows[limit:])
    samples = [doc for i in range(max(map(len, mixed))) for group in mixed for doc in group[i:i + 1]]
    seed = protocol["seed"]
    head_specs = matrix["heads"]
    models = {}
    metadata = {}
    args.artifacts.mkdir(parents=True, exist_ok=True)
    for name, spec in head_specs.items():
        context = spec.get("context", False)
        x, policy, tags = dataset(samples, spec.get("cap", 190000), context)
        task = spec.get("task", "policy")
        checkpoint = args.artifacts / f"{name}.npz"
        if task == "joint":
            model, info = fit_joint(x, policy, tags, seed)
        else:
            target, size = {"policy": (policy, 3), "types": (typed_category(tags), 1 + len(TYPES)),
                            "bioes": (tags, 1 + 4 * len(TYPES))}[task]
            model, info = fit(x, target, size, seed, spec.get("keep", 1.), spec.get("loss", "ce"))
        write_arrays(checkpoint, **model)
        models[name] = model
        metadata[name] = {**info, "spec": spec, "raw_tokens": len(tags),
                          "artifact_sha256": sha256(checkpoint.read_bytes()).hexdigest()}
        print("trained", name, info["tokens"], round(info["seconds"], 2), flush=True)
    for name in ("verifier-random", "verifier-hard"):
        model, info = fit_verifier(args.cache, verifier_rows, models["bioes-ce"],
                                   name == "verifier-hard", seed)
        checkpoint = args.artifacts / f"{name}.npz"
        write_arrays(checkpoint, **model)
        models[name] = model
        metadata[name] = {**info, "documents": len(verifier_rows),
                          "artifact_sha256": sha256(checkpoint.read_bytes()).hexdigest()}
        print("trained", name, info["tokens"], round(info["seconds"], 2), flush=True)
    return models, metadata


def inputs(args, row, models, matrix):
    offsets, features, ms = representations(args.cache, row)
    features_by_context = {False: features, True: token_features(features, True)}
    logits = {}
    head_ms = {}
    for name, spec in matrix["heads"].items():
        started = perf_counter()
        features_for_head = features_by_context[spec.get("context", False)]
        if spec.get("task") == "joint":
            logits[name], logits[name + "-policy"] = joint_scores(models[name], features_for_head)
        else:
            logits[name] = scores(models[name], features_for_head, prior=spec.get("prior", False))
        head_ms[name] = (perf_counter() - started) * 1000
        if "both-priors" in spec:
            logits[name + "-prior"] = scores(models[name], features, prior=True)
            head_ms[name + "-prior"] = head_ms[name]
    return offsets, features, ms, logits, head_ms


def category_projection(label, cohort, learned):
    if cohort.startswith(("spia-", "tab-")):
        if not learned and label.startswith("EMPLOYEE_"):
            return "CODE"
        return label if learned else TAB_PREDICTION_TYPES.get(label, label)
    if not learned:
        return label
    return {"DATE_TIME": "DATE_TIME", "LOCATION": "LOCATION", "ORGANIZATION": "ORGANIZATION",
            "PERSON": "PERSON"}.get(label)


def metrics(row, candidates, cohort, ms, memory, complete, ceiling=None):
    verified = {(c.start, c.end, c.category or "UNKNOWN") for c in candidates}
    quick = {(c.start, c.end, c.category or "UNKNOWN") for c in candidates if not c.review}
    result = measure(row, verified, quick, cohort)
    gold_typed = {(a, b, label) for a, b, label, _ in row["gold"]}
    if "typed_exact" in result["metrics"]:
        result["metrics"]["typed_exact"] = counts(gold_typed, verified)
    partial = mention_counts(gold_typed, verified, union(verified), row["text"])
    result["partial_mentions"] = partial
    gold_bounds = {(a, b) for a, b, _ in gold_typed}
    found_bounds = {(a, b) for a, b, _ in verified}
    result["metrics"]["oracle_type_exact"] = counts(gold_bounds, found_bounds)
    if ceiling is not None:
        result["metrics"]["proposal_ceiling"] = char_counts(union(gold_typed), union(ceiling))
    result.update(ms=ms, error=None if complete else "missing_cached_input", memory=memory, cpu=0.,
                  language=row["language"])
    return result


def evaluate(args, rows, cohort, matrix, models, named, options, previous):
    records = {key: [] for key in named}
    masks = {key: [] for key in named}
    for row in rows:
        text = row["text"]
        offsets, features, encoder_ms, logits, head_ms = inputs(args, row, models, matrix)
        available = {}
        for name in matrix["detectors"]:
            candidates, *rest = detector(args.cache, name, row)
            available[name] = ([replace(c, category=category_projection(c.category, cohort, False))
                                for c in candidates], *rest)
        prep_started = perf_counter()
        all_proposals = proposals(text, offsets, logits["bioes-ce"])
        prepared = span_features(offsets, features, all_proposals)
        proposal_ms = (perf_counter() - prep_started) * 1000
        verifier = {}
        verifier_ms = {}
        for name in ("verifier-random", "verifier-hard"):
            started = perf_counter()
            evidence = softmax(scores(models[name], prepared))[:, 1] if len(prepared) else []
            verifier[name] = [replace(c, confidence=float(p), provenance=name)
                              for c, p in zip(all_proposals, evidence, strict=True)]
            verifier_ms[name] = (perf_counter() - started) * 1000
        old = previous.get("spia" if cohort.startswith("spia") else "tab")
        for name, cfg in named.items():
            started = perf_counter()
            base, baseline_time, mem, complete = available.get(cfg.get("base"), ([], 0., 0, True))
            kind = cfg.get("kind")
            head = cfg.get("head")
            option = options[name]
            extra = 0.
            ceiling = None
            candidates = []
            if kind == "historical":
                if old is None:
                    complete = False
                else:
                    artifact, threshold = old
                    legacy_offsets, legacy_features, legacy_ms = representations(args.cache, row, legacy=True)
                    raw = ((legacy_features - artifact["mean"]) / artifact["scale"]) @ artifact["weights"]
                    candidates = token_candidates(text, legacy_offsets, raw + artifact["bias"], threshold, "policy")
                    extra += legacy_ms
            elif kind in {"policy", "types"}:
                candidates = token_candidates(text, offsets, logits[head], option, kind)
            elif kind in {"bioes", "argmax", "hierarchy"}:
                candidates = structured(text, offsets, logits[head], option, kind != "argmax")
                if kind == "hierarchy":
                    candidates = [c for c in candidates if any(
                        a < c.end and b > c.start for a, b in offsets[logits[head + "-policy" if head == "joint" else "ce-full"].argmax(axis=1) > 0])]
                    extra += head_ms["ce-full"] if head != "joint" else 0.
            elif kind == "pairs":
                candidates = boundary_pairs(text, offsets, logits[head], option)
                ceiling = [(c.start, c.end) for c in candidates]
            elif kind in verifier:
                candidates = [c for c in verifier[kind] if c.confidence >= option]
                ceiling = [(c.start, c.end) for c in all_proposals]
                extra += proposal_ms + verifier_ms[kind]
            candidates = [replace(c, category=category_projection(c.category, cohort, True)) for c in candidates]
            if specialist := cfg.get("specialist"):
                supplemental, additional_time, extra_mem, present = available[specialist]
                complete = complete and present
                extra += additional_time
                mem = max(mem, extra_mem)
                if cfg.get("routing") == "agreement":
                    candidates = [c for c in candidates if any(c.category == s.category and
                                  c.start < s.end and s.start < c.end for s in supplemental)]
                elif cfg.get("routing") == "structured":
                    candidates.extend(c for c in supplemental if c.category in
                                      {"CODE", "EMAIL_ADDRESS", "PHONE_NUMBER", "ACCOUNT_NUMBER"})
                else:
                    candidates = merge_candidates(candidates, supplemental)
            selected = (merge_candidates(base, candidates) if cfg.get("union")
                        else select(candidates, base)) if candidates else base
            elapsed = baseline_time + extra + (perf_counter() - started) * 1000
            if kind and kind != "historical":
                elapsed += encoder_ms + head_ms.get(head, 0.)
            records[name].append(metrics(row, selected, cohort, elapsed, mem, complete, ceiling))
            if cohort == "tab-test":
                masks[name].append((row["official_id"], union((c.start, c.end) for c in selected)))
    return records, masks


def summary(records, cohort):
    output = {}
    for name, data in records.items():
        clean = [{**row, "metrics": {k: v for k, v in row["metrics"].items()}}
                 for row in data]
        stat = summarize(clean)
        stat["per_language"] = {language: summarize([row for row in clean if row["language"] == language])
                                for language in sorted({row["language"] for row in clean})}
        stat["status"] = "evaluated" if not stat["errors"] else "incomplete"
        for metric in ("character", "exact", "typed_exact"):
            scoreset = [prf(row["metrics"][metric])["f1"] for row in clean if metric in row["metrics"]]
            usable = [value for value in scoreset if value is not None]
            if usable:
                stat[f"macro_{metric}_f1"] = float(np.mean(usable))
        if cohort == "tab-test" and name != "v1" and "v1" in records and stat["status"] == "evaluated":
            if all(not row["error"] for row in records["v1"]):
                stat["paired_document_bootstrap_F1_delta_vs_v1"] = paired_delta(records["v1"], clean)
        output[name] = stat
    return output


def utility(estimates):
    def value(metric, field):
        return (estimates.get(metric) or {}).get(field) or 0.
    return (.45 * value("typed_exact", "f1") + .30 * value("character", "f1")
            + .25 * value("coverage:QUASI", "recall"))


def report_provenance(args, protocol, matrix, data, training):
    version = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    sources = [Path(__file__), ROOT / "experiments/learning.py", Path(args.matrix), PROTOCOL]
    return {"status": "trained", "baseline_commit": version, "seed": protocol["seed"],
            "sources": {f.name: sha256(f.read_bytes()).hexdigest() for f in sources},
            "matrix": matrix, "training": training, "datasets": {k: {"sha256": d, "documents": len(r)}
                                                                  for k, (r, d) in data.items()},
            "resources": {"process_bytes": memory_bytes(), "numpy": np.__version__}}


def main(args):
    offline()
    protocol = json.loads(PROTOCOL.read_text())
    matrix = json.loads(args.matrix.read_text())
    data = {name: load(args.assets, name, n) for phase in ("train", "development", "evaluation")
            for name, n in protocol[phase].items() if phase != "evaluation" or name in args.evaluate}
    models, training = prepare_models(args, protocol, matrix, data)
    report = report_provenance(args, protocol, matrix, data, training)
    write_report(args.output, report)
    previous = {}
    for name in ("tab", "spia"):
        artifact = args.artifacts / f"previous-{name}.npz"
        history = args.output.parent / f"previous-{name}-training.json"
        if artifact.is_file() and history.is_file():
            with np.load(artifact, allow_pickle=False) as file:
                previous[name] = ({key: file[key] for key in file.files},
                                  json.loads(history.read_text())["selected_threshold"])
    variants = matrix["configurations"]
    calibration = {}
    options = {}
    option_defaults = matrix["operating_points"]
    for option_index in range(max(map(len, option_defaults.values()))):
        points = {name: values[min(option_index, len(values) - 1)]
                  for name, spec in variants.items()
                  if (values := spec.get("points") or option_defaults.get(spec.get("kind"), [0.]))}
        for cohort in protocol["development"]:
            estimates, _ = evaluate(args, data[cohort][0][::2], cohort, matrix, models, variants, points, previous)
            calibration.setdefault(cohort, []).append(summary(estimates, cohort))
        for name, option in points.items():
            scoreset = [utility(calibration[c][-1][name]) for c in protocol["development"]]
            if name not in options or np.mean(scoreset) > options[name][0]:
                options[name] = (float(np.mean(scoreset)), option)
        print("calibrated operating-point index", option_index, flush=True)
    frozen = {name: option for name, (_, option) in options.items()}
    report.update(calibration=calibration, frozen_operating_points=frozen, status="calibrated")
    write_report(args.output, report)
    development = {}
    for cohort in protocol["development"]:
        estimates, _ = evaluate(args, data[cohort][0][1::2], cohort, matrix, models, variants, frozen, previous)
        development[cohort] = summary(estimates, cohort)
    selected = list(matrix["fixed_final"])
    for family in ("standalone", "hybrid"):
        names = [n for n in variants if variants[n].get("family") == family]
        eligible = [n for n in names if all(d[n]["status"] == "evaluated" for d in development.values())]
        selected.extend(sorted(eligible, key=lambda n: -np.mean(
            [utility(d[n]) for d in development.values()]))[:3])
    selected = list(dict.fromkeys(selected))
    report.update(development=development, frozen_final_configurations=selected, status="development_evaluated")
    write_report(args.output, report)
    final = {}
    for cohort in args.evaluate:
        configs = {name: variants[name] for name in selected if
                   not (cohort in {"sitr", "redactionbench", "meddocan"} and
                        (variants[name].get("specialist") == "opf" or name == "opf"))}
        estimates, masks = evaluate(args, data[cohort][0], cohort, matrix, models, configs, frozen, previous)
        final[cohort] = summary(estimates, cohort)
        if args.official_tab and cohort == "tab-test":
            chosen = {name: masks[name] for name, stat in final[cohort].items()
                      if stat["status"] == "evaluated"}
            final[cohort]["official_tab_small_spacy"] = official_tab(args.assets, chosen)
        report.update(evaluation=final, status="evaluating")
        write_report(args.output, report)
        print("evaluated", cohort, len(configs), flush=True)
    report["status"] = "evaluated" if final else "development_evaluated"
    report["resources"]["process_bytes_end"] = memory_bytes()
    report["resources"]["peak_rss_bytes"] = getrusage(RUSAGE_SELF).ru_maxrss * 1024
    write_report(args.output, report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, default=ROOT / "manifests/detection-matrix.json")
    parser.add_argument("--assets", type=Path, default=ROOT / "assets")
    parser.add_argument("--cache", type=Path, default=ROOT / "private-cache")
    parser.add_argument("--artifacts", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--output", type=Path, default=ROOT / "results/detection-study.json")
    parser.add_argument("--evaluate", nargs="*", default=[])
    parser.add_argument("--official-tab", action="store_true")
    main(parser.parse_args())
