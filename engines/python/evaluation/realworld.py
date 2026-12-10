#!/usr/bin/env python3
"""Replay the frozen Veil study, or run bounded offline regression experiments."""
import argparse
from collections import Counter, defaultdict
import importlib.util
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import runpy
import statistics
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile

from realworld_cohort import iahlt_inventory, tab_annotators
from realworld_live import PROFILES, SELECTIONS, host_memory, pick_live, run_profiles, verify_live_inputs
from realworld_metrics import DOMAINS, MAPPING_HASH, VERSION, char_counts, policy, prf, ratio, score, union

ROOT = Path(__file__).resolve().parents[3]
ENGINE = ROOT / "engines/python"
PRIMARY = ("mapa-spaced", "tab", "arabic-ner", "multinerd-ner")
CORE_RUNS = ("p2-combined", "p2-legacy", "p3-combined", "p3-context", "p3-legacy")
COMMITS = {"p2": "20c12e7da147f06e5ded82e4e80c2fa0065fc397",
           "p3": "d8b1fe4c980a67b7b1ffb7273f918e7ab530e734"}
SEED = "veil-realworld-v2-regression-1"
MAX_ROWS = 20_000
TAB_EVALUATOR_SHA256 = "4a58863d647cfc3845056b3d63db9348a6adc1384de6ed28e7fd9df224f533ca"
TAB_EVALUATOR_REVISION = "558e09e26d6b36f5f78440074e6a233946d98bd9"
TAB_WEIGHT_REVISION = "86b5e0934494bd15c9632b12f734a8a67f723594"
TAB_WEIGHT_FILES = {
    "config.json": "7160e1553ad2ca51d8c1cb066be533db31826e12d173824c1bb0cb1a4f187d20",
    "model.safetensors": "68d45e234eb4a928074dfd868cead0219ab85354cc53d20e772753c6bb9169d3",
    "tokenizer.json": "ce64fce797c24f68df90b40a3f74f579b336a493db14bd583fd520ea0d8c9a98",
    "tokenizer_config.json": "a025160ef0431f1a392f6f050c1310f4c5d9fb6f275932dbccba73c4d214bf10",
    "vocab.txt": "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3",
}


