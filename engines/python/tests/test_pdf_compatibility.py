"""Original-layout tests independent of any user's samples."""
import base64
from collections import Counter
from io import BytesIO
import json
import subprocess
import sys
import unittest

from pypdf import PdfReader
try:
    import pymupdf as fitz
except ImportError:
    fitz = None

from veil_engine.document_parser import DocumentError, parse_snapshot
from veil_engine.pdf_layout_export import _same_positions, export_pdf_layout, review_pdf_layout
from veil_engine.pdf_tags import TAG_WARNING, _strip, verify_untagged


def tagged(*, rotate=0, mode="direct", note=False, layer=False):
    with fitz.open() as doc:
        page = doc.new_page(width=420, height=300)
        doc.set_metadata({"author": "Nora Carr", "title": "Nora Carr"})
        doc.embfile_add("leak.txt", b"Nora Carr")
        doc.xref_set_key(doc.pdf_catalog(), "StructTreeRoot",
                         "<< /Type /StructTreeRoot /K [ << /Type /StructElem /Alt (Nora Carr) >> ] >>")
        doc.xref_set_key(doc.pdf_catalog(), "MarkInfo", "<< /Marked true >>")
        doc.xref_set_key(page.xref, "StructParents", "0")
        page.draw_rect((22, 32, 390, 120), color=(0.3, 0.1, 0.8))
        page.insert_text((40, 95), "Other line", fontname="cour")
        if mode == "form":
            with fitz.open() as form:
                inner = form.new_page(width=420, height=300)
                inner.insert_text((40, 65), "Nora Carr")
                x = inner.get_contents()[0]
                form.update_stream(x, b"/P << /Alt (Nora Carr) >> BDC\n" + form.xref_stream(x) + b"\nEMC")
                page.show_pdf_page(page.rect, form, 0)
        else:
            page.insert_text((40, 65), "Nora Carr")
        x = page.get_contents()[-1]
        prop = b"<< /MCID 1 /ActualText (Nora Carr) /Alt (nested \\(string\\)) >>"
        if mode == "named":
            target = int(doc.xref_get_key(page.xref, "Resources")[1].split()[0])
            doc.xref_set_key(target, "Properties", "<< /Prop << /ActualText (Nora Carr) >> >>")
            prop = b"/Prop"
        doc.update_stream(x, b"/P " + prop + b" BDC\n" + doc.xref_stream(x) + b"\nEMC\n")
        if note:
            page.add_text_annot((20, 230), "Nora Carr")
        if layer:
            doc.xref_set_key(doc.pdf_catalog(), "OCProperties", "<< /OCGs [] >>")
        if mode == "hidden":
            page.insert_text((40, 140), "Nora Carr", render_mode=3)
        if mode == "overlap":
            page.insert_text((40, 65), "Nora Carr", render_mode=3)
        page.set_rotation(rotate)
        return doc.tobytes()


def review(data):
    return review_pdf_layout(data, parse_snapshot(data, "doc.pdf"))


def edits(text, value="Nora Carr", alias="[PERSON_001]"):
    start = text.index(value)
    return [dict(text=value, start=start, end=start + len(value), replacement=alias)]


