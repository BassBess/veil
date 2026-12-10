"""Run each live profile in an isolated, supervised offline process."""
from collections import Counter, defaultdict
from contextlib import nullcontext
from hashlib import sha256
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import selectors
import shutil
import subprocess
import sys
import tempfile
import time

from realworld_cohort import audit_rows, mapa_development, reference_fixtures, stress_fixture, tab_annotators
from realworld_metrics import GOLD_MAPS, PREDICTION_MAPS, char_counts, covered_length, intersect, policy, union

PROFILES = {
    "rules": ((), False, False),
    "legacy": ((), True, False),
    "nym": (("nym",), False, False),
    "horizon": (("horizon",), False, False),
    "exact": (("horizon", "nym"), False, False),
    "context": (("horizon", "nym"), False, True),
    "nym-legacy": (("nym",), True, False),
    "horizon-legacy": (("horizon",), True, False),
    "exact-legacy": (("horizon", "nym"), True, False),
    "p3-exact": (("horizon", "nym"), False, False),
    "p3-rules": ((), False, False),
}
SELECTIONS = {
    "all": None,
    "ner": ["PERSON", "GIVEN_NAME", "FAMILY_NAME", "ORGANIZATION", "LOCATION", "CITY", "STATE_PROVINCE", "COUNTRY"],
    "none": [],
}
THREADS = {"OMP_NUM_THREADS": "2", "MKL_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1",
           "TOKENIZERS_PARALLELISM": "false", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0", "PYTHONUTF8": "1"}
MAX_FRAME = 8 * 1024**2


def private_input(config):
    from realworld import rows
    study = Path(config["study"])
    requested = config["panel"]
    if requested in {"all", "tab", "pilot"}:
        with (study / "prepared.jsonl").open() as f:
            for row in rows(f):
                if requested in {"all", "pilot"} or row["suite"] == "tab":
                    if row["suite"] == "tab":
                        row["annotator_masks"] = tab_annotators(study / "downloads/tab.json")[row["id"]]
                    yield row
    if requested in {"all", "fictional", "pilot"}:
        yield from reference_fixtures()
        if config["audit"]:
            yield from audit_rows(Path(config["audit"]))
    if requested == "stress":
        yield stress_fixture()
    if config["development"] and requested in {"all", "pilot", "development"}:
        yield from mapa_development(Path(config["development"]), study / "prepared.jsonl")


def pick_live(config, config_ids, *, quick, panel, seed):
    candidates = defaultdict(list)
    for row in private_input(config):
        suite = row["suite"]
        strata = [g["type"] for g in row["gold"]]
        if panel == "pilot" and not suite.startswith("fictional"):
            if suite == "tab":
                strata = ["direct_code" if any(g["type"] == "CODE" and g["identifier"] == "DIRECT"
                                               for g in row["gold"]) else "other"]
            else:
                strata = sorted({t for t in strata if t in {"LOCATION", "ORGANIZATION", "PERSON"}})
        elif not suite.startswith("fictional") and suite != "mapa-validation" and row["id"] not in config_ids:
            continue
        else:
            strata = [bool(strata)]
        meta = {k: row[k] for k in ("id", "cluster", "lang", "suite")}
        meta["positive"] = bool(row["gold"])
        meta["role"] = "development" if suite == "mapa-validation" else "exposed_regression"
        rank = sha256((seed + row["id"]).encode()).digest()
        for stratum in strata or [False]:
            candidates[(suite, row["lang"], stratum)].append((rank, meta))
    result = {}
    for (suite, _, _), items in candidates.items():
        if panel == "pilot":
            # Keep authored long controls plus a few diagnostic and dev rows.
            limit = 3 if suite == "fictional-reference" else 1
        elif quick and suite == "mapa-validation":
            limit = 10
        else:
            limit = len(items)
        for _, meta in sorted(items, key=lambda item: item[0])[:limit]:
            result[meta["id"]] = meta
    return result


def trace_metrics(events, row, predicted):
    """Deduplicate offsets across windows, retaining evidence per component."""
    gold = {(g["start"], g["end"], g["type"]) for g in row["gold"]}
    gc = union(gold)
    mask = union((p["start"], p["end"]) for p in predicted)
    result = {"dropped_events": events.dropped, "stages": {}, "diagnostic": {}}
    stage_ranges = defaultdict(set)
    stage_types = defaultdict(set)
    component_tokens = defaultdict(lambda: defaultdict(set))
    suite = policy(row["suite"])
    gold_map = GOLD_MAPS.get(suite, {})
    pred_map = PREDICTION_MAPS.get(suite, {})
    for event in events.events:
        component, stage, a, b, category, native, score, reason, pos, word, window, alt, alt_score, alt_cat, source = event
        if not 0 <= a < b <= len(row["text"]) or reason in {"special", "empty", "invalid_offset"}:
            continue
        if stage == "token":
            stage_ranges[(component, "tokenizer")].add((a, b))
            component_tokens[component][reason].add((a, b))
            if alt_cat and reason == "native_O":
                stage_ranges[(component, "non_O_alternative_token")].add((a, b))
                stage_types[(component, "non_O_alternative_token")].add((a, b, pred_map.get(alt_cat, alt_cat)))
            if reason == "accepted":
                stage_ranges[(component, "accepted_argmax_token")].add((a, b))
                stage_types[(component, "accepted_argmax_token")].add((a, b, pred_map.get(category, category)))
            continue
        if stage == "core_raw_recognizers" and source:
            stage = f"{stage}:{source}"
        stage_ranges[(component, stage)].add((a, b))
        if category:
            stage_types[(component, stage)].add((a, b, pred_map.get(category, category)))
    result["events"] = len(events.events)
    result["gold_chars"] = covered_length(gc)
    for key, values in stage_ranges.items():
        comp, stage = key
        observed = union(values)
        matching = stage_types[key]
        exact = {(a, b, gold_map.get(k, k)) for a, b, k in gold}
        recovered = union(intersect(gc, observed))
        result["stages"].setdefault(comp, {})[stage] = {
            "unique_ranges": len(values), "covered_gold_chars": covered_length(recovered),
            "candidate_chars": covered_length(observed), "exact_typed_mentions": len(matching & exact),
            "gold_chars_stage_can_add_to_final": covered_length(recovered) - covered_length(intersect(recovered, mask)),
        }
    before = ("pipeline", "before_adjudication")
    after = ("pipeline", "after_adjudication")
    if before in stage_ranges:
        left, right = union(stage_ranges[before]), union(stage_ranges[after])
        lost = covered_length(left) - covered_length(intersect(left, right))
        gold_before = union(intersect(left, gc))
        gold_after = union(intersect(right, gc))
        common_gold = covered_length(intersect(gold_before, gold_after))
        lost_gold = covered_length(gold_before) - common_gold
        result["adjudication_coverage"] = {
            "gold_chars_removed": lost_gold,
            "gold_chars_added": covered_length(gold_after) - common_gold,
            "out_of_annotation_chars_removed": lost - lost_gold,
            "exact_typed_gold_lost": len((stage_types[before] - stage_types[after])
                                         & {(a, b, gold_map.get(k, k)) for a, b, k in gold}),
        }
    for comp, by_reason in component_tokens.items():
        result["diagnostic"][comp] = {}
        by_label = defaultdict(list)
        for a, b, label in gold:
            by_label[label].append((a, b))
        tokenized = union(stage_ranges[(comp, "tokenizer")])
        accepted = union(by_reason["accepted"])
        scored = union(r for reason in ("accepted", "below_threshold") for r in by_reason[reason])
        mapped = union([*scored, *by_reason["disabled_category"]])
        retained = union(stage_ranges[(comp, "adapter_retained")])
        native = union(stage_ranges[(comp, "native_decoded")])
        native_tokens = union([*mapped, *by_reason["ignored_mapping"]])
        for code, g in by_label.items():
            gu = union(g)
            total = covered_length(gu)
            size = lambda rr: covered_length(intersect(gu, rr))
            diagnoses = {f"{reason}_overlap": size(union(ranges)) for reason, ranges in by_reason.items()}
            expected = gold_map.get(code, code)
            typed = union((a, b) for a, b, k in stage_types[(comp, "adapter_retained")] if k == expected)
            typed_tokens = union((a, b) for a, b, k in stage_types[(comp, "accepted_argmax_token")] if k == expected)
            diagnoses.update(gold_chars=total, tokenizer_gap=total - size(tokenized),
                             argmax_native_decoded=size(native), accepted_tokens=size(accepted),
                             retained_any_type=size(retained), retained_right_type=size(typed),
                             alt_token_ceiling=size(union(stage_ranges[(comp, "non_O_alternative_token")])))
            loss = Counter()
            waterfall = (
                ("tokenizer_gap", tokenized), ("native_O", native_tokens), ("ignored_mapping", mapped),
                ("disabled_category", scored), ("below_threshold", accepted), ("mapped_type_mismatch", typed_tokens),
                ("decoding_or_boundaries", typed), ("downstream", mask),
            )
            for mention in g:
                gold_alnum = char_counts([mention], [], row["text"], str.isalnum)[2]
                if not gold_alnum or events.dropped:
                    loss["trace_incomplete"] += 1
                    continue
                first = next((name for name, spans in waterfall if char_counts(
                    [mention], spans, row["text"], str.isalnum)[2]), "retained_and_selected")
                loss[first] += 1
            diagnoses["first_substantive_gap"] = dict(loss)
            result["diagnostic"][comp][code] = diagnoses
    return result


def actual_profile(engine, name, budget):
    networks, legacy, context = PROFILES[name]
    by_name = {"nym": "Wismut/nym-pii-multilingual-small", "horizon": "Horizon-Labs/pii-redactor-small"}
    models = engine.store.installed() if networks else []
    chosen = []
    for key in networks:
        matches = [m for m in models if m["name"].casefold() == by_name[key].casefold()
                   or m["name"].casefold().endswith(by_name[key].split("/")[-1].casefold())]
        if len(matches) != 1:
            raise ValueError("Pinned model missing from the disposable catalog")
        chosen.append(matches[0])
    steps = [{"component": "model:" + m["id"], "capability": "span_detection"} for m in chosen]
    if context:
        steps.extend([{"component": "contextual-regions", "capability": "candidate_generation", "max_candidates": 1024},
                      {"component": "contextual-linear", "capability": "contextual_classification"}])
    steps.extend([{"component": "taxonomy-aware" if context else "exact-span", "capability": "detection_fusion"},
                  {"component": "veil-ranking", "capability": "entity_ranking"}])
    config = {"schema": 1, "name": "Veil offline research", "policy": "static", "legacy_nlp": legacy,
              "languages": ["en", "fr", "es", "ar"], "steps": steps, "budget": budget}
    profile = engine.dispatch({"action": "profile_save", "profile": config})
    engine.dispatch({"action": "profile_activate", "id": profile["id"]})
    details = []
    for model in chosen:
        loaded = engine.sessions.loaded[model["id"]]
        adapters = []
        with loaded.research_adapters() as loaded_adapters:
            for adapter in loaded_adapters.values():
                spec = adapter.spec
                entries = {k: spec[k] for k in (
                    "model", "tokenizer", "inputs", "output", "max_length", "stride", "min_confidence")
                    if k in spec}
                options = adapter.session.get_session_options()
                entries.update(providers=adapter.session.get_providers(),
                               intra_op_threads=options.intra_op_num_threads,
                               inter_op_threads=options.inter_op_num_threads,
                               native_label_count=len(adapter.labels))
                adapters.append(entries)
        details.append({"id": model["id"], "name": model["name"], "version": model["version"], "adapters": adapters})
    return config, details


def peak_mib():
    import resource

    scale = 1024**2 if sys.platform == "darwin" else 1024
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / scale


def worker(job):
    from realworld import encoded, export_record, safe_failure, sanitize_spans

    sys.path.insert(0, job["source"])
    from veil_engine.service import Engine, offline
    from veil_engine.model_store import Store

    traced = job["trace"]
    if traced:
        from veil_engine.research_trace import capture
    else:
        capture = nullcontext

    def send(frame):
        print(encoded(frame), flush=True)

    offline()
    started = time.monotonic()
    engine = Engine(Store(Path(job["library"])))
    profile, models = actual_profile(engine, job["profile"], job["budget"])
    send({"kind": "ready", "profile": profile, "models": models,
          "load_ms": (time.monotonic() - started) * 1000, "peak_rss_mib": peak_mib()})
    wanted = set(job["pending"])
    for row in private_input(job):
        if row["id"] not in wanted:
            continue
        wanted.remove(row["id"])
        send({"kind": "started", "id": row["id"]})
        started = time.monotonic()
        error, predictions, diagnosis = None, [], {}
        with capture() as trace:
            try:
                request = {"action": "detect", "text": row["text"], "language": row["lang"],
                           "entities": SELECTIONS[job["selection"]]}
                outcome = engine.dispatch(request)
                if not engine.last_run or not engine.last_run["complete"]:
                    raise ValueError("incomplete")
                predictions = sanitize_spans(outcome["detections"])
            except Exception as exc:
                error = safe_failure(str(exc)) or "request_failed"
        elapsed = (time.monotonic() - started) * 1000
        if trace is not None and not error:
            diagnosis = {"v2_upstream": trace_metrics(trace, row, predictions)}
        met = (engine.last_run or {}).get("metrics", [])
        memory = [m["memory_bytes"] / 1048576 for m in met if m.get("memory_bytes") is not None]
        record = export_record(row, predictions, error, resources={
            "ms": elapsed, "rss_mib": max(memory, default=None), "worker_peak_rss_mib": peak_mib(),
            "model_calls": sum(m.get("model_calls", 0) for m in met),
        }, traces=diagnosis)
        record["metrics"]["trace"] = diagnosis
        send({"kind": "row", "record": record})
    if wanted:
        raise ValueError("A planned row was unavailable")


def current_rss_mib(pid):
    with Path(f"/proc/{pid}/status").open() as f:
        for ln in f:
            if ln.startswith("VmRSS:"):
                return int(ln.split()[1]) / 1024
    return 0


def frames(proc, args):
    """Supervise even during native model load or an uninterruptible engine call."""
    buffer = bytearray()
    stop = time.monotonic() + args.wall_seconds
    deadline = min(stop, time.monotonic() + args.load_seconds)
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        while True:
            now = time.monotonic()
            if now >= deadline:
                yield {"kind": "stopped", "reason": "wall_time_limit" if now >= stop else "worker_timeout"}
                return
            try:
                rss = current_rss_mib(proc.pid)
            except FileNotFoundError:
                rss = 0
            if rss > args.rss_mib:
                yield {"kind": "stopped", "reason": "worker_rss_limit", "sampled_rss_mib": rss}
                return
            if not selector.select(timeout=min(.1, deadline - now)):
                continue
            chunk = os.read(proc.stdout.fileno(), 65536)
            if not chunk:
                if proc.wait(timeout=2) or buffer:
                    yield {"kind": "stopped", "reason": "worker_exit", "exit_code": proc.returncode}
                return
            buffer.extend(chunk)
            if len(buffer) > MAX_FRAME:
                yield {"kind": "stopped", "reason": "worker_frame_limit"}
                return
            while (end := buffer.find(b"\n")) >= 0:
                frame = json.loads(buffer[:end])
                del buffer[:end + 1]
                if frame["kind"] in {"ready", "started", "row"}:
                    deadline = min(stop, time.monotonic() + args.request_seconds)
                yield frame


def verify_live_inputs(args, manifest):
    from realworld import ENGINE, digest, git
    library = args.study / "frozen-library"
    frozen = manifest["frozen_model_manifest"]
    catalog = library / "engine.sqlite3"
    if digest(catalog) != frozen["catalog_sha256"] or (library / "engine.sqlite3-wal").exists():
        raise ValueError("Frozen model catalog identity differs")
    models = library / "models"
    for name, expected in frozen["models"].items():
        if digest(models / name) != expected:
            raise ValueError("Frozen graph, tokenizer, config or model card differs")
    legacy = {}
    if any(PROFILES[name][1] for name in args.live):
        for package in ("en_core_web_sm", "fr_core_news_sm", "es_core_news_sm"):
            dist = importlib.metadata.distribution(package)
            files = {str(p): digest(dist.locate_file(p)) for p in dist.files or ()
                     if "__pycache__" not in p.parts and p.parts[0].startswith(package)
                     and ".dist-info" not in p.parts[0] and dist.locate_file(p).is_file()}
            legacy[package] = {"version": dist.version, "files": files}
        stanza = ENGINE / "models" / "stanza"
        legacy["stanza"] = {"version": importlib.metadata.version("stanza"), "files": {
            str(p.relative_to(stanza)): digest(p) for p in sorted(stanza.rglob("*"))
            if p.is_file() and p.suffix in {".pt", ".json"}}}
    if any(n.startswith("p3-") for n in args.live):
        commit = manifest["historical_commits"]["p3"]
        snapshot = args.study / "sources" / commit
        prefix = "engines/python/veil_engine/"
        recorded = {}
        for raw in git("ls-tree", "-r", "-z", commit, "--", prefix).split(b"\0"):
            if not raw:
                continue
            identity, name = raw.decode().split("\t", 1)
            recorded[name] = identity.split()[-1]
        actual = set()
        for p in (snapshot / prefix).rglob("*"):
            if not p.is_file() or "__pycache__" in p.parts:
                continue
            name = str(p.relative_to(snapshot))
            data = p.read_bytes()
            actual.add(name)
            blob = b"blob " + str(len(data)).encode() + b"\0" + data
            if recorded.get(name) != __import__("hashlib").sha1(blob).hexdigest():
                raise ValueError("Phase 3 snapshot differs from its pinned Git commit")
        if actual != recorded.keys():
            raise ValueError("Phase 3 snapshot has an unexpected file inventory")
    packages = {}
    for name in ("numpy", "onnx", "onnxruntime", "tokenizers", "spacy", "stanza", "torch"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    return {"threads": THREADS, "runtime_packages": packages, "python": platform.python_version(),
            "kernel": platform.system(), "architecture": platform.machine(), "logical_cpus": os.cpu_count(),
            "legacy_assets": legacy,
            "frozen_artifacts_verified": sorted(frozen["models"]),
            "host_memory_mib": host_memory(),
            "available_disk_mib": shutil.disk_usage(args.output).free // 1048576}


def host_memory():
    with Path("/proc/meminfo").open() as f:
        return {k: int(line.split()[1]) // 1024 for line in f if (k := line.split(":")[0])
                in {"MemTotal", "MemAvailable"}}


def run_profiles(args, manifest, config, chosen):
    from realworld import ENGINE, checkpoint_rows, encoded, export_record, summarize, tree_hash, write_json
    result = {}
    for name in args.live:
        dest = args.output / f"live-{name}.jsonl"
        meta_path = args.output / f"execution-{name}.json"
        done = {r["id"] for r in checkpoint_rows(dest)}
        if not done <= chosen.keys():
            raise ValueError("Checkpoint contains an unknown live row")
        pending = list(chosen.keys() - done)
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
        stopped = None
        if pending:
            with tempfile.TemporaryDirectory(prefix="veil-worker-") as temp:
                isolated = Path(temp)
                frozen = args.study / "frozen-library"
                library = isolated / "library"
                library.mkdir(mode=0o700)
                shutil.copyfile(frozen / "engine.sqlite3", library / "engine.sqlite3")
                (library / "models").symlink_to((frozen / "models").resolve(), target_is_directory=True)
                if name.startswith("p3-"):
                    source = args.study / "sources" / manifest["historical_commits"]["p3"] / "engines/python"
                else:
                    source = isolated / "source"
                    package = source / "veil_engine"
                    shutil.copytree(ENGINE / "veil_engine", package, ignore=shutil.ignore_patterns("__pycache__"))
                    if tree_hash(package)[0] != manifest["source_sha256"]:
                        raise ValueError("Current inference source changed after checkpoint creation")
                job = {**config, "source": str(source.resolve()), "pending": pending, "profile": name,
                       "library": str(library), "trace": args.trace, "selection": args.entities,
                       "budget": {"max_latency_ms": args.request_seconds * 1000, "max_memory_mb": args.rss_mib,
                                  "max_invocations": args.invocations}}
                job_path = isolated / "job.json"
                write_json(job_path, job)
                env = {**os.environ, **THREADS, **{f"XDG_{k}_HOME": str(isolated / k.lower())
                       for k in ("DATA", "CACHE", "STATE", "CONFIG")},
                       "VEIL_STANZA_DIR": str(ENGINE / "models" / "stanza")}
                with dest.open("a", encoding="utf-8", buffering=1) as out, subprocess.Popen(
                        [sys.executable, str(Path(__file__).resolve()), "--worker", str(job_path)],
                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        cwd=isolated, env=env) as proc:
                    active = None
                    try:
                        for frame in frames(proc, args):
                            match frame["kind"]:
                                case "started":
                                    active = frame["id"]
                                case "ready":
                                    meta = frame
                                    write_json(meta_path, meta)
                                case "stopped":
                                    stopped = {**frame, "active_row": active}
                                    print(f"live {name}: {frame['reason']} after {len(done)}/{len(chosen)} rows",
                                          flush=True)
                                case "row":
                                    row = frame["record"]
                                    if row["id"] != active or active in done or active not in chosen:
                                        raise ValueError("Unexpected worker row")
                                    out.write(encoded(row) + "\n")
                                    done.add(active)
                                    active = None
                                    if len(done) % 20 == 0 or len(done) == len(chosen):
                                        print(f"live {name}: {len(done)}/{len(chosen)}", flush=True)
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait()
        def all_records():
            yield from checkpoint_rows(dest)
            if len(done) != len(chosen):
                for row in private_input(config):
                    if row["id"] in chosen and row["id"] not in done:
                        reason = (stopped["reason"] if stopped and stopped["active_row"] == row["id"]
                                  else "missing_live_row")
                        yield export_record(row, [], reason)
        result[name] = {"metrics": summarize(all_records()), "execution": meta, "stop": stopped,
                        "rows_recorded": len(done), "rows_planned": len(chosen)}
    return result


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--worker":
        raise SystemExit(2)
    try:
        worker(json.loads(Path(sys.argv[2]).read_text()))
    except Exception:
        # Third-party errors may contain source data or local paths.
        raise SystemExit(3) from None
