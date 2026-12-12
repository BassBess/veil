import importlib.util
import unittest
from unittest.mock import patch

from veil_engine.document_parser import parse_snapshot


class StructureTests(unittest.TestCase):
    def test_literal_delimiters_and_unicode_have_canonical_cell_offsets(self):
        source = ('Name,Employee ID\r\n"🧪 Mei | North",ZX-12345\r\n'
                  '"two\nlines",ZX-54321\r\n').encode()
        base = parse_snapshot(source, "fixture.csv")
        parsed = parse_snapshot(source, "fixture.csv", include_structure=True)
        self.assertNotIn("structure", base)
        self.assertEqual(base["text"], parsed["text"])
        self.assertEqual([(cell["row"], cell["column"], parsed["text"][cell["start"]:cell["end"]])
                          for cell in parsed["structure"]["cells"]],
                         [(0, 0, "Name"), (0, 1, "Employee ID"),
                          (1, 0, "🧪 Mei | North"), (1, 1, "ZX-12345"),
                          (2, 0, "two lines"), (2, 1, "ZX-54321")])

    def test_csv_cell_rows_continue_across_parser_chunks(self):
        source = ("A,B\n" + "x,y\n" * 505).encode()
        parsed = parse_snapshot(source, "fixture.csv", include_structure=True)
        cells = parsed["structure"]["cells"]
        self.assertEqual(cells[-1]["row"], 505)
        self.assertEqual(parsed["text"][cells[-1]["start"]:cells[-1]["end"]], "y")

    def test_recognized_worksheet_boundaries_do_not_change_text(self):
        from io import BytesIO
        from openpyxl import Workbook

        book = Workbook()
        book.active.title = "One"
        book.active.append(["🧪 A", "B"])
        book.create_sheet("Two").append(["C", "🧪 D"])
        data = BytesIO()
        book.save(data)
        parsed = parse_snapshot(data.getvalue(), "fixture.xlsx", include_structure=True)
        self.assertEqual(parsed["text"], parse_snapshot(data.getvalue(), "fixture.xlsx")["text"])
        self.assertEqual([(cell["table"], parsed["text"][cell["start"]:cell["end"]])
                          for cell in parsed["structure"]["cells"]],
                         [(0, "🧪 A"), (0, "B"), (1, "C"), (1, "🧪 D")])

    def test_truncated_structure_is_explicit(self):
        with patch("veil_engine.document_parser.MAX_STRUCTURED_CELLS", 2):
            parsed = parse_snapshot(b"A,B\nC,D\n", "fixture.csv", include_structure=True)
        self.assertEqual(parsed["text"], "A | B\nC | D")
        self.assertFalse(parsed["structure"]["complete"])
        self.assertEqual(len(parsed["structure"]["cells"]), 2)


@unittest.skipUnless(all(importlib.util.find_spec(name) for name in ("onnx", "onnxruntime", "tokenizers")),
                     "requires optional local semantic research dependencies")
