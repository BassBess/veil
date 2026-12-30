"""Small multi-application fixtures for the shared document engine."""
import codecs
from io import BytesIO
from unittest import TestCase
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from openpyxl import Workbook, load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont

from veil_engine.document_parser import DocumentError, parse_snapshot, xml_root
from veil_engine.docx_export import export_docx, inspect_package
from veil_engine.native_format_export import export_native


def saved(document):
    buf = BytesIO()
    document.save(buf)
    return buf.getvalue()


def edit(data, kind, value, alias="[PERSON_001]"):
    text = parse_snapshot(data, "fixture." + kind)["text"]
    start = text.index(value)
    items = [dict(start=start, end=start + len(value), text=value, replacement=alias)]
    if kind == "docx":
        return export_docx(data, text, items)
    return export_native(data, kind, text, items)


def package(parts):
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.comment = b"Nora Carr"
        for name, data in parts.items():
            archive.writestr(name, data)
            archive.getinfo(name).comment = b"Nora Carr"
    return output.getvalue()


def deck(extra=None):
    p = "http://schemas.openxmlformats.org/presentationml/2006/main"
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    return package({
        "ppt/presentation.xml": f'<p:presentation xmlns:p="{p}" xmlns:r="{r}">'
            '<p:sldIdLst><p:sldId r:id="slide"/></p:sldIdLst></p:presentation>',
        "ppt/_rels/presentation.xml.rels": '<Relationships><Relationship Id="slide" '
            'Target="slides/slide1.xml"/></Relationships>',
        "ppt/slides/slide1.xml": f'<p:sld xmlns:p="{p}" xmlns:a="{a}" xmlns:r="{r}">'
            '<p:cSld><p:spTree><p:grpSp><p:sp><p:nvSpPr><p:cNvPr name="Label">'
            '<a:hlinkClick r:id="link"/></p:cNvPr></p:nvSpPr><p:txBody>'
            '<a:p><a:r><a:rPr b="1"/><a:t>Nora</a:t></a:r><a:br/>'
            '<a:r><a:rPr i="1"/><a:t>Carr lives here</a:t></a:r></a:p>'
            '</p:txBody></p:sp></p:grpSp></p:spTree></p:cSld></p:sld>',
        "ppt/slides/_rels/slide1.xml.rels": '<Relationships><Relationship Id="link" '
            f'Type="{r}/hyperlink" TargetMode="External" Target="https://example.invalid/Nora%20Carr"/>'
            '</Relationships>',
        **(extra or {}),
    })


