"""Compare true spreadsheet cell boundaries with flattened-column inference."""

import argparse
import csv
from io import BytesIO, StringIO
from pathlib import Path

from openpyxl import Workbook

from evaluation.phase7 import run_one, setup_profiles, write_report
from evaluation.phase7_candidates import column_ids
from veil_engine.components import Request
from veil_engine.spreadsheet_ids import SpreadsheetStaffIds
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
    request = Request(parsed["text"], language, frozenset({"EMPLOYEE_ID"}), [],
                      lambda: None, None, structure=parsed["structure"])
    return {(row["start"], row["end"], row["entity_type"])
            for row in SpreadsheetStaffIds().detect(request)}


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
    observations = {name: [] for name in ("v1", "v1+flat-columns", "v1+true-cells", "v1+app-reviewed-cells")}
    alternatives = 0
    with Store(args.catalog) as store, ModelSessions() as sessions:
        registry = algorithms()
        profiles, _ = setup_profiles(store, registry)
        base = profiles["v1"]
        from veil_engine.profiles import validate_profile
        cell_profile = validate_profile({**{k: v for k, v in base.items() if k != "recipe"},
            "name": "v1 + spreadsheet staff IDs",
            "steps": [{"component": "spreadsheet-staff-ids-v1", "capability": "span_detection"}, *base["steps"]]},
            store, registry)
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
                        for key, additions in zip(tuple(observations)[:3], (set(), flat, true), strict=True):
                            result = measure(row, additions | baseline, quick, "challenge")
                            result.update(error=error, ms=elapsed, memory=ram, cpu=0)
                            observations[key].append(result)
                        actual, _, elapsed, ram, error = run_one(row, cell_profile, store, sessions, registry,
                                                                 structure=parsed["structure"])
                        proposals = {(h["start"], h["end"], h.get("suggested_entity_type", h["entity_type"]))
                                     for h in actual}
                        eligible = {(h["start"], h["end"], h["entity_type"]) for h in actual
                                    if not h.get("requires_review")}
                        if not error and eligible != quick:
                            raise ValueError("Spreadsheet review changed quick-processing spans")
                        alternatives += sum("suggested_entity_type" in h for h in actual)
                        result = measure(row, proposals, eligible, "challenge")
                        result.update(error=error, ms=elapsed, memory=ram, cpu=0)
                        observations["v1+app-reviewed-cells"].append(result)
    results = {key: summarize(items) for key, items in observations.items()}
    for run in results.values():
        for key in ("cpu_seconds", "first_ms", "warm_median_ms", "warm_p95_ms", "sampled_process_bytes"):
            run.pop(key)
    write_report(args.output, {"status": "complete", "cohort": "matched fictional table controls",
                               "runs": results, "alternatives_offered": alternatives})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args())
