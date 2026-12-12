"""Check source-aligned Word table metadata without changing import or export."""
from collections import Counter, defaultdict
from io import BytesIO

from docx import Document
from docx.oxml.ns import qn

from evaluation.phase7 import write_report
from evaluation.phase7_candidates import column_ids
from evaluation.semantic_structure import FIXTURES, structured_ids
from prepare import ROOT
from veil_engine.document_parser import parse_snapshot
from veil_engine.docx_export import extract_docx


def layout_from_word(document):
    mapped = extract_docx(document)
    tables = {}
    cells = {}
    repeated = set()
    invalid = set()
    for node in mapped.nodes:
        cell = next(node.element.iterancestors(tag=qn("w:tc")), None)
        if cell is None or node.start == node.end:
            continue
        row = cell.getparent()
        table = row.getparent()
        if row.tag != qn("w:tr") or table.tag != qn("w:tbl"):
            continue
        if any(table.iterancestors(tag=qn("w:tbl"))):
            invalid.update(table.iterancestors(tag=qn("w:tbl")))
            continue
        if node.element in repeated:
            invalid.add(table)
        repeated.add(node.element)
        table_id = tables.setdefault(table, len(tables))
        bounds = (row.getparent().findall(qn("w:tr")).index(row),
                  row.findall(qn("w:tc")).index(cell))
        position = (table_id, *bounds)
        if position not in cells:
            cells[position] = {"table": table_id, "row": bounds[0], "column": bounds[1],
                               "start": node.start, "end": node.end}
        else:
            cells[position]["end"] = node.end
    omitted = {tables[t] for t in invalid if t in tables}
    return {"text": mapped.text, "structure": {"complete": not omitted,
            "cells": [c for c in cells.values() if c["table"] not in omitted]}}


def run():
    counts = defaultdict(Counter)
    for language, (header, stock, name, value) in FIXTURES.items():
        for positive in (False, True):
            for pipe in (False, True):
                document = Document()
                document.add_paragraph("Fixture 🧪")
                table = document.add_table(rows=2, cols=2)
                table.cell(0, 0).text = name
                table.cell(0, 1).text = header if positive else stock
                table.cell(1, 0).text = value if pipe else value.split(" | ", 1)[0]
                code = "ZX-23951"
                table.cell(1, 1).text = code
                document.add_paragraph("Stock: ZX-23951.")
                stream = BytesIO()
                document.save(stream)
                parsed = parse_snapshot(stream.getvalue(), "fixture.docx")
                checked = layout_from_word(Document(BytesIO(stream.getvalue())))
                assert checked["text"] == parsed["text"]
                start = parsed["text"].index(code)
                gold = {(start, start + len(code), "EMPLOYEE_ID")} if positive else set()
                true_cell = structured_ids(checked, language)
                flat = {(h["start"], h["end"], h["entity_type"])
                        for h in column_ids(parsed["text"], language, imported=True)}
                for method, prediction in (("flattened", flat), ("xml-cells", true_cell)):
                    counts[method].update(tp=len(gold & prediction), fp=len(prediction - gold),
                                          fn=len(gold - prediction), documents=1)
    # Merged cells may expose the same XML element twice in canonical text.
    book = Document()
    table = book.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Employee ID"
    table.cell(1, 0).merge(table.cell(1, 1)).text = "ZX-23951"
    merged = layout_from_word(book)
    if merged["structure"]["complete"]:
        raise ValueError("Merged cell repetitions require a conservative layout")
    write_report(ROOT / "results/docx-structural-diagnostic.json",
                 {"status": "evaluated", "counts": counts, "merged_cell_abstained": True,
                  "scope": "Research XML mapping on 16 fictional top-level Word tables"})


if __name__ == "__main__":
    run()