def encoded(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def write_json(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as f:
        json.dump(value, f, indent=2, sort_keys=True, allow_nan=False)
        f.write("\n")
    temp.replace(path)


def rows(stream):
    return map(json.loads, stream)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).strip()


def tree_hash(path, pattern="**/*"):
    files = {str(p.relative_to(path)): digest(p) for p in sorted(path.glob(pattern))
             if p.is_file() and p.suffix in {".py", ".json", ".txt"} and "__pycache__" not in p.parts}
    return sha256(encoded(files).encode()).hexdigest(), files


def identity(args, archive):
    lock = json.loads(archive.read("study-lock.json"))
    prepared = digest(args.study / "prepared.jsonl")
    if (lock["phase_commits"] != COMMITS or lock["fixture_sha256"] != prepared
            or sha256(archive.read("study.py")).hexdigest() != lock["script_sha256"]):
        raise ValueError("Frozen study identity does not match the lock")
    for commit in COMMITS.values():
        if git("rev-parse", "--verify", commit).decode() != commit:
            raise ValueError("A pinned comparison commit is unavailable")
    source, files = tree_hash(ENGINE / "veil_engine")
    runner = {p.name: digest(p) for p in sorted(Path(__file__).parent.glob("realworld*.py"))}
    model = lock["model_manifest"]
    datasets = {}
    for path in sorted((args.study / "downloads").glob("*.manifest.json")):
        info = json.loads(path.read_text())
        stem = info["dataset"]
        corpus = path.with_name(stem + (".json" if stem == "tab" else ".jsonl"))
        if digest(corpus) != info["sha256"] or corpus.stat().st_size != info["bytes"]:
            raise ValueError("A frozen corpus file does not match its manifest")
        datasets[stem] = {k: info[k] for k in ("repo", "revision", "license", "sha256", "bytes")}
    return {"version": VERSION, "mapping_sha256": MAPPING_HASH, "historical_mapping": "study-v1",
            "historical_commits": COMMITS, "v1_script_sha256": lock["script_sha256"],
            "prepared_sha256": prepared, "archive_sha256": digest(args.archive), "datasets": datasets,
            "frozen_model_manifest": model, "source_sha256": source, "source_files": files,
            "runner_files": runner, "head": git("rev-parse", "HEAD").decode(), "seed": SEED}


def private_directory(path):
    if path.is_symlink():
        raise ValueError("Results directory must be a private regular directory")
    path.mkdir(mode=0o700, parents=False, exist_ok=True)
    if not path.is_dir() or path.stat().st_mode & 0o077 or path.stat().st_uid != os.getuid():
        raise ValueError("Results directory must be owned by you and mode 0700")
    for child in path.iterdir():
        if child.is_symlink() or child.stat().st_mode & 0o077:
            raise ValueError("Results contain a symlink or non-private entry")


def bind_checkpoint(path, manifest):
    if path.exists():
        if json.loads(path.read_text()) != manifest:
            raise ValueError("Checkpoint identity changed. Use a new results directory.")
    else:
        write_json(path, manifest)


def checkpoint_rows(path):
    """Recover a torn tail only. Duplicate or malformed interior records fail."""
    seen = set()
    if not path.exists():
        return
    with path.open("rb+") as f:
        while line := f.readline():
            start = f.tell() - len(line)
            if not line.endswith(b"\n"):
                f.truncate(start)
                break
            row = json.loads(line)
            if row["id"] in seen or len(seen) >= MAX_ROWS:
                raise ValueError("Checkpoint row limit or duplicate row")
            seen.add(row["id"])
            yield row


def cohort(path, mode):
    candidates = defaultdict(list)
    with path.open() as f:
        for row in rows(f):
            if row["suite"] not in PRIMARY + ("mapa-compact", "mapa-context"):
                continue
            meta = {k: row[k] for k in ("id", "lang", "suite", "cluster")}
            meta["positive"] = bool(row["gold"])
            priority = sha256((SEED + row["id"]).encode()).digest()
            candidates[(row["suite"], row["lang"], bool(row["gold"]))].append((priority, meta))
    chosen = {}
    for group, items in candidates.items():
        # Keep the entire modest TAB stratum for meaningful direct-code diagnostics.
        selected = items if mode == "full" or group[0] == "tab" else sorted(items)[:10]
        for _, meta in selected:
            if meta["id"] in chosen or len(chosen) >= MAX_ROWS:
                raise ValueError("Cohort limit or duplicate row")
            chosen[meta["id"]] = meta
    return chosen


def predictions_from(archive, name, wanted):
    with archive.open(f"runs/{name}/details.jsonl") as f:
        selected = {}
        for row in rows(f):
            if row["id"] not in wanted:
                continue
            if row["id"] in selected:
                raise ValueError("Duplicate archived prediction row")
            record = {k: row[k] for k in ("scores", "error", "ms", "rss_mib", "model_calls", "oracle")}
            record["pred"] = sanitize_spans(row["pred"])
            selected[row["id"]] = record
        return selected


def sanitize_spans(spans):
    return [{k: s[k] for k in ("start", "end", "entity_type")} for s in spans]


def archived_trace(oracle):
    if oracle["candidate_union_covered"] is None:
        return {}
    return {"gold_chars": oracle["gold_chars"], "final_covered": oracle["final_covered"],
            "captured_union": oracle["candidate_union_covered"],
            "by_stage": oracle["stage_covered"]}


def safe_failure(value):
    if not value:
        return None
    for key in ("latency", "memory", "budget", "cancel", "candidate limit", "byte limit", "unavailable", "incomplete"):
        if key in value.lower():
            return key
    return "request_failed"


def add_record(a, b):
    """Sum homogeneous nested integer metrics."""
    for key, value in b.items():
        if isinstance(value, dict):
            add_record(a.setdefault(key, {}), value)
        elif isinstance(value, list):
            a[key] = [x + y for x, y in zip(a.get(key, [0] * len(value)), value, strict=True)]
        else:
            a[key] = a.get(key, 0) + value


class Aggregate:
    def __init__(self):
        self.metrics = {}
        self.failures = Counter()
        self.resources = defaultdict(list)
        self.macro_recall = []
        self.group_ids = set()

    def add(self, row):
        self.failures[row.get("error") or "completed"] += 1
        add_record(self.metrics, row["metrics"])
        for k, value in row.get("resources", {}).items():
            if value is not None:
                self.resources[k].append(value)
        tp, _, fn = row["metrics"]["scores"]["character"]
        if tp + fn:
            self.macro_recall.append(tp / (tp + fn))
        self.group_ids.add(row["cluster"])

    def result(self):
        result = dict(self.metrics)
        result["scores"] = {k: prf(v) for k, v in result.get("scores", {}).items()}
        result["categories"] = {k: {m: prf(v) for m, v in d.items()}
                                for k, d in result.get("categories", {}).items()}
        docs = result.get("documents", {})
        result["positive_full_rate"] = ratio(docs.get("full", 0), docs.get("positive", 0))
        result["negative_mask_rate"] = ratio(docs.get("negative_with_mask", 0), docs.get("negative", 0))
        result["status"] = dict(self.failures)
        result["source_groups"] = len(self.group_ids)
        result["row_macro_positive_recall"] = statistics.fmean(self.macro_recall) if self.macro_recall else None
        result["resources"] = {}
        for key, values in self.resources.items():
            sorted_values = sorted(values)
            result["resources"][key] = {"n": len(values), "median": statistics.median(values),
                                        "p95": sorted_values[(95 * len(values) + 99) // 100 - 1],
                                        "max": sorted_values[-1]}
        return result


def summarize(outputs):
    groups = defaultdict(Aggregate)
    for row in outputs:
        suite, lang = row["suite"], row["lang"]
        domain = DOMAINS.get(suite, DOMAINS.get(policy(suite), "fictional"))
        keys = [(suite, "*"), (suite, lang)]
        if suite in PRIMARY:
            keys.append((domain + ":" + suite, "*"))
        for a, b in keys:
            groups[(a, b, "end_to_end")].add(row)
            if not row["error"]:
                groups[(a, b, "completed")].add(row)
    return {"/".join(k): v.result() for k, v in groups.items()}


def export_record(row, prediction, error, *, metrics=None, resources=None, traces=None):
    metadata = {k: row[k] for k in ("id", "cluster", "suite", "lang")}
    return {**metadata, "error": error, "prediction": prediction, "metrics": metrics or score(row, prediction),
            "resources": resources or {}, "trace": traces or {}}


def replay(args, archive, selected):
    reports = {}
    for name in args.runs:
        plan = args.study / "plans" / f"{name}.jsonl"
        with plan.open() as f:
            planned = {x["id"] for x in rows(f) if x["id"] in selected}
        dest = args.output / f"replay-{name}.jsonl"
        done = {x["id"] for x in checkpoint_rows(dest)}
        if not done <= planned:
            raise ValueError("Checkpoint contains a row outside the selected plan")
        saved = predictions_from(archive, name, planned - done)
        with plan.open() as f, dest.open("a", encoding="utf-8", buffering=1) as out:
            for row in rows(f):
                if row["id"] not in planned or row["id"] in done:
                    continue
                if row["suite"] == "tab":
                    row["annotator_masks"] = tab_annotators(args.study / "downloads/tab.json")[row["id"]]
                item = saved.get(row["id"])
                error = safe_failure(item["error"]) if item else "missing_from_archive"
                pred = item["pred"] if item and not error else []
                report = export_record(row, pred, error, metrics=score(row, pred, item["scores"] if item and not error else None),
                                       resources={k: item[k] for k in ("ms", "rss_mib", "model_calls")} if item else None,
                                       traces={"v1_captured": archived_trace(item["oracle"])} if item and not error else None)
                add_record(report["metrics"], {"trace": report["trace"]})
                out.write(encoded(report) + "\n")
                done.add(row["id"])
        reports[name] = summarize(checkpoint_rows(dest))
        print(f"replay {name}: {len(done)}/{len(planned)}", flush=True)
    return reports


def paired(directory, left, right):
    """Compare matching complete requests and report the excluded pairs."""
    metrics = ("character", "alnum", "corrected_exact")
    mention_keys = ("full", "exact_range", "digits_missed", "alnum_missed", "fragmented")

    def requirements(row):
        scores = row["metrics"]["scores"]
        direct = row["metrics"]["mentions"].get("DIRECT_CODE")
        result = {k: scores[k] for k in metrics}
        if direct:
            result["DIRECT_CODE"] = {k: direct.get(k, 0) for k in mention_keys}
        return row["error"], result

    by_id = {r["id"]: requirements(r) for r in checkpoint_rows(directory / f"{left}.jsonl")}
    groups = defaultdict(dict)
    for row in checkpoint_rows(directory / f"{right}.jsonl"):
        if row["id"] not in by_id:
            continue
        a_error, a = by_id[row["id"]]
        b_error, b = requirements(row)
        for stratum in {row["suite"] + "/*", row["suite"] + "/" + row["lang"]}:
            report = groups[stratum]
            report["pairs"] = report.get("pairs", 0) + 1
            if a_error or b_error:
                report["incomplete_pairs"] = report.get("incomplete_pairs", 0) + 1
                continue
            add_record(report.setdefault("left", {}), a)
            add_record(report.setdefault("right", {}), b)
    for report in groups.values():
        a, b = report.get("left", {}), report.get("right", {})
        differences = {}
        for k in a.keys() & b.keys():
            if k == "DIRECT_CODE":
                differences[k] = {c: b[k][c] - value for c, value in a[k].items()}
            else:
                a[k], b[k] = prf(a[k]), prf(b[k])
                differences[k] = {m: b[k][m] - a[k][m] for m in ("f1", "recall", "precision")
                                  if a[k][m] is not None and b[k][m] is not None}
        report["delta"] = differences
    return groups


def paired_codes(args, left, right):
    def read(name):
        return {r["id"]: r["prediction"] for r in checkpoint_rows(args.output / f"{name}.jsonl")
                if r["suite"] == "tab" and not r["error"]}

    a, b = read(left), read(right)
    totals, category_transitions = Counter(), Counter()
    with (args.study / "prepared.jsonl").open() as f:
        for row in rows(f):
            key = row["id"]
            if key not in a or key not in b:
                continue
            left_mask, right_mask = [union((p["start"], p["end"]) for p in values) for values in (a[key], b[key])]
            gold = {(g["start"], g["end"]) for g in row["gold"]
                    if g["type"] == "CODE" and g["identifier"] == "DIRECT"}
            for bounds in gold:
                target = [bounds]
                full_left, full_right = (char_counts(target, mask)[2] == 0 for mask in (left_mask, right_mask))
                digits_left, digits_right = (char_counts(target, mask, row["text"], str.isdecimal)[2]
                                             for mask in (left_mask, right_mask))
                totals["mentions"] += 1
                totals["newly_full"] += full_right and not full_left
                totals["lost_full"] += full_left and not full_right
                totals["more_digits_visible"] += digits_right > digits_left
                totals["fewer_digits_visible"] += digits_right < digits_left
                if full_right != full_left:
                    start, end = bounds
                    types = ["+".join(sorted({p["entity_type"] for p in scope
                                               if p["start"] < end and p["end"] > start})) or "(none)"
                             for scope in (a[key], b[key])]
                    category_transitions[" -> ".join(types)] += 1
    return {"counts": dict(totals), "category_transitions": dict(category_transitions)}


def package(directory, files):
    temp = directory / "sanitized.zip.tmp"
    with ZipFile(temp, "w", compression=ZIP_DEFLATED, compresslevel=3) as archive:
        for name in files:
            archive.write(directory / name, name)
    temp.replace(directory / "sanitized.zip")


def native_tab(args, outputs, *, predictions=None):
    missing = [name for name in ("en_core_web_md", "intervaltree", "numpy", "pandas", "spacy", "tqdm")
               if importlib.util.find_spec(name) is None]
    if missing or not args.tab_evaluator:
        return {"status": "unavailable" if missing else "evaluator_not_selected", "missing": missing}
    if digest(args.tab_evaluator) != TAB_EVALUATOR_SHA256:
        raise ValueError("The TAB evaluator differs from the pinned source")
    # The known evaluator executes only against local approved artifacts.
    sys.path.insert(0, str(ENGINE))
    from veil_engine.service import offline
    offline()
    official = runpy.run_path(str(args.tab_evaluator.resolve()))
    weighted = None
    weights = getattr(args, "tab_weights", None)
    if weights:
        if any(not (weights / name).is_file() or digest(weights / name) != checksum
               for name, checksum in TAB_WEIGHT_FILES.items()):
            raise ValueError("Use the pinned BERT snapshot for official TAB weighting")
        import torch
        from transformers import BertForMaskedLM, BertTokenizerFast

        # The upstream constructor resolves the model through the Hub. Use its
        # unchanged scoring methods with a caller-supplied, local safetensors snapshot.
        class OfflineWeights(official["BertTokenWeighting"]):
            def __init__(self, path):
                self.max_segment_size = 100
                self.device = "cpu"
                self.tokeniser = BertTokenizerFast.from_pretrained(path, local_files_only=True)
                self.model = BertForMaskedLM.from_pretrained(
                    path, local_files_only=True, use_safetensors=True).eval()

            def get_weights(self, text, spans):
                with torch.inference_mode():
                    return super().get_weights(text, spans) if spans else []

        weighted = OfflineWeights(weights.resolve())
    source = args.study / "downloads/tab.json"
    gold = official["GoldCorpus"](str(source))
    by_key = {sha256(("tab|" + str(doc_id)).encode()).hexdigest()[:24]: doc_id
              for doc_id in gold.documents}
    measures = {}
    for name in outputs:
        if predictions is None:
            matches = {r["id"]: [(s["start"], s["end"]) for s in r["prediction"]]
                       for r in checkpoint_rows(args.output / f"{name}.jsonl") if r["suite"] == "tab"}
        else:
            matches = predictions[name]
        if not matches:
            continue
        # Both complete results and absent requests use the same 127 targets.
        docs = [official["MaskedDocument"](doc_id, matches.get(key, [])) for key, doc_id in by_key.items()]
        measures[name] = {
            "ER_di": gold.get_entity_recall(docs, True, False),
            "ER_qi": gold.get_entity_recall(docs, False, True),
            "token_precision": gold.get_precision(docs, official["UniformTokenWeighting"]()),
            "planned_documents": len(docs), "recorded_documents": len(matches),
        }
        if weighted is not None:
            measures[name]["weighted_token_precision"] = gold.get_precision(docs, weighted)
    return {"status": "official", "revision": TAB_EVALUATOR_REVISION, "sha256": TAB_EVALUATOR_SHA256,
            "weighting": "local_bert" if weighted is not None else "uniform_only",
            "weights_revision": TAB_WEIGHT_REVISION if weighted is not None else None,
            "runs": measures}


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--quick", action="store_const", dest="mode", const="quick", help="small stratified replay; all TAB rows")
    modes.add_argument("--full", action="store_const", dest="mode", const="full", help="all rows in the frozen evaluation archive")
    parser.add_argument("--study", required=True, type=Path, help="read-only unpacked private study directory")
    parser.add_argument("--archive", required=True, type=Path, help="frozen v1 report ZIP")
    parser.add_argument("--output", required=True, type=Path, help="new private results directory, or matching checkpoint")
    parser.add_argument("--runs", nargs="+", choices=tuple(f"{p}-{k}" for p, ks in (
        ("p2", ("combined", "legacy", "horizon", "nym", "rules")),
        ("p3", ("combined", "legacy", "horizon", "nym", "rules", "context", "taxonomy", "learned",
                "learned-context", "reverse-context"))) for k in ks), default=CORE_RUNS)
    parser.add_argument("--no-replay", action="store_true", help="skip replay for a live-only run")
    parser.add_argument("--live", nargs="+", choices=PROFILES, default=[], help="run isolated offline profile(s)")
    parser.add_argument("--panel", choices=("all", "tab", "fictional", "development", "pilot", "stress"), default="pilot")
    parser.add_argument("--audit", type=Path, help="local Phase 3 fictional-audit ZIP")
    parser.add_argument("--development-root", type=Path, help="local external benchmark root with MAPA validation")
    parser.add_argument("--tab-evaluator", type=Path, help="pinned local official TAB evaluation.py")
    parser.add_argument("--tab-weights", type=Path, help="optional local BERT safetensors snapshot for official weighting")
    parser.add_argument("--entities", choices=SELECTIONS, default="all", help="actual enabled entities during detection")
    parser.add_argument("--trace", action="store_true", help="measure upstream evidence; timings include trace overhead")
    parser.add_argument("--rss-mib", type=int, default=3072, help="worker RSS cap (MiB)")
    parser.add_argument("--request-seconds", type=int, default=25)
    parser.add_argument("--load-seconds", type=int, default=60, help="cold model/profile load timeout")
    parser.add_argument("--wall-seconds", type=int, default=900, help="wall time per profile per invocation")
    parser.add_argument("--invocations", type=int, default=1500, help="engine component/inference calls per request")
    args = parser.parse_args()
    if (not 512 <= args.rss_mib <= 8192 or not 1 <= args.request_seconds <= 120
            or not 1 <= args.load_seconds <= 120 or not 1 <= args.wall_seconds <= 3600
            or not 10 <= args.invocations <= 5000):
        parser.error("Invalid resource limits")
    if args.trace and (not args.live or any(n.startswith("p3-") for n in args.live)):
        parser.error("Tracing requires current source live profiles")
    if args.panel == "development" and not args.development_root:
        parser.error("Development panel needs --development-root")
    if args.no_replay and not args.live:
        parser.error("Select replay or at least one live profile")
    return args


def main(args):
    if os.name != "posix":
        raise SystemExit("The historical replay runner requires Linux. Use evaluation.phase7 on Windows.")
    import fcntl

    os.umask(0o077)
    read_only_roots = [args.study, args.development_root, args.archive.parent / "veil-pii-research"]
    if any(args.output.resolve().is_relative_to(root.resolve()) for root in read_only_roots if root):
        raise ValueError("Use a new results directory outside the frozen study")
    private_directory(args.output)
    if args.live and host_memory()["MemAvailable"] < args.rss_mib + 512:
        raise ValueError("Insufficient available RAM for the selected RSS cap")
    with (args.output / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        evaluate(args)


def evaluate(args):
    with ZipFile(args.archive) as archive:
        manifest = identity(args, archive)
        selected = cohort(args.study / "prepared.jsonl", args.mode)
        args.runs = [] if args.no_replay else list(dict.fromkeys(args.runs))
        args.live = list(dict.fromkeys(args.live))
        manifest.update(mode=args.mode, runs=args.runs,
                        plan_sha256={name: digest(args.study / "plans" / f"{name}.jsonl") for name in args.runs},
                        cohort_sha256=sha256(encoded(selected).encode()).hexdigest(),
                        cohort_role="exposed_regression", calibration=None, independent_holdout=None,
                        tab_evaluator_sha256=digest(args.tab_evaluator) if args.tab_evaluator else None,
                        iahlt_inventory=iahlt_inventory(args.study / "downloads" / "arabic.jsonl"))
        if manifest["tab_evaluator_sha256"] not in {None, TAB_EVALUATOR_SHA256}:
            raise ValueError("The TAB evaluator differs from the pinned source")
        live_config = {"study": str(args.study.resolve()), "panel": args.panel,
                       "audit": str(args.audit.resolve()) if args.audit else None,
                       "development": str(args.development_root.resolve()) if args.development_root else None}
        chosen = pick_live(live_config, selected, quick=args.mode == "quick", panel=args.panel, seed=SEED) if args.live else {}
        if args.live:
            environment = verify_live_inputs(args, manifest)
            runtime = {k: v for k, v in environment.items() if k not in {"host_memory_mib", "available_disk_mib"}}
            manifest["live"] = {"profiles": args.live, "panel": args.panel, "entities": args.entities,
                                "traced": args.trace, "rss_mib": args.rss_mib, "invocations": args.invocations,
                                "request_seconds": args.request_seconds, "load_seconds": args.load_seconds,
                                "row_ids_sha256": sha256(encoded(chosen).encode()).hexdigest(),
                                "audit_sha256": digest(args.audit) if args.audit else None,
                                "mapa_validation_sha256": digest(args.development_root / "MAPA/validation.jsonl")
                                if args.development_root else None, "runtime": runtime}
        bind_checkpoint(args.output / "manifest.json", manifest)
        write_json(args.output / "cohort.json", {"archive": list(selected.values()), "live": list(chosen.values())})
        reports = replay(args, archive, selected)
        aligned_context = {
            name: json.loads(archive.read(member))
            for name in args.runs
            if (member := f"runs/{name}/context-projected-to-sentences.json") in archive.namelist()
        }
        live = run_profiles(args, manifest, live_config, chosen) if args.live else {}
    candidates = [("replay-p2-combined", "replay-p3-combined"),
                  ("replay-p3-combined", "replay-p3-context"), ("replay-p3-combined", "live-exact"),
                  ("replay-p3-rules", "live-rules"), ("live-p3-rules", "live-rules"),
                  ("live-p3-exact", "live-exact"), ("live-nym", "live-nym-legacy"),
                  ("live-horizon", "live-horizon-legacy"), ("live-exact", "live-exact-legacy")]
    outputs = [*(f"replay-{name}" for name in args.runs), *(f"live-{name}" for name in args.live)]
    comparisons = {f"{b} minus {a}": paired(args.output, a, b) for a, b in candidates
                   if a in outputs and b in outputs}
    direct_pairs = [(a, b) for a, b in candidates if a in outputs and b in outputs
                    and "legacy" not in a and "legacy" not in b]
    direct_transitions = {f"{b} minus {a}": paired_codes(args, a, b) for a, b in direct_pairs}
    write_json(args.output / "summary.json", {"replay": reports, "live": live, "paired": comparisons,
                                             "direct_code_transitions": direct_transitions,
                                             "v1_context_projected_to_mapa_sentences": aligned_context,
                                             "native_tab": native_tab(args, outputs)})
    files = ["manifest.json", "cohort.json", "summary.json", *(f"{name}.jsonl" for name in outputs)]
    if args.live:
        write_json(args.output / "environment.json", environment)
        files.append("environment.json")
    package(args.output, files)


if __name__ == "__main__":
    main(parse_args())
