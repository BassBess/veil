"""Synthetic document and catalog fixtures independent of neural detection."""
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import warnings
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from docx import Document
from openpyxl import Workbook
from pypdf import PdfReader

from veil_engine.components import EngineError
from veil_engine.document_parser import DocumentError, parse_snapshot
from veil_engine.docx_export import export_docx, inspect_package
from veil_engine.fresh_docx import PARTS, export_fresh_docx
from veil_engine.model_store import Store
from veil_engine.pdf_export import export_pdf


def zip_bytes(entries):
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name, data in entries:
            entry = ZipInfo(name)
            # Preserve the intended malformed name on Windows as well.
            entry.filename = name
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
    return output.getvalue()


class DocumentSafety(unittest.TestCase):
    def test_zip_rejects_duplicate_case_traversal_nested_and_dtd(self):
        cases = [
            ([("word/test.xml", b"<test/>"), ("word/test.xml", b"<test/>")], "unsafe_archive"),
            ([("word/test.xml", b"<test/>"), ("WORD/test.xml", b"<test/>")], "unsafe_archive"),
            ([("../fixture.xml", b"<test/>")], "unsafe_archive"),
            ([(r"word\test.xml", b"<test/>")], "unsafe_archive"),
            ([("word/nested.bin", zip_bytes([("test", b"x")]))], "unsafe_archive"),
            ([("[Content_Types].xml", b"<!DOCTYPE t [<!ENTITY x SYSTEM 'file:///no-file'>]><t>&x;</t>")], "unsafe_xml"),
            ([("[Content_Types].xml", b"<t>application/vnd.ms-word.document.macroEnabled.12</t>")], "unsafe_archive"),
        ]
        for entries, expected in cases:
            with self.subTest(expected=expected), warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                with self.assertRaises(DocumentError) as caught:
                    parse_snapshot(zip_bytes(entries), "fixture.docx")
                self.assertEqual(caught.exception.code, expected)

    def test_zip_checks_member_total_and_entry_count_with_small_fixtures(self):
        content = zip_bytes([("word/a", b"a" * 20), ("word/b", b"a" * 20)])
        for limits, expected in [
            ({"MAX_MEMBER_BYTES": 10}, "archive_too_large"),
            ({"MAX_ARCHIVE_BYTES": 30}, "archive_too_large"),
            ({"MAX_MEMBERS": 1}, "archive_complexity"),
        ]:
            with self.subTest(limits=limits), patch.multiple("veil_engine.document_parser", **limits):
                with self.assertRaises(DocumentError) as caught:
                    parse_snapshot(content, "fixture.docx")
                self.assertEqual(caught.exception.code, expected)

    def test_fresh_docx_omits_source_parts_and_formatting_mode_exposes_author(self):
        author = "Morgan Example"
        source = Document()
        source.core_properties.author = author
        paragraph = source.add_paragraph()
        paragraph.add_run("Morgan ").bold = True
        paragraph.add_run("Example")
        source.add_paragraph("العَرَبيَّة e\u0301 👩‍🔬 東京")
        buffer = BytesIO()
        source.save(buffer)
        opaque = "SourceOnlyFixture"
        extra = [
            ("docProps/custom.xml", f"<root>{opaque}</root>"),
            ("word/comments.xml", f'<root author="{author}">{opaque}</root>'),
            ("word/endnotes.xml", f"<root>{opaque}</root>"),
            ("word/footnotes.xml", f"<root>{opaque}</root>"),
            ("word/custom-revision.xml", f'<w:p xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:del><w:delText>{opaque}</w:delText></w:del><w:ins/><w:txbxContent/><w:vanish/></w:p>'),
            ("word/embeddings/opaque.bin", opaque.encode()),
            ("word/media/opaque-fixture.png", opaque.encode()),
            ("customXml/source-only-fixture.xml", f"<root>{opaque}</root>"),
            ("word/_rels/unreferenced.xml.rels", f'<root Target="https://example.invalid/{opaque}"/>'),
            (f"unused/{opaque}.xml", f"<root>{opaque}</root>"),
        ]
        with ZipFile(buffer) as inherited:
            original = zip_bytes([(name, inherited.read(name)) for name in inherited.namelist()] + extra)
        extracted = parse_snapshot(original, "fixture.docx")
        text = extracted["text"]
        self.assertTrue(any("tracked changes" in item for item in extracted["warnings"]))
        self.assertTrue(any("comments or notes" in item for item in extracted["warnings"]))
        reviewed = text.replace(author, "PERSON_001", 1)
        formatted = export_docx(original, text, [{"start": 0, "end": len(author),
                                                 "text": author, "replacement": "PERSON_001"}])
        inspected = inspect_package(formatted)
        self.assertIn(author, inspected["text"])
        self.assertIn(opaque, inspected["text"])
        self.assertTrue(inspected["opaque"])
        fresh = export_fresh_docx(reviewed)
        with ZipFile(BytesIO(fresh)) as archive:
            self.assertEqual(set(archive.namelist()), {*PARTS, "word/document.xml"})
            self.assertEqual(archive.comment, b"")
            for entry in archive.infolist():
                self.assertNotIn(opaque, entry.filename)
                self.assertEqual(entry.comment, b"")
                self.assertNotIn(opaque.encode(), archive.read(entry))
                self.assertNotIn(author.encode(), archive.read(entry))
        self.assertEqual("\n".join(p.text for p in Document(BytesIO(fresh)).paragraphs), reviewed)

    def test_fresh_docx_roundtrips_blank_lines_tabs_and_right_to_left_text(self):
        text = "  e\u0301\t👨‍👩‍👧‍👦  \n\nمَرْحَبًا\u200f\n東京\n"
        output = export_fresh_docx(text)
        self.assertEqual("\n".join(p.text for p in Document(BytesIO(output)).paragraphs), text)
        with ZipFile(BytesIO(output)) as archive:
            self.assertIn(b"<w:bidi", archive.read("word/document.xml"))
        with self.assertRaisesRegex(ValueError, "control character"):
            export_fresh_docx("Fixture\0")

    def test_pdf_mixed_text_and_image_warns_even_on_dense_page(self):
        import pymupdf
        from PIL import Image
        image = BytesIO()
        Image.new("RGB", (8, 8), (22, 35, 49)).save(image, format="PNG")
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((40, 42), "The fictional page has plenty of extractable text.")
            page.insert_image((40, 50, 48, 58), stream=image.getvalue())
            content = pdf.tobytes()
        result = parse_snapshot(content, "fixture.pdf")
        self.assertIn("plenty", result["text"])
        self.assertTrue(any("contain images" in item for item in result["warnings"]))

    def test_pdf_renders_unicode_wraps_and_fails_for_missing_glyph(self):
        word = "Q" * 500
        text = "e\u0301 👩‍🔬 😀 東京 <external-url>\nمَرْحَبًا للأسرة\nاِختبار 123 فرد\n" + word
        data = export_pdf(text)
        pdf = PdfReader(BytesIO(data), strict=True)
        extracted = "".join(page.extract_text() for page in pdf.pages)
        self.assertEqual(extracted.count("Q"), 500)
        self.assertIn("👩‍🔬 😀 東京", extracted)
        self.assertIn("مَرْحَبًا للأسرة", extracted)
        self.assertIn("123", extracted)
        self.assertFalse(pdf.attachments)
        self.assertTrue(all(page.get("/Annots") is None for page in pdf.pages))
        with self.assertRaisesRegex(ValueError, "fonts"):
            export_pdf("Fixture " + chr(0x10FFFD))

    def test_pdf_visual_runs_and_same_characters_in_wrong_order(self):
        from unittest.mock import patch
        import pymupdf

        original = "القيمة 123؛ الاسم PERSON_001.\nÉva العربية 1234 (TOKEN_001) هُنا."
        swapped = "القيمة 321؛ الاسم PERSON_001.\nÉva العربية 1234 (TOKEN_001) هُنا."
        data = export_pdf(original)
        with pymupdf.open(stream=data, filetype="pdf") as rendered:
            self.assertIn("123", rendered[0].get_text())
            self.assertIn("TOKEN_001", rendered[0].get_text())
            raster = rendered[0].get_pixmap()
            self.assertLess(min(raster.samples), 100)
        reordered_pdf = export_pdf(swapped)
        self.assertCountEqual(original, swapped)
        with patch("weasyprint.document.Document.write_pdf", return_value=reordered_pdf):
            with self.assertRaisesRegex(ValueError, "text order"):
                export_pdf(original)

    def test_pdf_nested_image_metadata_and_attachment_warning(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        writer = PdfWriter()
        page = writer.add_blank_page(width=300, height=300)
        image = DecodedStreamObject()
        image.update({NameObject("/Subtype"): NameObject("/Image"), NameObject("/Filter"): NameObject("/Unsupported")})
        image.set_data(b"metadata fixture; image must not be decoded")
        form = DecodedStreamObject()
        form.set_data(b"/HiddenImage Do")
        form.update({
            NameObject("/Subtype"): NameObject("/Form"),
            NameObject("/Resources"): DictionaryObject({
                NameObject("/XObject"): DictionaryObject({NameObject("/HiddenImage"): writer._add_object(image)}),
            }),
        })
        page[NameObject("/Resources")][NameObject("/XObject")] = DictionaryObject({
            NameObject("/Picture"): writer._add_object(form),
        })
        contents = DecodedStreamObject()
        contents.set_data(b"/Picture Do")
        page[NameObject("/Contents")] = writer._add_object(contents)
        writer.add_attachment("synthetic.txt", b"synthetic")
        pdf = BytesIO()
        writer.write(pdf)
        warnings = parse_snapshot(pdf.getvalue(), "nested.pdf")["warnings"]
        self.assertTrue(any("contain images" in warning for warning in warnings))
        self.assertTrue(any("attachments" in warning for warning in warnings))
        form["/Resources"]["/XObject"][NameObject("/HiddenImage")] = page["/Resources"]["/XObject"].raw_get("/Picture")
        cyclic = BytesIO()
        writer.write(cyclic)
        with self.assertRaisesRegex(DocumentError, "forms repeat recursively"):
            parse_snapshot(cyclic.getvalue(), "cyclic.pdf")

    def test_pdf_declared_stream_limit_rejects_a_small_fixture(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, NameObject

        writer = PdfWriter()
        page = writer.add_blank_page(width=300, height=300)
        contents = DecodedStreamObject()
        contents.set_data(b" " * 123)
        page[NameObject("/Contents")] = writer._add_object(contents)
        pdf = BytesIO()
        writer.write(pdf)
        # Preserve object offsets and exceed the configured limit without a large stream.
        fixture = pdf.getvalue().replace(b"/Length 123\n>>\nstream\n     ", b"/Length 99999999\n>>\nstream\n")
        self.assertLess(len(fixture), 1_000)
        with self.assertRaisesRegex(DocumentError, "parsing limit"):
            parse_snapshot(fixture, "declared.pdf")

    def test_workbook_formula_policy_and_inflated_dimensions(self):
        workbook = Workbook()
        workbook.active["A1"] = "Fictional"
        hidden = workbook.create_sheet("Hidden")
        hidden.sheet_state = "hidden"
        hidden["A1"] = "=1+1"
        hidden["B1"] = "Included"
        buffer = BytesIO()
        workbook.save(buffer)
        result = parse_snapshot(buffer.getvalue(), "fixture.xlsx")
        self.assertIn("Included", result["text"])
        self.assertNotIn("=1+1", result["text"])
        self.assertTrue(any("Formula" in warning for warning in result["warnings"]))
        self.assertTrue(any("Hidden" in warning for warning in result["warnings"]))

        with ZipFile(buffer) as archive:
            oversized = zip_bytes([(name, archive.read(name).replace(b'ref="A1:A1"', b'ref="A1:XFD1048576"')
                                    if name == "xl/worksheets/sheet1.xml" else archive.read(name))
                                   for name in archive.namelist()])
        with self.assertRaises(DocumentError) as caught:
            parse_snapshot(oversized, "fixture.xlsx")
        self.assertEqual(caught.exception.code, "xlsx_complexity")

    def test_normalization_and_csv_limits(self):
        self.assertEqual(parse_snapshot("😀A\r\nB\rC\n".encode(), "fixture.txt")["text"], "😀A\nB\nC\n")
        for data in (b'a,"unterminated', b"x" * 131_073):
            with self.subTest(length=len(data)), self.assertRaises(DocumentError):
                parse_snapshot(data, "fixture.csv")


CATALOG_BASE = """
CREATE TABLE models (id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE sources (key TEXT PRIMARY KEY, model_id TEXT NOT NULL REFERENCES models ON DELETE CASCADE);
CREATE TABLE profiles (id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE active (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), profile_id TEXT NOT NULL REFERENCES profiles);
"""
APPROVAL_TABLE = """
CREATE TABLE label_approvals (
    model_id TEXT NOT NULL, label_key TEXT NOT NULL, target TEXT NOT NULL,
    PRIMARY KEY (model_id, label_key, target));
"""


class CatalogLifecycle(unittest.TestCase):
    def test_historical_catalogs_migrate_without_rewriting_profiles(self):
        model_id = "a" * 64
        missing_id = "b" * 64
        for version in range(4):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "engine.sqlite3"
                with closing(sqlite3.connect(path)) as db:
                    if version:
                        db.executescript(CATALOG_BASE)
                        db.execute("INSERT INTO models VALUES (?, ?)", (model_id, '{"adapters":[]}'))
                        db.execute("INSERT INTO profiles VALUES (?, ?)", ("saved", '{"name":"Fictional"}'))
                        db.execute("INSERT INTO active VALUES (1,'saved')")
                    if version >= 2:
                        db.executescript(APPROVAL_TABLE)
                        db.executemany("INSERT INTO label_approvals VALUES (?, 'label:BADGE', 'CUSTOM_BADGE')",
                                       [(model_id,), (missing_id,)])
                    db.execute(f"PRAGMA user_version={version}")
                    db.commit()
                for _ in range(2):
                    catalog = Store(directory)
                    try:
                        self.assertEqual(catalog.db.execute("PRAGMA user_version").fetchone()[0], 4)
                        if version:
                            self.assertEqual(catalog.db.execute("SELECT profile_id FROM active").fetchone()[0], "saved")
                        expected = [(model_id,)] if version >= 2 else []
                        self.assertEqual(catalog.db.execute("SELECT model_id FROM label_approvals").fetchall(), expected)
                    finally:
                        catalog.db.close()
                with closing(sqlite3.connect(path)) as db:
                    db.execute("PRAGMA user_version=99")
                with self.assertRaises(EngineError):
                    Store(directory)

    def test_publish_recovers_a_verified_orphan_and_preserves_unknown_content(self):
        data = b"fixture"
        files = {"weights.onnx": {"size": len(data), "sha256": sha256(data).hexdigest()}}
        meta = {"name": "Fictional", "adapters": []}
        with tempfile.TemporaryDirectory() as directory, Store(directory) as catalog:

            def publish(checkpoint):
                with catalog.stage() as staging:
                    stage = Path(staging)
                    (stage / "weights.onnx").write_bytes(data)
                    return catalog.publish(stage, meta, files, None, checkpoint)

            def interrupt():
                if any(not item.name.startswith(".") for item in catalog.models.iterdir()):
                    raise RuntimeError("Simulated interruption after rename")

            with self.assertRaisesRegex(RuntimeError, "interruption"):
                publish(interrupt)
            self.assertFalse(catalog.installed())
            orphan, = catalog.models.iterdir()
            (orphan / "evidence.txt").write_text("preserve")
            with self.assertRaisesRegex(EngineError, "unregistered"):
                publish(lambda: None)
            self.assertEqual((orphan / "evidence.txt").read_text(), "preserve")
            (orphan / "evidence.txt").unlink()
            installed = publish(lambda: None)
            self.assertEqual(installed["id"], orphan.name)
            self.assertEqual(catalog.model(installed["id"]), installed)
