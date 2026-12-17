import base64
import json
import subprocess
import sys
import unittest

try:
    import pymupdf as fitz
except ImportError:
    fitz = None

from veil_engine.document_parser import DocumentError, parse_snapshot
from veil_engine.pdf_layout_export import _glyphs, export_pdf_layout


@unittest.skipIf(fitz is None, "layout preview requires PyMuPDF")
class PdfLayoutTests(unittest.TestCase):
    def sample(self, *, annotation=False, hidden=False, split=False):
        with fitz.open() as document:
            document.set_metadata({"author": "Mira Vale"})
            for index in range(2):
                page = document.new_page(width=430, height=550)
                page.draw_rect(fitz.Rect(30, 35, 400, 220), color=(0.4, 0.4, 0.4))
                page.insert_text((40, 65), "Employee report")
                page.insert_text((40, 100), "Employee: Mira" if split else "Employee: Mira Vale")
                if split:
                    page.insert_text((40, 120), "Vale")
                page.insert_text((40, 165), "Status: Active")
                if hidden:
                    page.insert_text((40, 200), "Unreviewable PDF text", render_mode=3)
                if annotation:
                    page.add_text_annot((320, 90), "Review note")
            return document.tobytes()

    @staticmethod
    def replacement(source, name="Mira Vale", alias="R. Quinn"):
        start = source.rindex(name)
        return [{"start": start, "end": start + len(name), "text": name, "replacement": alias}]

    def test_only_approved_occurrence_changes_and_layout_survives(self):
        data = self.sample()
        source = parse_snapshot(data, "sample.pdf")["text"]
        original_bytes = bytes(data)
        result = export_pdf_layout(data, source, self.replacement(source))
        with fitz.open(stream=result.pdf) as output, fitz.open(stream=data) as original:
            self.assertEqual(output.page_count, 2)
            self.assertEqual(output[0].get_text(), original[0].get_text())
            self.assertFalse(output[1].search_for("Mira Vale"))
            self.assertEqual(len(output[1].search_for("R. Quinn")), 1)
            self.assertEqual(output[1].rect, original[1].rect)
            self.assertEqual(output[1].search_for("Status: Active"), original[1].search_for("Status: Active"))
            self.assertEqual(output[1].get_drawings()[0]["rect"], original[1].get_drawings()[0]["rect"])
            self.assertFalse(output.metadata["author"])
        self.assertEqual(data, original_bytes)

    def test_restore_glyph_settings_on_success_and_failure(self):
        previous = fitz.TOOLS.set_small_glyph_heights()
        try:
            fitz.TOOLS.set_small_glyph_heights(False)
            data = self.sample()
            source = parse_snapshot(data, "sample.pdf")["text"]
            export_pdf_layout(data, source, self.replacement(source))
            self.assertFalse(fitz.TOOLS.set_small_glyph_heights())
            with self.assertRaises(DocumentError):
                export_pdf_layout(data, source, self.replacement(source, alias="A" * 200))
            self.assertFalse(fitz.TOOLS.set_small_glyph_heights())
        finally:
            fitz.TOOLS.set_small_glyph_heights(bool(previous))

    def test_unverified_spans_and_long_alias_fail(self):
        data = self.sample()
        source = parse_snapshot(data, "sample.pdf")["text"]
        with self.assertRaisesRegex(DocumentError, "too long"):
            export_pdf_layout(data, source, self.replacement(source, alias="A much longer replacement name"))
        with self.assertRaisesRegex(DocumentError, "no longer matches"):
            export_pdf_layout(data, source + "edited", self.replacement(source))
        edits = self.replacement(source)
        edits[0]["start"] -= 1
        with self.assertRaisesRegex(DocumentError, "reviewed range"):
            export_pdf_layout(data, source, edits)

    def test_unsupported_pages_and_wrapped_ranges_fail(self):
        for data, reason in (
            (self.sample(annotation=True), "annotations"),
            (self.sample(hidden=True), "hidden text"),
        ):
            source = parse_snapshot(data, "sample.pdf")["text"]
            with self.assertRaisesRegex(DocumentError, f"Page 1 contains {reason}"):
                export_pdf_layout(data, source, self.replacement(source))
        data = self.sample(split=True)
        source = parse_snapshot(data, "sample.pdf")["text"]
        with self.assertRaisesRegex(DocumentError, "wraps across lines"):
            export_pdf_layout(data, source, self.replacement(source, name="Mira\nVale"))

    def test_links_are_removed_and_image_only_pages_are_reported(self):
        url = "https://example.org/employees/mira-vale"
        target = "https://example.net/unreviewed-link-target"
        with fitz.open() as document, fitz.open() as slide:
            illustration = slide.new_page(width=200, height=100)
            illustration.insert_text((12, 40), "Text baked into an image")
            image = illustration.get_pixmap()
            first = document.new_page()
            first.insert_text((45, 80), url)
            first.insert_link({
                "kind": fitz.LINK_URI,
                "from": first.search_for(url)[0],
                "uri": target,
            })
            second = document.new_page()
            second.insert_image(fitz.Rect(40, 50, 240, 150), pixmap=image)
            data = document.tobytes()

        source = parse_snapshot(data, "sample.pdf")["text"]
        result = export_pdf_layout(data, source, self.replacement(source, url, "URL_001"))
        self.assertEqual(result.unreviewed_pages, [2])
        self.assertEqual(result.removed_links, 1)
        with fitz.open(stream=result.pdf) as output, fitz.open(stream=data) as original:
            self.assertEqual(len(output), 2)
            self.assertTrue(original[0].get_links())
            self.assertFalse(output[0].get_links())
            self.assertFalse(output[0].search_for(url))
            self.assertTrue(output[0].search_for("URL_001"))
            self.assertFalse(output[1].get_text().strip())
            self.assertEqual(output[1].get_pixmap().samples, original[1].get_pixmap().samples)
            for xref in range(1, output.xref_length()):
                self.assertNotIn(target, output.xref_object(xref))

    def extraction_mismatch(self, *, repeat_on_selected_page=False):
        with fitz.open() as document:
            first = document.new_page()
            first.insert_text((40, 100), "Employee: Mira Vale")
            document.new_page()
            last = document.new_page()
            # The extractors disagree about the separator between these labels.
            last.insert_text((40, 80), "Field")
            last.insert_text((29, 80), "Status")
            last.insert_text((40, 130), "Employee: Mira Vale")
            if repeat_on_selected_page:
                last.insert_text((40, 180), "Manager: Mira Vale")
            return document.tobytes()

    def test_different_extraction_order_matches_only_the_reviewed_page(self):
        data = self.extraction_mismatch()
        parsed = parse_snapshot(data, "test.pdf", include_pdf_pages=True)
        self.assertEqual(parsed["pdf_page_texts"][1], "")
        self.assertEqual(parsed["text"], parse_snapshot(data, "test.pdf")["text"])
        with fitz.open(stream=data) as original:
            glyph_text = "".join(glyph.char for glyph in _glyphs(original[2], fitz))
            self.assertNotEqual(parsed["pdf_page_texts"][2].split(), glyph_text.split())

        source = parsed["text"]
        result = export_pdf_layout(data, source, self.replacement(source))
        self.assertEqual(result.unreviewed_pages, [2])
        with fitz.open(stream=result.pdf) as output:
            self.assertTrue(output[0].search_for("Mira Vale"))
            self.assertFalse(output[2].search_for("Mira Vale"))
            self.assertTrue(output[2].search_for("R. Quinn"))

    def test_different_extraction_order_rejects_ambiguous_occurrences(self):
        data = self.extraction_mismatch(repeat_on_selected_page=True)
        source = parse_snapshot(data, "test.pdf")["text"]
        with self.assertRaisesRegex(DocumentError, "Page 3:.*located uniquely"):
            export_pdf_layout(data, source, self.replacement(source))

    def test_approved_range_cannot_cross_pages(self):
        data = self.extraction_mismatch()
        source = parse_snapshot(data, "test.pdf")["text"]
        value = "Mira Vale\nFieldStatus"
        with self.assertRaisesRegex(DocumentError, "crosses a page boundary"):
            export_pdf_layout(data, source, self.replacement(source, name=value))

    def test_local_bridge_returns_verified_pdf(self):
        data = self.sample()
        source = parse_snapshot(data, "sample.pdf")["text"]
        request = {
            "action": "export_pdf_layout",
            "source_pdf": base64.b64encode(data).decode("ascii"),
            "text": source,
            "replacements": self.replacement(source),
        }
        reply = subprocess.run(
            [sys.executable, "-m", "veil_engine.bridge"],
            input=json.dumps(request) + "\n", capture_output=True, text=True,
            check=True, timeout=30,
        )
        response = json.loads(reply.stdout)
        self.assertEqual(response["unreviewed_pages"], [])
        self.assertEqual(response["removed_links"], 0)
        with fitz.open(stream=base64.b64decode(response["pdf"])) as output:
            self.assertFalse(output[1].search_for("Mira Vale"))
            self.assertTrue(output[1].search_for("R. Quinn"))
