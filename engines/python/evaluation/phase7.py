"""Run Phase 7 fictional diagnostics offline with aggregate-only output."""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
from dataclasses import asdict
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from io import BytesIO
import json
from math import ceil
from pathlib import Path
import platform
import re
from statistics import mean, median
import subprocess
from time import perf_counter

from evaluation.phase7_candidates import alternatives, column_ids, loose_roles, memory, minimal_review
from evaluation.realworld_metrics import char_counts, counts, key_spans, mention_counts, prf, union
from veil_engine.affiliated_roles import AffiliatedRoles
from veil_engine.catalog import SUPPORTED_ENTITIES
from veil_engine.components import EngineError, Request, algorithms, select_nonoverlapping
from veil_engine.controller import Budget, memory_bytes
from veil_engine.default_recipe import MODELS, profile_template, recommended_profile
from veil_engine.document_parser import parse_snapshot
from veil_engine.local_only import offline
from veil_engine.model_library import VERIFIED_MODELS, library_entries
from veil_engine.model_store import Store
from veil_engine.pipeline import run_detection
from veil_engine.profiles import DEFAULT_STEPS, validate_profile
from veil_engine.research_trace import capture
from veil_engine.runtime import ModelSessions

FIXTURE = Path(__file__).with_name("phase7_fictional.json")
MARKUP = re.compile(r"\[\[([A-Z_]+):(.+?)\]\]", re.S)
LANGUAGES = ("en", "fr", "es", "ar")
DIRECT = {"PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "ID_NUMBER", "EMPLOYEE_ID", "ACCOUNT_NUMBER", "PASSPORT"}
CORE = ("core", "core-context", "core-roles")
NEURAL = ("horizon", "nym", "hard-pair", "v1", "v1-low", "v1-constrained", "v1-normalized", "v1-roles")
COMBINATIONS = {
    "loose-roles": ("loose",), "roles": ("roles",), "columns": ("columns",),
    "exact-memory": ("exact",), "surname-memory": ("surname",),
    "combined": ("columns", "roles", "surname"),
    "combined-no-memory": ("columns", "roles"),
    "alternative": ("alternative",), "joint": ("joint",),
    "combined-joint": ("columns", "roles", "surname", "joint"),
}


def documents():
    seen = set()
    for item in json.loads(FIXTURE.read_text(encoding="utf-8")):
        identifier, role, language, domain, marked, *extras = item
        if identifier in seen or role not in {"dev", "cal", "test"} or language not in LANGUAGES:
            raise ValueError("Invalid cohort metadata")
        seen.add(identifier)
        marked = marked.replace("{{PADDING}}", ("The minutes were placed in the box. " * 630))
        if domain in {"csv", "xlsx"}:
            canonical = marked.replace(",", " | ")
            if domain == "xlsx":
                canonical = "Sheet: Records\n" + canonical
        else:
            canonical = marked
        text, gold, previous = "", [], 0
        for match in MARKUP.finditer(canonical):
            text += canonical[previous:match.start()]
            category, value = match.groups()
            if category not in SUPPORTED_ENTITIES:
                raise ValueError("Invalid gold category")
            gold.append({"entity_type": category, "start": len(text), "end": len(text) + len(value)})
            text += value
            previous = match.end()
        text += canonical[previous:]
        for suffix, value in extras[0]["mentions"] if extras else ():
            if text.count(suffix) != 1 or not suffix.startswith(value):
                raise ValueError("Ambiguous stand-off annotation")
            start = text.index(suffix)
            gold.append({"entity_type": "PERSON", "start": start, "end": start + len(value)})
        if domain == "csv":
            parsed = parse_snapshot(MARKUP.sub(r"\2", marked).encode(), "fictional.csv")
        elif domain == "xlsx":
            from openpyxl import Workbook

            workbook = Workbook()
            workbook.active.title = "Records"
            for row in MARKUP.sub(r"\2", marked).splitlines():
                workbook.active.append(row.split(","))
            buffer = BytesIO()
            workbook.save(buffer)
            workbook.close()
            parsed = parse_snapshot(buffer.getvalue(), "fictional.xlsx")
        else:
            parsed = None
        if parsed and parsed["text"] != text:
            raise ValueError("Parser extraction differs from expected canonical text")
        yield {"id": identifier, "role": role, "language": language, "domain": domain,
               "text": text, "gold": gold, "imported": parsed is not None}


def setup_profiles(store, registry):
    installed = store.installed()
    catalog = list(library_entries(installed))
    available = {item["id"]: item["installed_id"] for item in catalog if item["installed_id"]}
    default, _ = recommended_profile(catalog, DEFAULT_STEPS)
    declared = {
        "core": (), "core-context": (), "core-roles": (),
        "horizon": MODELS[:1], "nym": MODELS[1:], "hard-pair": MODELS,
    }
    context = [
        {"component": "contextual-regions", "capability": "candidate_generation"},
        {"component": "contextual-linear", "capability": "contextual_classification"},
    ]
    roles = {"component": "affiliated-roles-v1", "capability": "span_detection"}
    profiles = {}
    for name, models in declared.items():
        if not all(model in available for model in models):
            continue
        profile = profile_template(DEFAULT_STEPS)
        profile.update(name=name, languages=list(LANGUAGES))
        profile["steps"][:0] = [{"component": f"model:{available[model]}", "capability": "span_detection"}
                                for model in models]
        if name != "core":
            profile["steps"][-2]["component"] = "taxonomy-aware"
        if name in {"core-context", "core-roles"}:
            profile["steps"][-2:-2] = context
        if name == "core-roles":
            profile["steps"].insert(0, roles)
        profiles[name] = profile
    if default:
        profiles["v1"] = default
        for name, decoder in {
            "v1-low": {"min_confidence": .30, "outside_bias": -.45},
            "v1-constrained": {"mode": "constrained", "min_confidence": .30, "outside_bias": -.45},
            "v1-normalized": {"mode": "constrained", "min_confidence": .30, "outside_bias": -.45,
                              "normalize_arabic": True},
        }.items():
            profile = {key: value for key, value in default.items() if key != "recipe"}
            profile["name"] = name
            profile["steps"] = [{**step, "decoder": decoder} if step["component"].startswith("model:") else step
                                for step in default["steps"]]
            profiles[name] = profile
        profiles["v1-roles"] = {key: value for key, value in default.items() if key != "recipe"}
        profiles["v1-roles"].update(name="v1-roles", steps=[roles, *default["steps"]])
    return {name: validate_profile(profile, store, registry) for name, profile in profiles.items()}, installed


def score(row, detections, trace):
    text = row["text"]
    for item in detections:
        if text[item["start"]:item["end"]] != item["text"]:
            raise ValueError("Prediction does not match original source")
    gold = key_spans(row["gold"], len(text), "entity_type")
    predicted = key_spans(detections, len(text), "entity_type")
    masked = union(predicted)
    char = char_counts(union(gold), masked)
    exact = counts({(a, b) for a, b, _ in gold}, {(a, b) for a, b, _ in predicted})
    by_category = {code: char_counts(union(x for x in gold if x[2] == code),
                                     union(x for x in predicted if x[2] == code))
                   for code in sorted({code for _, _, code in gold | predicted})}
    classes = {label: char_counts(union(x for x in gold if test(x[2])), masked)
               for label, test in {
                   "direct": DIRECT.__contains__, "indirect": lambda code: code == "INDIRECT_IDENTIFIER",
                   "quasi": lambda code: code not in DIRECT | {"INDIRECT_IDENTIFIER"},
               }.items()}
    stages = {stage: char_counts(union(gold), union((start, end) for _, kind, start, end, *_ in trace.events
                                                  if kind == stage))[0]
              for stage in ("core_after_policy", "adapter_retained", "before_fusion", "reconciled", "selected")}
    mentions = mention_counts(gold, predicted, masked, text)
    quick = union(key_spans([hit for hit in detections if not hit.get("requires_review")],
                            len(text), "entity_type"))
    direct_digits = char_counts(union(x for x in gold if x[2] in DIRECT), masked, text, str.isdecimal)
    return {"character": char, "exact": exact, "typed_exact": counts(gold, predicted),
            "mentions": mentions, "category": by_category, "classes": classes,
            "stage_covered": stages, "dropped_trace_events": trace.dropped,
            "positive": bool(gold), "complete_positive": bool(gold) and not char[2],
            "negative_masked": not gold and bool(predicted),
            "quick_uncovered_gold_characters": char_counts(union(gold), quick)[2],
            "missed_direct_digits": direct_digits[2],
            "review_suggestions": sum(bool(hit.get("requires_review")) for hit in detections),
            "predictions": len(detections)}


def run_one(row, profile, store, sessions, registry, *, structure=None):
    started = perf_counter()
    metrics = []
    result = []
    error = None
    with capture() as trace:
        try:
            result = run_detection(row["text"], None, row["language"], profile=profile, store=store,
                                   sessions=sessions, registry=registry, metrics=metrics, structure=structure)["detections"]
        except EngineError as exc:
            error = exc.code
    elapsed = (perf_counter() - started) * 1000
    memory = [m["memory_bytes"] for m in metrics if m.get("memory_bytes") is not None]
    return result, trace, elapsed, max(memory, default=memory_bytes()), error


def additions(row, features, detected, trace):
    text, language = row["text"], row["language"]
    for feature in features:
        if feature == "columns":
            yield from column_ids(text, language, imported=row["imported"])
        elif feature == "roles":
            request = Request(text, language, frozenset(SUPPORTED_ENTITIES), [], lambda: None, None)
            yield from AffiliatedRoles().detect(request)
        elif feature == "loose":
            yield from loose_roles(text, language)
        elif feature in {"exact", "surname"}:
            yield from memory(text, language, detected, surnames=feature == "surname")
        else:
            yield from alternatives(text, trace.events, minimum=.25, margin=.30, joint=feature == "joint")


def summarize(records):
    status = Counter(item["status"] for item in records)
    metrics = [item["metrics"] for item in records]

    def total(items):
        return prf([sum(column) for column in zip(*items)]) if items else prf([0, 0, 0])

    def grouped(field):
        groups = defaultdict(list)
        for metric in metrics:
            for key, value in metric[field].items():
                groups[key].append(value)
        return {key: total(values) for key, values in sorted(groups.items())}

    times = sorted(item["runtime_ms"] for item in records)
    memory = [item["working_bytes"] for item in records if item["working_bytes"] is not None]
    fscores = [f for metric in metrics if (f := prf(metric["character"])["f1"]) is not None]
    return {
        "scheduled_documents": len(records), "status": dict(status),
        **{field: total([m[field] for m in metrics]) for field in ("character", "exact", "typed_exact")},
        "macro_character_f1": mean(fscores) if fscores else None,
        "category": grouped("category"),
        # The classes project the gold only. Recall is applicable under this masking policy.
        "class_recall": {label: values["recall"] for label, values in grouped("classes").items()},
        "positive_documents": sum(m["positive"] for m in metrics),
        "complete_positive": sum(m["complete_positive"] for m in metrics),
        "negative_masked": sum(m["negative_masked"] for m in metrics),
        "partial_mentions": sum(m["mentions"].get("partial", 0) for m in metrics),
        "quick_uncovered_gold_characters": sum(m["quick_uncovered_gold_characters"] for m in metrics),
        "missed_direct_digits": sum(m["missed_direct_digits"] for m in metrics),
        "review_suggestions": sum(m["review_suggestions"] for m in metrics),
        "dropped_trace_events": sum(m["dropped_trace_events"] for m in metrics),
        "stage_covered": dict(sum((Counter(m["stage_covered"]) for m in metrics), Counter())),
        "runtime_ms": {"first": records[0]["runtime_ms"], "median": median(times),
                       "p95": times[ceil(len(times) * .95) - 1]} if times else None,
        "max_observed_working_mib": max(memory) / 2**20 if memory else None,
    }


def package_versions():
    result = {}
    for name in ("onnx", "onnxruntime", "tokenizers", "numpy", "presidio-analyzer", "openpyxl", "pandas"):
        try:
            result[name] = version(name)
        except PackageNotFoundError:
            result[name] = None
    return result


def main(args):
    offline()
    rows = [row for row in documents() if row["role"] in args.roles]
    candidates = args.configs or (*CORE, *NEURAL, *COMBINATIONS)
    report = {
        "schema": 1, "evidence": "authored fictional; no independent human validation",
        "cohort_sha256": sha256(FIXTURE.read_bytes()).hexdigest(),
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "source_sha256": {path.name: sha256(path.read_bytes()).hexdigest() for path in (
            Path(__file__), Path(__file__).with_name("phase7_candidates.py"),
            Path(__file__).parents[1] / "veil_engine" / "affiliated_roles.py")},
        "platform": platform.platform(), "python": platform.python_version(),
        "runtime_versions": package_versions(), "roles": args.roles, "seed": None,
        "documents": len(rows), "indexed_documents": sum(row["imported"] for row in rows),
        "expected_models": {key: VERIFIED_MODELS[key]["manifest"] for key in MODELS},
        "runs": {},
    }
    with ExitStack() as resources:
        store = resources.enter_context(Store(args.catalog))
        sessions = resources.enter_context(ModelSessions())
        registry = algorithms()
        profiles, installed = setup_profiles(store, registry)
        report["models"] = [{k: model[k] for k in ("id", "name", "version", "files", "license")}
                            for model in installed]
        providers = None
        if report["runtime_versions"]["onnxruntime"]:
            import onnxruntime

            providers = onnxruntime.get_available_providers()
        report["available_providers"] = providers
        base = args.base or ("v1" if "v1" in profiles and providers else "core-context")
        report["combination_base"] = base
        if base not in profiles or base == "v1" and not providers:
            raise SystemExit("The requested combination base is unavailable")
        if args.resume and args.output.exists():
            previous = json.loads(args.output.read_text(encoding="utf-8"))
            if any(previous.get(key) != value for key, value in report.items() if key != "runs"):
                raise SystemExit("The checkpoint does not match this source, cohort or runtime")
            report["runs"] = previous["runs"]
        baselines = {}
        for name in candidates:
            if name in report["runs"]:
                continue
            if name not in profiles and (name not in COMBINATIONS or name in {
                    "alternative", "joint", "combined-joint"} and base != "v1"):
                report["runs"][name] = {"status": "blocked", "scheduled_documents": len(rows),
                                         "reason": "Required verified ONNX models are absent"}
                continue
            profile_name = name if name in profiles else base
            if profile_name in NEURAL and not providers:
                report["runs"][name] = {"status": "blocked", "scheduled_documents": len(rows),
                                         "reason": "Pinned ONNX runtime is unavailable"}
                continue
            records = []
            for row in rows:
                key = (profile_name, row["id"])
                if key not in baselines:
                    baselines[key] = run_one(row, profiles[profile_name], store, sessions, registry)
                predictions, trace, elapsed, working, error = baselines[key]
                if name in COMBINATIONS and not error:
                    started = perf_counter()
                    extra = list(additions(row, COMBINATIONS[name], predictions, trace))
                    predictions = select_nonoverlapping(extra, reserved=predictions)
                    elapsed += (perf_counter() - started) * 1000
                records.append({"id": row["id"], "language": row["language"], "role": row["role"],
                                "domain": row["domain"], "status": error or "complete",
                                "runtime_ms": elapsed, "working_bytes": working,
                                "metrics": score(row, predictions, trace)})
            report["runs"][name] = {
                "base_profile": profile_name, "profile": profiles[profile_name],
                "additions": COMBINATIONS.get(name, ()), "overall": summarize(records),
                "by_language": {code: summarize([r for r in records if r["language"] == code])
                                for code in LANGUAGES},
                "by_domain": {domain: summarize([r for r in records if r["domain"] == domain])
                              for domain in sorted({r["domain"] for r in records})},
                "records": records,
            }
            print(name, report["runs"][name]["overall"]["status"], flush=True)
            write_report(args.output, report)
        report["risk_control"] = {
            "status": "hypothetical groups only", "groups": [["job", "place"], ["place", "event"]],
            "unit_cost_solution": minimal_review([{"job", "place"}, {"place", "event"}],
                                                 {"job": 1, "place": 1, "event": 1}),
            "high_place_cost_solution": minimal_review([{"job", "place"}, {"place", "event"}],
                                                       {"job": 1, "place": 3, "event": 1}),
        }
    write_report(args.output, report)


def write_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(report, separators=(",", ":"), ensure_ascii=True) + "\n", encoding="utf-8")
    temporary.replace(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--roles", nargs="+", choices=("dev", "cal", "test"), required=True)
    parser.add_argument("--configs", nargs="+", choices=(*CORE, *NEURAL, *COMBINATIONS))
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--base", choices=("core-context", "v1"))
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args())
