"""Compare true spreadsheet cell boundaries with flattened-column inference."""

import argparse
import csv
from io import BytesIO, StringIO
from pathlib import Path

from openpyxl import Workbook

from evaluation.phase7 import run_one, setup_profiles, write_report
from evaluation.phase7_candidates import CODE, HEADERS, column_ids
from evaluation.semantic_bench import measure, summarize
from veil_engine.components import algorithms
from veil_engine.document_parser import parse_snapshot
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions


FIXTURES = {
    "en": ("Employee ID", "Stock code", "Name", "Ari 🧪 | North"),
    "fr": ("Matricule employé", "Code produit", "Nom", "Émilie 🧪 | Nord"),
    "es": ("Número de empleado", "Código de producto", "Nombre", "Inés 🧪 | Norte"),
    "ar": ("رقم الموظف", "رمز المنتج", "الاسم", "ريم 🧪 | المختبر"),
}


def structured_ids(parsed, language):
    layout = parsed["structure"]
    if not layout["complete"]:
        return set()
    text = parsed["text"]
    headers = set()
    recovered = set()
    for cell in layout["cells"]:
        start, end = cell["start"], cell["end"]
        value = text[start:end]
        key = cell["table"], cell["column"]
        if cell["row"] == 0 and value.strip().casefold() in HEADERS[language]:
            headers.add(key)
        if cell["row"] > 0 and key in headers and CODE.fullmatch(value):
            recovered.add((start, end, "EMPLOYEE_ID"))
    return recovered


def create(rows, kind):
    if kind == "csv":
        output = StringIO(newline="")
        csv.writer(output).writerows(rows)
        return output.getvalue().encode()
    output = BytesIO()
    book = Workbook()
    for row in rows:
        book.active.append(row)
    book.save(output)
    return output.getvalue()


def main(args):
    offline()
    observations = {name: [] for name in ("v1", "v1+flat-columns", "v1+true-cells")}
    with Store(args.catalog) as store, ModelSessions() as sessions:
        registry = algorithms()
        profiles, _ = setup_profiles(store, registry)
        for lang, (header, stock, name, literal) in FIXTURES.items():
            for kind in ("csv", "xlsx"):
                for include_pipe in (False, True):
                    for positive in (False, True):
                        label = header if positive else stock
                        cell = literal if include_pipe else literal.split(" | ", 1)[0]
                        data = create([(name, label), (cell, "ZX-67321"),
                                       ("🧪", "ZX-90216")], kind)
                        parsed = parse_snapshot(data, f"fixture.{kind}", include_structure=True)
                        text = parsed["text"]
                        assert text == parse_snapshot(data, f"fixture.{kind}")["text"]
                        gold = {(text.index(code), text.index(code) + len(code), "EMPLOYEE_ID", "DIRECT")
                                for code in ("ZX-67321", "ZX-90216") if positive}
                        row = {"text": text, "language": lang, "gold": gold}
                        hits, _, elapsed, ram, error = run_one(row, profiles["v1"], store, sessions, registry)
                        baseline = {(hit["start"], hit["end"], hit["entity_type"]) for hit in hits}
                        quick = {(hit["start"], hit["end"], hit["entity_type"]) for hit in hits
                                 if not hit.get("requires_review")}
                        flat = {(hit["start"], hit["end"], hit["entity_type"])
                                for hit in column_ids(text, lang, imported=True)}
                        true = structured_ids(parsed, lang)
                        for key, additions in zip(observations, (set(), flat, true), strict=True):
                            result = measure(row, additions | baseline, quick, "challenge")
                            result.update(error=error, ms=elapsed, memory=ram, cpu=0)
                            observations[key].append(result)
    results = {key: summarize(items) for key, items in observations.items()}
    for run in results.values():
        for key in ("cpu_seconds", "first_ms", "warm_median_ms", "warm_p95_ms", "sampled_process_bytes"):
            run.pop(key)
    write_report(args.output, {"status": "complete", "cohort": "matched fictional table controls",
                               "runs": results})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args())