class SemanticModelTests(unittest.TestCase):
    def test_fails_closed_on_ambiguous_or_unowned_external_tensor_metadata(self):
        import onnx
        from evaluation.semantic_models import external_slice

        approved = {"owned.bin": 64}
        valid = [("location", "owned.bin"), ("offset", "16"), ("length", "48")]
        invalid = [
            [("location", "../owned.bin"), *valid[1:]],
            [("location", "C:\\owned.bin"), *valid[1:]],
            [("location", "other.bin"), *valid[1:]],
            [*valid[:2], ("length", "49")],
            [*valid[:2], ("length", "-1")],
            [*valid[:2], ("length", "0")],
            [*valid[:2], ("offset", "48")],
            [*valid, ("basepath", ".")],
        ]
        for entries in (valid, *invalid):
            tensor = onnx.TensorProto(data_location=onnx.TensorProto.EXTERNAL)
            for key, value in entries:
                tensor.external_data.add(key=key, value=value)
            if entries == valid:
                external_slice(tensor, approved)
            else:
                with self.subTest(entries=entries), self.assertRaises(ValueError):
                    external_slice(tensor, approved)

    def test_decode_repairs_illegal_begin_and_end(self):
        import numpy as np
        from evaluation.semantic_models import bioes_path

        logits = np.full((3, 33), -16, dtype=np.float32)
        logits[0, 0] = 2
        logits[0, 2] = 20
        logits[1, 1] = 4
        logits[2, 3] = 6
        logits[2, 2] = 30
        self.assertEqual(bioes_path(logits), [0, 1, 3])

    def test_unrelated_unicode_offsets_are_not_changed_by_residual_mask(self):
        from evaluation.semantic_bench import mask_copy

        self.assertEqual(mask_copy("🌱 Ada\nárbol", {(2, 5, "PERSON")}), "🌱    \nárbol")

    def test_spans_never_bridge_rejected_tokens(self):
        import numpy as np
        from evaluation.semantic_head import extract

        text = "X · ب"
        offsets = [(0, 1), (2, 3), (4, 5)]
        distribution = np.array([[.01, .98, .01], [.95, .02, .03], [.01, .98, .01]])
        self.assertEqual(extract(text, offsets, distribution, .7),
                         {(0, 1, "DIRECT"), (4, 5, "DIRECT")})


class IntegratedSpreadsheetTests(unittest.TestCase):
    def setUp(self):
        from veil_engine.default_recipe import profile_template
        from veil_engine.profiles import DEFAULT_STEPS

        self.profile = profile_template(DEFAULT_STEPS)
        self.profile["legacy_nlp"] = False
        self.profile["languages"] = ["ar"]
        self.profile["steps"].insert(0, {"component": "spreadsheet-staff-ids-v1",
                                         "capability": "span_detection"})
        self.parsed = parse_snapshot(
            'رقمُ الموظف,رمز المنتج\nZX-12345,"🌱 | ZX-12345"\n'.encode(), "fixture.csv",
            include_structure=True)

    def detect(self, categories, structure):
        from veil_engine.pipeline import run_detection

        class Core:
            def detect(self, request):
                return []

        return run_detection(self.parsed["text"], categories, "ar", profile=self.profile, core=Core(),
                             structure=structure)["detections"]

    def test_uses_actual_header_and_unicode_offsets_for_review(self):
        suggestions = self.detect(["EMPLOYEE_ID"], self.parsed["structure"])
        self.assertEqual([(s["text"], s["entity_type"], s["requires_review"]) for s in suggestions],
                         [("ZX-12345", "EMPLOYEE_ID", True)])
        self.assertEqual(suggestions[0]["start"], self.parsed["text"].index("ZX-12345"))
        self.assertEqual(self.detect(["PERSON"], self.parsed["structure"]), [])
        self.assertEqual(self.detect(["EMPLOYEE_ID"], None), [])

    def test_invalid_or_incomplete_cells_are_discarded_as_a_unit(self):
        layout = self.parsed["structure"]
        self.assertEqual(self.detect(["EMPLOYEE_ID"], {**layout, "complete": False}), [])
        cells = [*layout["cells"], {"table": 0, "row": 2, "column": 0, "start": 1, "end": 7}]
        self.assertEqual(self.detect(["EMPLOYEE_ID"], {**layout, "cells": cells}), [])

    def test_identical_generic_id_remains_eligible_and_offers_reviewed_type(self):
        from veil_engine.pipeline import run_detection

        class Core:
            def detect(self, request):
                start = request.text.index("ZX-12345")
                return [{"text": "ZX-12345", "start": start, "end": start + 8,
                         "entity_type": "ID_NUMBER", "confidence": .8}]

        result = run_detection(self.parsed["text"], ["EMPLOYEE_ID", "ID_NUMBER"], "ar", profile=self.profile,
                               core=Core(), structure=self.parsed["structure"])["detections"]
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["entity_type"], "ID_NUMBER")
        self.assertEqual(result[0]["suggested_entity_type"], "EMPLOYEE_ID")
        self.assertFalse(result[0].get("requires_review", False))