class CompatibilityTests(TestCase):
    def test_wide_unicode_text_and_csv(self):
        for bom, enc in ((codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be"),
                         (codecs.BOM_UTF32_LE, "utf-32-le"), (codecs.BOM_UTF32_BE, "utf-32-be")):
            with self.subTest(enc=enc):
                text = 'اسم\tالمدينة\r\n"نورا"\tبَيْروت\r\nNoël\t東京'
                data = bom + text.encode(enc)
                self.assertEqual(parse_snapshot(data, "file.txt")["text"], text.replace("\r\n", "\n"))
                self.assertEqual(edit(data, "csv", "نورا", "[شخص]"),
                                 bom + text.replace("نورا", "[شخص]").encode(enc))

    def test_binary_and_corrupt_text(self):
        for data in (b"x\x00x", b"\xff\xfeA", b"\xfe\xff\xd8\x00"):
            with self.assertRaises(DocumentError):
                parse_snapshot(data, "file.txt")

    def test_semicolon_decimal_comma_multiline_and_formula_guard(self):
        data = b'Name;Value;Other\r\nNora;1,20;"a\r\nb"\r\nBob;2,20;"s;v"'
        self.assertEqual(edit(data, "csv", "Nora", 'P;"Q"'), data.replace(b"Nora", b'"P;""Q"""'))
        with self.assertRaisesRegex(DocumentError, "formula"):
            edit(data, "csv", "Nora", " @bad")
        table = parse_snapshot(data, "a.csv", include_structure=True)["structure"]
        self.assertEqual(table["cells"][4]["column"], 1)

    def test_ambiguous_alternative_dialects_do_not_guess(self):
        with self.assertRaisesRegex(DocumentError, "ambiguous"):
            parse_snapshot(b"A;B\tC\n1;2\t3", "x.csv")

    def test_preserve_soft_breaks_outside_edited_docx_span(self):
        document = Document()
        para = document.add_paragraph()
        para.add_run("Nora").bold = True
        para.add_run("\nCarr\nOther")
        out = edit(saved(document), "docx", "Nora\nCarr")
        p = Document(BytesIO(out)).paragraphs[0]
        self.assertEqual(p.text, "[PERSON_001]\nOther")
        self.assertTrue(p.runs[0].bold)

    def test_word_text_box_in_header_table(self):
        doc = Document()
        doc.add_paragraph("Body")
        header = doc.sections[0].header
        p = header.add_table(1, 1, 1000).cell(0, 0).paragraphs[0]
        pict = OxmlElement("w:pict")
        box = OxmlElement("w:txbxContent")
        para = OxmlElement("w:p")
        for word in ("نورا ", "سليم"):
            run = OxmlElement("w:r")
            value = OxmlElement("w:t")
            value.text = word
            run.append(value)
            para.append(run)
        box.append(para)
        pict.append(box)
        p.add_run()._r.append(pict)
        data = saved(doc)
        output = edit(data, "docx", "نورا سليم", "[شخص]")
        self.assertEqual(parse_snapshot(output, "test.docx")["text"], "[شخص]\nBody")
        with ZipFile(BytesIO(output)) as z:
            self.assertTrue(any(el.tag == qn("w:txbxContent") for el in xml_root(z.read("word/header1.xml")).iter()))

    def test_removed_core_properties_zip_comments_and_thumbnail(self):
        doc = Document()
        doc.core_properties.author = "Nora Carr"
        doc.core_properties.title = "Nora Carr"
        doc.add_paragraph("Nora Carr")
        with ZipFile(BytesIO(saved(doc))) as z:
            original = package({name: z.read(name) for name in z.namelist()})
        data = edit(original, "docx", "Nora Carr")
        with ZipFile(BytesIO(data)) as z:
            self.assertFalse(z.comment or any(item.comment for item in z.infolist()))
            self.assertNotIn("docProps/thumbnail.jpeg", z.namelist())
            self.assertNotIn(b"thumbnail", z.read("_rels/.rels"))
            self.assertNotIn(b"Nora Carr", z.read("docProps/core.xml"))
        self.assertNotIn("Nora Carr", inspect_package(data)["text"])

    def test_presentation_soft_break_detaches_shape_link(self):
        data = deck()
        self.assertIn("Nora Carr", inspect_package(data)["text"])
        saved = edit(data, "pptx", "Nora\nCarr")
        self.assertNotIn("Nora", inspect_package(saved)["text"])
        self.assertEqual(parse_snapshot(saved, "deck.pptx")["text"], "[PERSON_001] lives here")
        with ZipFile(BytesIO(saved)) as z:
            slide = z.read("ppt/slides/slide1.xml")
            for token in (b' b="1"', b' i="1"', b'xml:space="preserve"'):
                self.assertIn(token, slide)

    def test_chart_workbook_is_preserved_and_inspected(self):
        book = Workbook()
        book.active["A1"] = "Chart Label"
        content = saved(book)
        path = "ppt/embeddings/chart.xlsx"
        parts = {path: content,
                 "ppt/charts/chart1.xml": '<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
                     'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                     '<c:externalData r:id="id1"/></c:chartSpace>',
                 "ppt/charts/_rels/chart1.xml.rels": '<Relationships><Relationship Id="id1" '
                     'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/package" '
                     'Target="../embeddings/chart.xlsx"/></Relationships>'}
        out = edit(deck(parts), "pptx", "Nora")
        with ZipFile(BytesIO(out)) as z:
            self.assertEqual(z.read(path), content)
        self.assertIn("Chart Label", inspect_package(out)["text"])
        for suspect in ({path: content}, {**parts, path: package({"xl/vbaProject.bin": b"x"})},
                        {**parts, path: package({"unknown.zip": content})}):
            with self.assertRaises(DocumentError):
                parse_snapshot(deck(suspect), "test.pptx")

    def test_rich_cell_phonetics_and_range_hyperlink(self):
        book = Workbook()
        cell = book.active["A1"]
        cell.value = CellRichText(TextBlock(InlineFont(b=True), "Nora"), TextBlock(InlineFont(i=True), " Carr"))
        cell.hyperlink = "https://example.invalid/Nora%20Carr"
        name = "xl/worksheets/sheet1.xml"
        with ZipFile(BytesIO(saved(book))) as z:
            parts = {key: z.read(key) for key in z.namelist()}
        sheet = parts[name].replace(b'ref="A1" ', b'ref="A1:A2" ').replace(
            b'</is>', b'<rPh sb="0" eb="4"><t>Nora</t></rPh></is>')
        self.assertIn(b'A1:A2', sheet)
        data = package({**parts, name: sheet})
        result = edit(data, "xlsx", "Nora Carr")
        self.assertNotIn("Nora", inspect_package(result)["text"])
        self.assertIsNone(load_workbook(BytesIO(result)).active["A1"].hyperlink)
        with ZipFile(BytesIO(result)) as z:
            self.assertNotIn(b"<rPh", z.read(name))

    def test_large_table_edit_after_detection_map_limit(self):
        data = b"name,number\n" + b"X,42\n" * 12501 + b"Nora,99\n"
        self.assertFalse(parse_snapshot(data, "large.csv", include_structure=True)["structure"]["complete"])
        self.assertEqual(edit(data, "csv", "Nora"), data.replace(b"Nora", b"[PERSON_001]"))