@unittest.skipIf(fitz is None, "optional layout runtime")
class TaggedTests(unittest.TestCase):
    def check_copy(self, mode, angle):
        data = tagged(rotate=angle, mode=mode)
        source = review(data)
        self.assertTrue(source.get("pdf_layout_export"), source)
        self.assertIn(TAG_WARNING, source["warnings"])
        text = source["text"]
        self.assertEqual(text.count("Nora Carr"), 1)
        result = export_pdf_layout(data, text, edits(text))
        self.assertTrue(result.tags_removed)
        self.assertNotIn("Nora", result.inspected_text)
        self.assertIn("[PERSON_001]", PdfReader(BytesIO(result.pdf)).pages[0].extract_text())
        with fitz.open(stream=result.pdf, filetype="pdf") as pdf:
            verify_untagged(pdf)
            self.assertEqual(pdf[0].rotation, angle)
            self.assertTrue(pdf[0].get_drawings())
            self.assertIn("Other line", pdf[0].get_text())
            self.assertFalse(pdf.metadata.get("author"))
            self.assertFalse(pdf.embfile_count())
            self.assertEqual(len(pdf[0].search_for("[PERSON_001]")), 1)
            for x in range(1, pdf.xref_length()):
                data = pdf.xref_object(x).encode()
                if pdf.xref_is_stream(x):
                    data += pdf.xref_stream(x)
                for token in (b"Nora", b"4e6f7261", b"ActualText", "Nora".encode("utf-16-be"), b"MCID"):
                    self.assertNotIn(token.lower(), data.lower())

    def test_tagged_export_and_page_rotation(self):
        for angle in (0, 90, 180, 270):
            with self.subTest(angle=angle):
                self.check_copy("direct", angle)

    def test_named_property_lists(self):
        self.check_copy("named", 0)

    def test_inner_form_properties(self):
        self.check_copy("form", 0)

    def test_rotated_invisible_duplicate(self):
        self.check_copy("hidden", 270)

    def test_overlapping_invisible_text_is_not_blindly_removed(self):
        self.assertFalse(review(tagged(mode="overlap")).get("pdf_layout_export"))

    def test_forms_layers_and_annotations_still_fail_closed(self):
        for data in (tagged(note=True), tagged(layer=True)):
            result = review(data)
            self.assertFalse(result.get("pdf_layout_export"))
            self.assertTrue(result["text"].strip())
            with self.assertRaises(DocumentError):
                export_pdf_layout(data, result["text"], edits(result["text"]))

    def test_operator_boundaries_and_malformed_content(self):
        for raw in (b"/OC /Layer BDC EMC", b"EMC", b"/P <<>> BDC", b"/P 42 DP", b"/Artifact BMC"):
            with self.assertRaises(DocumentError):
                _strip(raw)
        self.assertNotIn(b"secret", _strip(b"/P << /E (secret) >> DP /P BMC q Q EMC"))

    def test_exact_multiline_across_pages_and_blank_page(self):
        with fitz.open() as pdf:
            pdf.new_page().insert_text((30, 50), "Nora")
            pdf.new_page()
            page = pdf.new_page()
            page.insert_text((30, 50), "Carr")
            page.insert_text((30, 150), "Preserve this")
            data = pdf.tobytes()
        text = review(data)["text"]
        result = export_pdf_layout(data, text, edits(text, "Nora\nCarr", "[PERSON]"))
        self.assertEqual(result.changed_pages, [1, 3])
        self.assertEqual(result.inspected_text.count("[PERSON]"), 1)
        self.assertNotIn("Nora", result.inspected_text)
        self.assertNotIn("Carr", result.inspected_text)
        self.assertIn("Preserve this", result.inspected_text)
        self.assertEqual(result.unreviewed_pages, [2])

    def test_stale_text_cannot_reach_tagged_export(self):
        data = tagged()
        text = review(data)["text"] + " stale"
        with self.assertRaisesRegex(DocumentError, "no longer matches"):
            export_pdf_layout(data, text, edits(text))

    def test_coordinate_tolerance_preserves_multiplicity(self):
        def at(x, letters="aa"):
            return Counter((letter, (x, 10.0)) for letter in letters)
        self.assertTrue(_same_positions(at(9.99), at(10.0)))
        self.assertFalse(_same_positions(at(9.99), at(10.01)))
        self.assertFalse(_same_positions(at(9.99), at(10.0, "a")))
        self.assertFalse(_same_positions(at(9.99), at(10.0, "ab")))

    def test_bridge_preview_uses_saved_bytes_and_reports_tag_loss(self):
        def bridge(payload, raw=b""):
            cmd = [sys.executable, "-m", "veil_engine.bridge"]
            out = subprocess.run(cmd, input=json.dumps(payload).encode() + b"\n" + raw,
                                 capture_output=True, check=True, timeout=30)
            return json.loads(out.stdout)
        data = tagged()
        doc = bridge(dict(action="parse_snapshot", file_name="file.pdf", size=len(data),
                          pdf_layout=True), data)["document"]
        self.assertIn(TAG_WARNING, doc["warnings"])
        text = doc["text"]
        out = bridge(dict(action="export_pdf_layout", source_pdf=base64.b64encode(data).decode(),
                          text=text, replacements=edits(text)))
        self.assertTrue(out["tags_removed"])
        pdf = base64.b64decode(out["pdf"])
        preview = bridge(dict(action="preview_verified_pdf", page=1, size=len(pdf)), pdf)
        with fitz.open(stream=pdf, filetype="pdf") as doc:
            expected = doc[0].get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            self.assertEqual(fitz.Pixmap(base64.b64decode(preview["png"])).samples, expected.samples)

    def test_complex_vector_page_with_selectable_text(self):
        # Each rectangle is six tokens, but only two operations.
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((40, 80), "Nora Carr")
            stream = page.get_contents()[0]
            doc.update_stream(stream, b"0 0 1 1 re n\n" * 41000 + doc.xref_stream(stream))
            data = doc.tobytes(deflate=True)
        self.assertEqual(parse_snapshot(data, "dense.pdf")["text"].strip(), "Nora Carr")

    def test_bounded_stream_work_still_fails_closed(self):
        from unittest.mock import patch
        with patch("veil_engine.document_parser.MAX_PDF_STREAM_TOKENS", 5):
            with self.assertRaises(DocumentError) as caught:
                parse_snapshot(tagged(), "test.pdf")
            self.assertEqual(caught.exception.code, "pdf_complexity")

    def test_verified_rtl_cluster_keeps_logical_order_and_cannot_split(self):
        from veil_engine.pdf_layout_export import Glyph, _link_clusters, _placements

        class Trace:
            def get_texttrace(self):
                return [{"chars": [(ord("ل"), 123, (10, 20), (10, 10, 20, 20)),
                                   (ord("ا"), -1, (10, 20), (10, 10, 10, 20))]}]
        glyphs = [
            Glyph("ا", (20, 10, 20, 20), (20, 20), 12, 0, True, 0),
            Glyph("ل", (10, 10, 20, 20), (10, 20), 12, 0, True, 0),
        ]
        _link_clusters(Trace(), glyphs)
        self.assertEqual("".join(g.char for g in glyphs), "لا")
        self.assertEqual(glyphs[0].box, glyphs[1].box)
        with self.assertRaisesRegex(DocumentError, "ligature"):
            _placements("لا", ["لا"], [glyphs], edits("لا", "ل"))
        self.assertEqual(_placements("لا", ["لا"], [glyphs], edits("لا", "لا"))[0][0][:2], (0, 2))

    def test_synthetic_space_inside_marked_letter_only(self):
        from veil_engine.pdf_layout_export import _glyphs

        class Marked:
            def get_texttrace(self):
                return []

            def get_text(self, *args, **kwargs):
                chars = [dict(c=char, bbox=(x0, 10, x1, 20), origin=(x0, 20), synthetic=synthetic)
                         for char, x0, x1, synthetic in (
                             ("س", 30, 40, False), ("ّ", 34, 34, False), (" ", 30, 34, True),
                             ("ا", 26, 30, False), (" ", 20, 26, False), ("م", 12, 20, False))]
                spans = [dict(chars=chars, color=0, size=10, font="Unknown")]
                return {"blocks": [{"lines": [dict(dir=(1, 0), wmode=0, spans=spans)]}]}

        self.assertEqual("".join(g.char for g in _glyphs(Marked(), fitz)), "سّا م\n")

    def test_xmp_and_catalog_attachment_removed_without_changing_image(self):
        with fitz.open() as doc:
            page = doc.new_page(width=360, height=220)
            page.insert_text((34, 40), "Nora Carr")
            pix = fitz.Pixmap(fitz.csRGB, (0, 0, 20, 20), 0)
            pix.clear_with(80)
            image = page.insert_image(fitz.Rect(40, 90, 70, 120), pixmap=pix)
            metadata = doc.get_new_xref()
            doc.update_object(metadata, "<< /Type /Metadata /Subtype /XML >>")
            doc.update_stream(metadata, b"<example>Nora Carr</example>")
            doc.xref_set_key(image, "Metadata", f"{metadata} 0 R")
            doc.embfile_add("original.txt", b"Nora Carr")
            data = doc.tobytes()
        record = review(data)
        self.assertTrue(record.get("pdf_layout_export"))
        self.assertIn(TAG_WARNING, record["warnings"])
        out = export_pdf_layout(data, record["text"], edits(record["text"]))
        with fitz.open(stream=out.pdf, filetype="pdf") as pdf:
            verify_untagged(pdf)
            self.assertEqual(pdf.embfile_count(), 0)
            self.assertIn("PERSON_001", pdf[0].get_text())
            self.assertEqual(fitz.Pixmap(pdf, pdf[0].get_images()[0][0]).samples, pix.samples)
            for x in range(1, pdf.xref_length()):
                if pdf.xref_is_stream(x):
                    self.assertNotIn(b"Nora Carr", pdf.xref_stream(x))

    def test_orphan_markers_do_not_authorize_alternate_text(self):
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((32, 80), "Nora Carr")
            key = page.get_contents()[0]
            original = doc.xref_stream(key)
            doc.update_stream(key, b"/P << /MCID 4 >> BDC\n" + original + b"\nEMC")
            data = doc.tobytes()
            doc.update_stream(key, b"/P << /MCID 4 /ActualText (Nora Carr) >> BDC\n" + original + b"\nEMC")
            unsafe = doc.tobytes()
        record = review(data)
        self.assertTrue(record.get("pdf_layout_export"))
        export_pdf_layout(data, record["text"], edits(record["text"]))
        self.assertFalse(review(unsafe).get("pdf_layout_export"))
        with self.assertRaises(DocumentError):
            export_pdf_layout(unsafe, record["text"], edits(record["text"]))

    def test_rotated_text_uses_verified_margin(self):
        with fitz.open() as doc:
            page = doc.new_page(width=320, height=320)
            page.insert_text((80, 240), "Nora Carr", rotate=90)
            page.insert_text((120, 95), "Unchanged")
            data = doc.tobytes()
        text = review(data)["text"]
        result = export_pdf_layout(data, text, edits(text))
        self.assertEqual(result.displaced_pages, [1])
        content = PdfReader(BytesIO(result.pdf)).pages[0].extract_text()
        self.assertIn("[PERSON_001]", content)
        self.assertNotIn("Nora", content)
        self.assertIn("Unchanged", content)

    def test_ambiguous_glyph_mapping_routes_to_reviewable_text(self):
        from unittest.mock import patch
        from veil_engine.pdf_layout_export import _link_clusters
        with fitz.open() as doc:
            doc.new_page().insert_text((50, 50), "Legal title")
            raw = doc.tobytes()
        def ambiguous(*_args, **_kwargs):
            trace = [{"chars": [(ord(c), -1 if i else 1, (0, 0), ()) for i, c in enumerate("ab cd")]}]
            _link_clusters(None, [], trace)
        with patch("veil_engine.pdf_layout_export._glyphs", side_effect=ambiguous):
            record = review(raw)
        self.assertNotIn("pdf_layout_export", record)
        self.assertEqual(record["text"].strip(), "Legal title")
        self.assertTrue(any("ambiguous" in msg for msg in record["warnings"]))

    def test_extra_vector_budget_is_bounded_and_text_does_not_use_it(self):
        from unittest.mock import patch
        from veil_engine import document_parser as parser
        def check(raw):
            with fitz.open() as doc:
                page = doc.new_page()
                page.insert_text((50, 50), "Plain text")
                stream = page.get_contents()[0]
                doc.update_stream(stream, raw)
                parse_snapshot(doc.tobytes(), "ops.pdf")
        with patch.object(parser, "MAX_PDF_OPERATIONS", 4), patch.object(parser, "MAX_EXTRA_PATH_SEGMENTS", 2):
            check(b"0 0 m 1 1 l 2 2 l 3 3 l 4 4 l S")
            for raw in (b"0 0 m 1 1 l 2 2 l 3 3 l 4 4 l 5 5 l S", b"q Q q Q q Q"):
                with self.assertRaises(DocumentError) as caught:
                    check(raw)
                self.assertEqual(caught.exception.code, "pdf_complexity")

    def test_unicode_repair_preserves_page_offsets(self):
        from unittest.mock import patch
        with patch("pypdf._page.PageObject.extract_text", return_value="Test\ud83d\ude00A\ud800Z"):
            doc = parse_snapshot(tagged(), "x.pdf", include_pdf_pages=True)
        self.assertEqual(doc["text"], "Test😀A�Z")
        self.assertEqual(doc["pdf_page_texts"], [doc["text"]])
        self.assertTrue(any("repair" in msg for msg in doc["warnings"]))

    def test_missing_aes_dependency_still_reports_encrypted_input(self):
        from unittest.mock import patch
        from pypdf.errors import DependencyError
        with patch("pypdf.PdfReader", side_effect=DependencyError("cryptography is required for AES algorithm")):
            with self.assertRaises(DocumentError) as caught:
                parse_snapshot(b"%PDF-1.7", "x.pdf")
        self.assertEqual(caught.exception.code, "encrypted")

    def test_two_replacements_leave_no_empty_lines_and_keep_plain_prefix_first(self):
        for tail in ("", "\nSecond row stays here."):
            with fitz.open() as doc:
                doc.new_page().insert_text((50, 70), "Rina West works in Porto." + tail)
                data = doc.tobytes()
            source = review(data)["text"]
            items = edits(source, "Rina West") + edits(source, "Porto", "[CITY_002]")
            saved = export_pdf_layout(data, source, items)
            expected = "[PERSON_001] works in [CITY_002]." + tail
            self.assertTrue(saved.exact_text_match)
            self.assertEqual(saved.inspected_text, expected)
            self.assertEqual(review(saved.pdf)["text"], expected)
