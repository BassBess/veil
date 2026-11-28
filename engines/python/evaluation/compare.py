"""Paired offline evaluation against Phase 1 or the working engine."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
from statistics import median, quantiles
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

DEVELOPMENT = [
    ("en", "card-compact", "Payment card: 4111111111111111.", [("CREDIT_CARD", "4111111111111111")]),
    ("en", "card-spaces", "Payment card: 4111 1111 1111 1111.", [("CREDIT_CARD", "4111 1111 1111 1111")]),
    ("en", "card-hyphens", "Payment card: 4111-1111-1111-1111.", [("CREDIT_CARD", "4111-1111-1111-1111")]),
    ("en", "ipv4", "Client IP: 192.168.1.105.", [("IP_ADDRESS", "192.168.1.105")]),
    ("en", "email", "Email: adam@example.com.", [("EMAIL_ADDRESS", "adam@example.com")]),
    ("en", "protected-fields", "Name: Mira Vale; Passport: AB1234567; Password: A7!maple2026; PIN: 4832.",
     [("PERSON", "Mira Vale"), ("PASSPORT", "AB1234567"), ("PASSWORD", "A7!maple2026"), ("PIN", "4832")]),
    ("fr", "french", "Passeport : FR9876543 ; courriel : lea@example.com.",
     [("PASSPORT", "FR9876543"), ("EMAIL_ADDRESS", "lea@example.com")]),
    ("es", "spanish", "Contraseña: L7!eclipse4; pasaporte: ES1234567.",
     [("PASSWORD", "L7!eclipse4"), ("PASSPORT", "ES1234567")]),
    ("ar", "arabic", "بطاقة: ٤١١١ ١١١١ ١١١١ ١١١١؛ رقم جواز السفر: AB1234567",
     [("CREDIT_CARD", "٤١١١ ١١١١ ١١١١ ١١١١"), ("PASSPORT", "AB1234567")]),
    ("en", "mixed", "🧭 بريد: layla@example.com؛ IPv6: 2001:db8::105; MAC: 02:33:44:55:66:77.",
     [("EMAIL_ADDRESS", "layla@example.com"), ("IP_ADDRESS", "2001:db8::105"), ("MAC_ADDRESS", "02:33:44:55:66:77")]),
    ("en", "negatives", "Build 4111-1111-1111-1112 failed. Version 999.168.1.105.", []),
]


def fixtures():
    for lang, identifier, text, labels in DEVELOPMENT:
        yield {"id": identifier, "lang": lang, "text": text, "gold": [
            {"type": category, "start": text.index(value), "end": text.index(value) + len(value)}
            for category, value in labels]}


def heldout(paths, per_language):
    for path in paths:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        for language in ("en", "fr", "es", "ar"):
            selected = (row for row in rows if row.get("split") == "heldout" and row["lang"] == language)
            yield from sorted(selected, key=lambda row: hashlib.sha256(row["id"].encode()).digest())[:per_language]


def score(truth, found):
    matched = len(truth & found)
    return [matched, len(found) - matched, len(truth) - matched]


def prf(triple):
    tp, fp, fn = triple
    return {"precision": tp / max(tp + fp, 1), "recall": tp / max(tp + fn, 1),
            "f1": 2 * tp / max(2 * tp + fp + fn, 1), "tp": tp, "fp": fp, "fn": fn}


def classification_label(category, gold):
    category = category.removeprefix("CUSTOM_")
    families = {"GIVEN_NAME": "PERSON", "FAMILY_NAME": "PERSON", "CITY": "LOCATION",
                "COUNTRY": "LOCATION", "STATE_PROVINCE": "LOCATION", "DATE_OF_BIRTH": "DATE_TIME",
                "PASSPORT": "ID_NUMBER", "NATIONAL_ID": "ID_NUMBER", "DRIVER_LICENSE": "ID_NUMBER",
                "GOVERNMENT_ID": "ID_NUMBER", "MEDICAL_RECORD_NUMBER": "ID_NUMBER", "SSN": "ID_NUMBER"}
    parent = families.get(category)
    return parent if parent in gold and category not in gold else category


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Directory containing veil_engine")
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--dependencies", type=Path)
    parser.add_argument("--mode", choices=["legacy", "rules", "horizon", "nym", "combined"], required=True)
    parser.add_argument("--data", nargs="*", type=Path, default=[])
    parser.add_argument("--per-language", type=int, default=12)
    parser.add_argument("--examples", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(args.source.resolve()))
    if args.dependencies:
        sys.path.append(str(args.dependencies.resolve()))
    from veil_engine.service import Engine, offline
    from veil_engine.model_store import Store
    from veil_engine.controller import memory_bytes
    offline()

    with TemporaryDirectory(prefix="veil-eval-") as sandbox:
        root = Path(sandbox)
        with sqlite3.connect((args.library.resolve() / "engine.sqlite3").as_uri() + "?mode=ro", uri=True) as source:
            previous_version = source.execute("PRAGMA user_version").fetchone()[0]
            old_models = {key: json.loads(data) for key, data in source.execute("SELECT id,data FROM models")}
            old_profiles = source.execute("SELECT id,data FROM profiles ORDER BY id").fetchall()
            old_active = source.execute("SELECT profile_id FROM active").fetchone()
            with sqlite3.connect(root / "engine.sqlite3") as target:
                source.backup(target)
        shutil.copytree(args.library / "models", root / "models", copy_function=shutil.copyfile)
        engine = Engine(Store(root))
        assert engine.store.db.execute("SELECT id,data FROM profiles ORDER BY id").fetchall() == old_profiles
        assert engine.profiles.active_id() == (old_active[0] if old_active else None)
        for model in engine.store.installed():
            old = old_models[model["id"]]
            assert model["files"] == old["files"]
            assert [spec.get("labels") for spec in model.get("adapter_candidates", [])] == [
                spec.get("labels") for spec in old.get("adapter_candidates", [])]
        assert len(engine.store.installed()) == len(old_models)
        for _, data in old_profiles:
            engine.profiles.validate(json.loads(data))
        print(json.dumps({"catalog": {"source_schema": previous_version,
                                    "opened_schema": engine.store.db.execute("PRAGMA user_version").fetchone()[0],
                                    "models": len(old_models), "profiles": len(old_profiles),
                                    "active_preserved": True}}))
        engine.profiles.activate(None)
        candidates = {}
        for model in engine.store.installed():
            name = model["name"].lower()
            for key in ("horizon", "nym"):
                if key in name:
                    if key == "nym" and not any("int8/" in path for path in model["files"]):
                        continue
                    candidates[key] = model["id"]
        scope = {"legacy": [], "rules": [], "horizon": ["horizon"], "nym": ["nym"], "combined": ["horizon", "nym"]}[args.mode]
        if args.mode != "legacy":
            recipe = {"schema": 1, "name": "Benchmark", "policy": "static", "budget": {}, "legacy_nlp": False,
                      "languages": ["en", "fr", "es", "ar"], "steps": [
                          {"component": "model:" + candidates[key], "capability": "span_detection"} for key in scope
                      ] + [{"component": "exact-span", "capability": "detection_fusion"},
                           {"component": "veil-ranking", "capability": "entity_ranking"}]}
            engine.profiles.activate(engine.profiles.save(recipe)["id"])
        results = {}
        for suite, rows in (("development", list(fixtures())), ("heldout", list(heldout(args.data, args.per_language)))):
            exact = [0, 0, 0]
            char = [0, 0, 0]
            counts = Counter()
            latency, rss, errors, reconciliation = [], [], [], []
            for row in rows:
                text = row["text"]
                start = perf_counter()
                try:
                    result = engine.dispatch({"action": "detect", "text": text, "language": row["lang"]})
                except ValueError as error:
                    errors.append({"id": row["id"], "reason": str(error)})
                    continue
                latency.append((perf_counter() - start) * 1000)
                rss.extend(m["memory_bytes"] for m in engine.last_run["metrics"] if m["memory_bytes"] is not None)
                reconciliation.append(sum(m["latency_ms"] for m in engine.last_run["metrics"]
                                          if m["component"] == "span-reconciliation"))
                counts["model_calls"] += sum(m["model_calls"] for m in engine.last_run["metrics"])
                found = {(item["start"], item["end"]): item["entity_type"] for item in result["detections"]}
                truth = {(item["start"], item["end"]): item["type"] for item in row["gold"]}
                if args.examples and suite == "development":
                    print(json.dumps({"example": row["id"], "detections": [(code, text[a:b]) for (a,b), code in found.items()]}, ensure_ascii=False))
                support = set(truth.values())
                for i, number in enumerate(score(set(truth), set(found))):
                    exact[i] += number
                expected_chars = {i for a, b in truth for i in range(a, b)}
                found_chars = {i for a, b in found for i in range(a, b)}
                for i, number in enumerate(score(expected_chars, found_chars)):
                    char[i] += number
                counts["documents"] += 1
                counts["sensitive_documents"] += bool(expected_chars)
                counts["complete_sensitive_documents"] += bool(expected_chars and expected_chars <= found_chars)
                counts["exact_boundaries"] += len(set(truth) & set(found))
                counts["correct_categories_on_exact"] += sum(classification_label(found[key], support) == truth[key]
                                                            for key in set(truth) & set(found))
                for a, b in truth:
                    overlap = sum(left < b and a < right for left, right in found)
                    covered = sum(i in found_chars for i in range(a, b))
                    counts["gold_spans"] += 1
                    counts["partial_spans"] += 0 < covered < b - a
                    counts["fragmented_spans"] += overlap > 1
                counts["spans_crossing_multiple_gold"] += sum(sum(a < right and left < b for left, right in truth) > 1 for a, b in found)
            results[suite] = {"exact": prf(exact), "character": prf(char), "counts": dict(counts), "errors": errors,
                              "median_ms": median(latency) if latency else None,
                              "p95_ms": quantiles(latency, n=20, method="inclusive")[-1] if len(latency) >= 2 else None,
                              "max_sampled_rss_mib": max(rss or [memory_bytes() or 0]) / 1024**2,
                              "median_reconciliation_ms": median(reconciliation) if reconciliation else None,
                              "p95_reconciliation_ms": quantiles(reconciliation, n=20, method="inclusive")[-1]
                              if len(reconciliation) >= 2 else None}
        print(json.dumps({"mode": args.mode, "results": results}, ensure_ascii=False))


if __name__ == "__main__":
    main()
