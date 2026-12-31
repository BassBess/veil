import csv
from io import BytesIO, StringIO
import unittest
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from veil_engine.document_parser import DocumentError, parse_snapshot
from veil_engine.native_format_export import export_native


class NativeFormatExportTests(unittest.TestCase):
    def apply(self, data, kind, value, alias="[PERSON_001]"):
        source = parse_snapshot(data, f"fixture.{kind}")["text"]
        start = source.index(value)
        replacement = {"start": start, "end": start + len(value),
                       "text": value, "replacement": alias}
        return export_native(data, kind, source, [replacement])

    def test_csv_preserves_occurrences_bom_and_quoted_fields(self):
        data = b'\xef\xbb\xbfName,Notes\r\nMira Vale,"comma, and new\r\nline"\r\nMira Vale,0042\r\n'
        output = self.apply(data, "csv", "Mira Vale")
        self.assertTrue(output.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(list(csv.reader(StringIO(output.decode("utf-8-sig"), newline=""))),
                         [["Name", "Notes"], ["[PERSON_001]", "comma, and new\r\nline"],
                          ["Mira Vale", "0042"]])
        with self.assertRaisesRegex(DocumentError, "formula-like"):
            self.apply(data, "csv", "Mira Vale", "=1+1")

    def test_csv_preserves_quoting_and_record_endings_byte_for_byte(self):
        original = b'\xef\xbb\xbf"Name",Notes\r"Mike","line 1\r\nline 2"\nNora,001'
        expected = original.replace(b"Mike", b"[PERSON_001]")
        self.assertEqual(self.apply(original, "csv", "Mike"), expected)

    def test_utf16_csv_replacement_with_line_breaks_preserves_other_fields(self):
        data = "Name;Code\r\n[PERSON_001];0042\r\n".encode("utf-16")
        restored = "ليلى\r\nNóra"
        output = self.apply(data, "csv", "[PERSON_001]", restored)
        self.assertEqual(output, 'Name;Code\r\n"ليلى\r\nNóra";0042\r\n'.encode("utf-16"))
        with self.assertRaisesRegex(DocumentError, "formula-like"):
            self.apply(data, "csv", "[PERSON_001]", "\t\n=1+1")

    def test_xlsx_replacement_retains_multiline_string_and_style(self):
        workbook = Workbook()
        workbook.active["A1"] = "[PERSON_001]"
        workbook.active["A1"].font = Font(bold=True)
        workbook.active["B1"] = "=LEN(A1)"
        buffer = BytesIO()
        workbook.save(buffer)
        restored = "ليلى\r\nNóra"
        output = self.apply(buffer.getvalue(), "xlsx", "[PERSON_001]", restored)
        sheet = load_workbook(BytesIO(output)).active
        self.assertEqual(sheet["A1"].value, restored)
        self.assertTrue(sheet["A1"].font.bold)
        self.assertEqual(sheet["B1"].value, "=LEN(A1)")

    def test_csv_rejects_a_range_across_two_cells(self):
        with self.assertRaisesRegex(DocumentError, "crosses a cell"):
            self.apply(b"Mira,Vale\n", "csv", "Mira | Vale")

    def test_csv_rejects_ragged_records_across_chunk_boundaries(self):
        for number in (499, 500, 501, 502, 999, 1000, 1001, 1002):
            for newline in (b"", b"\nquoted"):
                with self.subTest(record=number, embedded_newline=bool(newline)):
                    data = b'Mira,"ok' + newline + b'"\n' + b'a,b\n' * (number - 2) + b'c,d,Mira\n'
                    with self.assertRaisesRegex(DocumentError, rf"CSV record {number} has 3 fields; expected 2"):
                        parse_snapshot(data, "fixture.csv")

    def test_csv_whitespace_and_dialect(self):
        data = b"Name\n   \n\nMira\n"
        self.assertEqual(self.apply(data, "csv", "Mira"), b"Name\n   \n\n[PERSON_001]\n")
        self.assertEqual(self.apply(b'Name,Note\nMira,"left;right"\n', "csv", "Mira"),
                         b'Name,Note\n[PERSON_001],"left;right"\n')
        self.assertEqual(self.apply(b'"left;Mira"\n', "csv", "Mira", "right;tail"), b'"left;right;tail"\n')
        data = b"Name;Note\nMira;Other\n"
        self.assertEqual(parse_snapshot(data, "fixture.csv")["text"], "Name | Note\nMira | Other")
        self.assertEqual(self.apply(data, "csv", "Mira"), data.replace(b"Mira", b"[PERSON_001]"))
        with self.assertRaisesRegex(DocumentError, "fresh text or Word"):
            self.apply(b"Name\nMira\n", "csv", "Mira", "+1 555 0100")

    def test_xlsx_rich_text_and_shared_hyperlink_target(self):
        from openpyxl.cell.rich_text import CellRichText, TextBlock
        from openpyxl.cell.text import InlineFont
        from openpyxl.chart import BarChart, Reference

        workbook = Workbook()
        workbook.active.append([12])
        chart = BarChart()
        chart.add_data(Reference(workbook.active, min_col=1, min_row=1, max_row=1))
        workbook.create_chartsheet("Chart").add_chart(chart)
        sheet = workbook.create_sheet("Fictional identities")
        sheet["A1"] = CellRichText(TextBlock(InlineFont(b=True), "Mira"), TextBlock(InlineFont(i=True), " Vale tail"))
        sheet["A2"] = "Unchanged"
        sheet["A1"].hyperlink = sheet["A2"].hyperlink = "mailto:fictional@example.org"
        buffer = BytesIO()
        workbook.save(buffer)
        output = self.apply(buffer.getvalue(), "xlsx", "Mira Vale")
        saved = load_workbook(BytesIO(output), rich_text=True)["Fictional identities"]
        self.assertEqual(str(saved["A1"].value), "[PERSON_001] tail")
        self.assertTrue(saved["A1"].value[0].font.b)
        self.assertTrue(saved["A1"].value[1].font.i)
        self.assertIsNone(saved["A1"].hyperlink)
        self.assertEqual(saved["A2"].hyperlink.target, "mailto:fictional@example.org")

    def test_xlsx_preserves_style_formulas_and_other_occurrences(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet["A1"] = "Mira Vale"
        sheet["A1"].font = Font(bold=True)
        sheet["A2"] = "Mira Vale"
        sheet["B1"] = "=1+2"
        sheet.column_dimensions["A"].width = 27
        workbook.create_sheet("Next")["A1"] = "Mira Vale"
        buffer = BytesIO()
        workbook.save(buffer)
        output = self.apply(buffer.getvalue(), "xlsx", "Mira Vale")
        result = load_workbook(BytesIO(output))
        self.assertEqual(result.active["A1"].value, "[PERSON_001]")
        self.assertTrue(result.active["A1"].font.bold)
        self.assertEqual(result.active["A2"].value, "Mira Vale")
        self.assertEqual(result.active["B1"].value, "=1+2")
        self.assertEqual(result.active.column_dimensions["A"].width, 27)
        self.assertEqual(result["Next"]["A1"].value, "Mira Vale")

    def test_xlsx_preserves_line_breaks_in_edited_cell(self):
        workbook = Workbook()
        worksheet = workbook.active
        worksheet["A1"] = "Fictional header\r\nMira Vale\nFictional footer"
        worksheet["A2"] = "Unchanged\nline"
        worksheet["B1"] = "=LEN(A1)"
        buffer = BytesIO()
        workbook.save(buffer)
        output = self.apply(buffer.getvalue(), "xlsx", "Mira Vale")
        result = load_workbook(BytesIO(output))
        self.assertEqual(result.active["A1"].value, "Fictional header\r\n[PERSON_001]\nFictional footer")
        self.assertEqual(result.active["A2"].value, "Unchanged\nline")
        self.assertEqual(result.active["B1"].value, "=LEN(A1)")

    def test_pptx_replaces_across_runs_and_preserves_other_parts(self):
        r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        p = "http://schemas.openxmlformats.org/presentationml/2006/main"
        a = "http://schemas.openxmlformats.org/drawingml/2006/main"
        slides = {
            "ppt/presentation.xml": f'<p:presentation xmlns:p="{p}" xmlns:r="{r}">'
                                    '<p:sldIdLst><p:sldId r:id="r2"/><p:sldId r:id="r1"/>'
                                    '</p:sldIdLst></p:presentation>',
            "ppt/_rels/presentation.xml.rels": '<Relationships>'
                '<Relationship Id="r1" Target="slides/slide1.xml"/>'
                '<Relationship Id="r2" Target="slides/slide2.xml"/></Relationships>',
        }
        slide = f'<p:sld xmlns:p="{p}" xmlns:a="{a}"><p:cSld><p:spTree><p:sp><p:txBody>' \
            '<a:p><a:r><a:rPr b="1"/><a:t>Mira</a:t></a:r><a:r><a:t> Vale</a:t></a:r></a:p>' \
            '</p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
        slide = slide.replace("<p:sld ", f'<p:sld xmlns:r="{r}" ').replace('<a:rPr b="1"/>',
            '<a:rPr b="1"><a:hlinkClick r:id="link"/></a:rPr>')
        slides["ppt/slides/slide1.xml"] = slides["ppt/slides/slide2.xml"] = slide
        for number in (1, 2):
            slides[f"ppt/slides/_rels/slide{number}.xml.rels"] = (
                f'<Relationships><Relationship Id="link" Type="{r}/hyperlink" '
                'TargetMode="External" Target="mailto:fictional@example.org"/></Relationships>'
            )
        slides["ppt/notesSlides/notesSlide2.xml"] = (f'<a:p xmlns:a="{a}">'
            '<a:r><a:t>Mi</a:t></a:r><a:r><a:t>ra Vale</a:t></a:r></a:p>')
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            for name, content in slides.items():
                archive.writestr(name, content)
        data = buffer.getvalue()
        self.assertEqual(parse_snapshot(data, "fixture.pptx")["text"], "Mira Vale\nMira Vale")
        with self.assertRaisesRegex(DocumentError, "separate slide text regions"):
            self.apply(data, "pptx", "Vale\nMira")
        output = self.apply(data, "pptx", "Mira Vale")
        self.assertEqual(parse_snapshot(output, "fixture.pptx")["text"],
                         "[PERSON_001]\nMira Vale")
        with ZipFile(BytesIO(output)) as archive:
            self.assertEqual(archive.read("ppt/slides/slide1.xml"), slide.encode())
            edited = archive.read("ppt/slides/slide2.xml")
            self.assertIn(b'b="1"', edited)
            self.assertNotIn(b"Mira", edited)
            self.assertNotIn(b"hlinkClick", edited)
            self.assertNotIn(b"fictional@example.org", archive.read("ppt/slides/_rels/slide2.xml.rels"))
            self.assertIn(b"fictional@example.org", archive.read("ppt/slides/_rels/slide1.xml.rels"))
        from veil_engine.docx_export import inspect_package
        self.assertIn("Mira Vale", inspect_package(data)["text"].splitlines())
        # Isolate the notes, so contiguous names from slide text cannot satisfy the assertion.
        notes = BytesIO()
        with ZipFile(notes, "w") as archive:
            archive.writestr("ppt/notesSlides/notesSlide2.xml", slides["ppt/notesSlides/notesSlide2.xml"])
        self.assertIn("Mira Vale", inspect_package(notes.getvalue())["text"].splitlines())
        separate = BytesIO()
        with ZipFile(separate, "w") as archive:
            archive.writestr("ppt/notesSlides/notesSlide2.xml", f'<root xmlns:a="{a}">'
                             '<a:p><a:r><a:t>Mi</a:t></a:r></a:p>'
                             '<a:p><a:r><a:t>ra Vale</a:t></a:r></a:p></root>')
        self.assertNotIn("Mira Vale", inspect_package(separate.getvalue())["text"])


    def test_xlsx_reports_numeric_inputs_converted_to_text(self):
        workbook = Workbook()
        workbook.active.append([42, "42", "=A1*2"])
        buffer = BytesIO()
        workbook.save(buffer)
        data = buffer.getvalue()
        source = parse_snapshot(data, "fixture.xlsx")["text"]
        start = source.index("42")
        review = {}
        result = export_native(data, "xlsx", source, [
            {"start": start, "end": start + 2, "text": "42", "replacement": "[NUMBER_001]"},
            {"start": start + 5, "end": start + 7, "text": "42", "replacement": "[NUMBER_002]"},
        ], review=review)
        self.assertEqual(review["xlsx_inputs_converted_to_text"], 1)
        self.assertEqual(load_workbook(BytesIO(result)).active["C1"].value, "=A1*2")
