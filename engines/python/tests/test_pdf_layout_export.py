import base64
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
from veil_engine.pdf_layout_export import _glyphs, _ink_bounds, _placements, export_pdf_layout, review_pdf_layout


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

    def test_untagged_alternate_text_cannot_survive_redaction(self):
        for key in (b"Alt", b"E", b"ActualText"):
            with self.subTest(key=key), fitz.open() as document:
                page = document.new_page()
                page.insert_text((40, 60), "Mira Vale")
                stream = page.get_contents()[0]
                document.update_stream(stream, b"/Span << /" + key + b" (Mira Vale) >> BDC\n"
                                       + document.xref_stream(stream) + b"\nEMC")
                self.assertIn(b"Mira Vale", page.read_contents())
                data = document.tobytes()
                parsed = review_pdf_layout(data, parse_snapshot(data, "sample.pdf"))
                self.assertEqual(parsed["pdf_layout_reason"], "unsupported_structure")
                with self.assertRaisesRegex(DocumentError, "alternate content"):
                    export_pdf_layout(data, parsed["text"], self.replacement(parsed["text"]))

    def test_cropped_and_off_page_duplicates_block_both_layout_routes(self):
        for cropped in (False, True):
            with self.subTest(cropped=cropped), fitz.open() as document:
                page = document.new_page(width=430, height=320)
                page.insert_text((40, 60), "Mira Vale")
                page.insert_text((40, 260 if cropped else 400), "Mira Vale")
                if cropped:
                    page.set_cropbox(fitz.Rect(0, 0, 430, 170))
                data = document.tobytes()
                parsed = review_pdf_layout(data, parse_snapshot(data, "sample.pdf"))
                self.assertFalse(parsed.get("pdf_layout_export"))
                self.assertIn(parsed["pdf_layout_reason"], {"hidden_text", "unsupported_structure"})
                with self.assertRaises(DocumentError):
                    export_pdf_layout(data, parsed["text"], self.replacement(parsed["text"]))

    def test_rotated_cropped_page_preserves_visible_layout(self):
        for rotation in (0, 90, 180, 270):
            with self.subTest(rotation=rotation), fitz.open() as document:
                page = document.new_page(width=430, height=320)
                page.insert_text((90, 80), "Fictional: Mira Vale")
                page.draw_rect(fitz.Rect(60, 95, 200, 150), fill=(.3, .5, .7))
                page.set_cropbox(fitz.Rect(25, 50, 400, 220))
                page.set_rotation(rotation)
                data = document.tobytes()
                review = review_pdf_layout(data, parse_snapshot(data, "cropped.pdf"))
                self.assertTrue(review["pdf_layout_export"])
                result = export_pdf_layout(data, review["text"], self.replacement(review["text"], alias="Sample"))
                with fitz.open(stream=result.pdf) as reopened:
                    self.assertEqual(reopened[0].cropbox, page.cropbox)
                    self.assertEqual(reopened[0].rotation, rotation)
                    self.assertEqual(reopened[0].get_drawings(), page.get_drawings())
                    self.assertEqual(" ".join(reopened[0].get_text().split()), "Fictional: Sample")

    def test_shaped_unicode_replacements_keep_only_the_unselected_duplicate(self):
        from collections import Counter

        data = self.sample()
        source = review_pdf_layout(data, parse_snapshot(data, "sample.pdf"))["text"]
        for alias in ("ليلى ناصر", "ليلى ACME 27", "Jose\u0301", "Łucja"):
            with self.subTest(alias=alias):
                output = export_pdf_layout(data, source, self.replacement(source, alias=alias))
                self.assertEqual(output.displaced_pages, [2])
                independent = PdfReader(BytesIO(output.pdf), strict=True)
                self.assertIn("Mira Vale", independent.pages[0].extract_text())
                self.assertNotIn("Mira Vale", independent.pages[1].extract_text())
                self.assertNotIn("Mira Vale", str(independent.metadata))
                with fitz.open(stream=output.pdf) as reopened:
                    self.assertIn("Status: Active", reopened[1].get_text())
                    margin = fitz.Rect(0, 550, reopened[1].rect.x1, reopened[1].rect.y1)
                    actual = reopened[1].get_text(clip=margin)
                    self.assertEqual(Counter("".join(actual.split())), Counter("".join(alias.split())))
                    pixels = reopened[1].get_pixmap(clip=margin, colorspace=fitz.csGRAY)
                    self.assertLess(min(pixels.samples), 128)
        with self.assertRaises(DocumentError):
            export_pdf_layout(data, source, self.replacement(source, alias="\U0010fffd"))

    def test_image_retention_is_reported_even_on_selectable_pages(self):
        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((32, 55), "Mira Vale")
            pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 8, 8), False)
            pixmap.clear_with(96)
            page.insert_image(fitz.Rect(40, 160, 100, 200), pixmap=pixmap)
            data = document.tobytes()
        text = parse_snapshot(data, "mixed.pdf")["text"]
        result = export_pdf_layout(data, text, self.replacement(text))
        self.assertEqual(result.unreviewed_pages, [])
        self.assertEqual(result.image_pages, [1])
        self.assertNotIn("Mira Vale", PdfReader(BytesIO(result.pdf)).pages[0].extract_text())

    def test_repeated_dense_edits_remove_only_reviewed_values(self):
        with fitz.open() as document:
            page = document.new_page()
            for i in range(25):
                page.insert_text((40, 30 + i * 27), "Mira Vale     Retain")
            data = document.tobytes()
        text = review_pdf_layout(data, parse_snapshot(data, "dense.pdf"))["text"]
        offsets = [i for i in range(len(text)) if text.startswith("Mira Vale", i)]
        edits = [dict(start=i, end=i+9, text="Mira Vale", replacement="R. Quinn") for i in offsets]
        self.assertEqual(len(edits), 25)
        result = export_pdf_layout(data, text, edits)
        actual = PdfReader(BytesIO(result.pdf)).pages[0].extract_text()
        self.assertNotIn("Mira", actual)
        self.assertEqual(actual.count("Quinn"), 25)
        self.assertEqual(actual.count("Retain"), 25)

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
                export_pdf_layout(data, source, self.replacement(source, alias="A" * 1001))
            self.assertFalse(fitz.TOOLS.set_small_glyph_heights())
        finally:
            fitz.TOOLS.set_small_glyph_heights(bool(previous))

    def test_unverified_spans_fail(self):
        data = self.sample()
        source = parse_snapshot(data, "sample.pdf")["text"]
        with self.assertRaisesRegex(DocumentError, "no longer matches"):
            export_pdf_layout(data, source + "edited", self.replacement(source))
        edits = self.replacement(source)
        edits[0]["start"] -= 1
        with self.assertRaisesRegex(DocumentError, "reviewed range"):
            export_pdf_layout(data, source, edits)

    def test_full_pseudonyms_use_open_space_on_the_slide(self):
        with fitz.open() as document:
            slide = document.new_page(width=500, height=300)
            slide.insert_text((40, 65), "Fall 2026", fontsize=20)
            slide.insert_text((300, 65), "Unchanged", fontsize=20)
            data = document.tobytes()

        source = parse_snapshot(data, "sample.pdf")["text"]
        alias = "LONG_PSEUDONYM"
        result = export_pdf_layout(data, source, self.replacement(source, "Fall 2026", alias))
        with fitz.open(stream=data) as original, fitz.open(stream=result.pdf) as output:
            before, after = original[0], output[0]
            self.assertFalse(after.search_for("Fall 2026"))
            self.assertGreater(after.search_for(alias)[0].x1, before.search_for("Fall 2026")[0].x1)
            self.assertEqual(before.search_for("Unchanged"), after.search_for("Unchanged"))
            self.assertEqual(before.rect, after.rect)

    def test_moves_full_size_pseudonym_when_graphics_block_expansion(self):
        alias = "DATE_029"
        with fitz.open() as document:
            slide = document.new_page(width=500, height=300)
            start = fitz.Point(40, 65)
            slide.insert_text(start, "Fall 2026", fontsize=20, morph=(start, fitz.Matrix(0.8, 1)))
            graphic = fitz.Rect(107, 45, 160, 70)
            slide.draw_rect(graphic, color=None, fill=(1, 0, 0))
            slide.insert_text((175, 65), "Unchanged", fontsize=20)
            data = document.tobytes()

        source = parse_snapshot(data, "sample.pdf")["text"]
        result = export_pdf_layout(data, source, self.replacement(source, "Fall 2026", alias))
        with fitz.open(stream=data) as original, fitz.open(stream=result.pdf) as output:
            before, after = original[0], output[0]
            self.assertFalse(after.search_for("Fall 2026"))
            self.assertEqual(len(after.search_for(alias)), 1)
            self.assertAlmostEqual(next(g.size for g in _glyphs(after, fitz) if g.char == "D"),
                                   next(g.size for g in _glyphs(before, fitz) if g.char == "F"), places=4)
            self.assertEqual(before.search_for("Unchanged"), after.search_for("Unchanged"))
            self.assertEqual(before.get_pixmap(clip=graphic).samples, after.get_pixmap(clip=graphic).samples)

    def test_nearby_replacements_preserve_graphic(self):
        for date_y in (73, 65):
            with self.subTest(date_y=date_y):
                with fitz.open() as document:
                    slide = document.new_page(width=500, height=300)
                    slide.insert_text((40, 53), "Mira Vale", fontsize=20)
                    date_start = fitz.Point(40, date_y)
                    slide.insert_text(date_start, "Fall 2026", fontsize=20,
                                      morph=(date_start, fitz.Matrix(0.8, 1)))
                    graphic = fitz.Rect(107, 60, 160, 90)
                    slide.draw_rect(graphic, color=None, fill=(1, 0, 0))
                    data = document.tobytes()

                source = parse_snapshot(data, "sample.pdf")["text"]
                replacements = (self.replacement(source, "Mira Vale", "PERSON_028")
                                + self.replacement(source, "Fall 2026", "DATE_029"))
                if date_y == 65:
                    with self.assertRaisesRegex(DocumentError, "verify removal"):
                        export_pdf_layout(data, source, replacements)
                    continue
                result = export_pdf_layout(data, source, replacements)
                with fitz.open(stream=data) as original, fitz.open(stream=result.pdf) as output:
                    before, after = original[0], output[0]
                    self.assertFalse(after.search_for("Mira Vale"))
                    self.assertFalse(after.search_for("Fall 2026"))
                    self.assertEqual(len(after.search_for("PERSON_028")), 1)
                    self.assertEqual(len(after.search_for("DATE_029")), 1)
                    self.assertEqual(before.get_pixmap(clip=graphic).samples, after.get_pixmap(clip=graphic).samples)

    def test_page_expands_for_long_pseudonym_without_covering_other_content(self):
        alias = "LONG_PSEUDONYM" * 3
        for obstacle in ("text", "graphic"):
            with self.subTest(obstacle=obstacle), fitz.open() as document:
                slide = document.new_page(width=500, height=300)
                slide.insert_text((40, 65), "Fall 2026", fontsize=20)
                if obstacle == "text":
                    slide.insert_text((135, 65), "Unchanged", fontsize=20)
                else:
                    slide.draw_rect(fitz.Rect(135, 40, 145, 70), fill=(1, 0, 0))
                data = document.tobytes()
                source = parse_snapshot(data, "sample.pdf")["text"]
                result = export_pdf_layout(data, source, self.replacement(source, "Fall 2026", alias))
                with fitz.open(stream=data) as original, fitz.open(stream=result.pdf) as output:
                    before, after = original[0], output[0]
                    self.assertFalse(after.search_for("Fall 2026"))
                    self.assertEqual(len(after.search_for(alias)), 1)
                    self.assertGreater(after.search_for(alias)[0].y0, before.rect.y1)
                    self.assertGreater(after.rect.width, before.rect.width)
                    self.assertAlmostEqual(next(g.size for g in _glyphs(after, fitz) if g.char == "L"), 20, places=4)
                    if obstacle == "text":
                        self.assertEqual(before.search_for("Unchanged"), after.search_for("Unchanged"))
                    else:
                        region = fitz.Rect(135, 40, 145, 70)
                        self.assertEqual(before.get_pixmap(clip=region).samples,
                                         after.get_pixmap(clip=region).samples)

    def test_export_exposes_detachment_and_reimport_order(self):
        from veil_engine.pdf_layout_export import review_pdf_layout
        with fitz.open() as document:
            page = document.new_page(width=340, height=180)
            page.insert_text((20, 28), "Mira went home.")
            page.insert_text((20, 53), "The next row.")
            data = document.tobytes()
        source = review_pdf_layout(data, parse_snapshot(data, "fixture.pdf"))["text"]
        result = export_pdf_layout(data, source, self.replacement(source, "Mira", "[PERSON_" + "X" * 50 + "]"))
        self.assertEqual(result.displaced_pages, [1])
        self.assertEqual(result.changed_pages, [1])
        self.assertFalse(result.exact_text_match)
        latin = export_pdf_layout(data, source, self.replacement(source, "Mira", "Élodie"))
        with fitz.open(stream=latin.pdf) as reopened:
            self.assertIn("Élodie", reopened[0].get_text())
        arabic = export_pdf_layout(data, source, self.replacement(source, "Mira", "ليلى"))
        self.assertEqual(arabic.displaced_pages, [1])
        self.assertIn("ليلى", arabic.inspected_text)
        self.assertNotIn("Mira", arabic.inspected_text)

    def test_adjacent_glyph_is_shifted_and_preserved(self):
        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((40, 70), "A", fontsize=20)
            page.insert_text((52, 70), "B", fontsize=20)
            page.insert_text((40, 110), "Keep", fontsize=20)
            data = document.tobytes()
        source = parse_snapshot(data, "sample.pdf")["text"]
        result = export_pdf_layout(data, source, self.replacement(source, "A", "[X]"))
        with fitz.open(stream=data) as original, fitz.open(stream=result.pdf) as output:
            self.assertNotIn("AB", output[0].get_text())
            self.assertFalse(any(glyph.char == "A" for glyph in _glyphs(output[0], fitz)))
            self.assertGreater(output[0].search_for("B")[0].x0, original[0].search_for("B")[0].x0)
            self.assertEqual(len(output[0].search_for("[X]B")), 1)

    def test_unsupported_pages_fail_and_exact_wrapped_range_exports(self):
        for data, reason in (
            (self.sample(annotation=True), "annotations"),
            (self.sample(hidden=True), "hidden text"),
        ):
            source = parse_snapshot(data, "sample.pdf")["text"]
            with self.assertRaisesRegex(DocumentError, f"Page 1 contains {reason}"):
                export_pdf_layout(data, source, self.replacement(source))
        data = self.sample(split=True)
        source = parse_snapshot(data, "sample.pdf")["text"]
        output = export_pdf_layout(data, source, self.replacement(source, name="Mira\nVale"))
        with fitz.open(stream=output.pdf) as result:
            self.assertIn("Mira", result[0].get_text())
            self.assertIn("R. Quinn", result[1].get_text())
            self.assertNotIn("Mira", result[1].get_text())
            self.assertNotIn("Vale", result[1].get_text())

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

    def test_replaces_selectable_text_overlapping_an_image(self):
        with fitz.open() as document, fitz.open() as artwork:
            graphic = artwork.new_page(width=180, height=80)
            graphic.draw_rect(graphic.rect, fill=(0.75, 0.85, 1))
            graphic.draw_circle((120, 45), 24, fill=(0, 0.5, 0.7))
            page = document.new_page(width=430, height=240)
            page.insert_image(fitz.Rect(30, 40, 210, 120), pixmap=graphic.get_pixmap())
            page.insert_text((45, 65), "Mike", fontsize=18)
            page.insert_text((135, 65), "Keep this label", fontsize=12)
            page.insert_text((45, 150), "Mike", fontsize=18)
            data = document.tobytes()

        source = parse_snapshot(data, "slide.pdf")["text"]
        edits = [{"start": 0, "end": 4, "text": "Mike", "replacement": "[PERSON_001]"}]
        result = export_pdf_layout(data, source, edits)
        with fitz.open(stream=data) as original, fitz.open(stream=result.pdf) as output:
            before, after = original[0], output[0]
            self.assertEqual(after.search_for("Mike"), before.search_for("Mike")[1:])
            self.assertEqual(len(after.search_for("[PERSON_001]")), 1)
            self.assertEqual(after.search_for("Keep this label"), before.search_for("Keep this label"))
            self.assertEqual(after.rect, before.rect)
            for key in ("bbox", "digest"):
                self.assertEqual(after.get_image_info(hashes=True)[0][key],
                                 before.get_image_info(hashes=True)[0][key])

    def test_full_size_pseudonym_moves_trailing_words_or_wraps_them(self):
        alias = "[PERSON_001]"
        for wrap in (False, True):
            with self.subTest(wrap=wrap), fitz.open() as document:
                page = document.new_page(width=350, height=220)
                page.draw_rect(page.rect, color=None, fill=(1, 1, 1))
                page.insert_text((30, 65), "Mike reviewed this", fontsize=18)
                if wrap:
                    page.draw_rect(fitz.Rect(176, 48, 310, 68), color=None, fill=(0, 0, 1))
                page.insert_text((30, 145), "Mike", fontsize=18)
                data = document.tobytes()

                source = parse_snapshot(data, "slide.pdf")["text"]
                start = source.index("Mike")
                edit = {"start": start, "end": start + 4, "text": "Mike", "replacement": alias}
                result = export_pdf_layout(data, source, [edit])
                with fitz.open(stream=result.pdf) as output:
                    after = output[0]
                    chars = _glyphs(after, fitz)
                    replacement = next(glyph for glyph in chars if glyph.char == "[")
                    suffix = next(glyph for glyph in chars if glyph.char == "r")
                    self.assertAlmostEqual(replacement.size, 18, places=4)
                    self.assertAlmostEqual(suffix.size, 18, places=4)
                    self.assertEqual(suffix.origin[1] > replacement.origin[1], wrap)
                    self.assertEqual(len(after.search_for("reviewed this")), 1)
                    self.assertEqual(after.search_for("Mike"), page.search_for("Mike")[1:])
                    self.assertEqual(after.get_drawings(), page.get_drawings())

    def test_two_partial_numbers_share_full_size_line(self):
        with fitz.open() as document:
            page = document.new_page(width=490, height=240)
            page.draw_rect(page.rect, color=None, fill=(1, 1, 1))
            page.insert_text((30, 65), "Stereopsis (1832-1855)", fontsize=18)
            page.insert_text((30, 145), "Keep 3 and 185 here", fontsize=18)
            data = document.tobytes()
        source = parse_snapshot(data, "slide.pdf")["text"]
        starts = [source.index("1832") + 2, source.index("1855")]
        edits = [{"start": start, "end": start + len(value), "text": value, "replacement": alias}
                 for start, value, alias in zip(starts, ("3", "185"), ("[DATE_031]", "[DATE_032]"))]
        result = export_pdf_layout(data, source, edits)
        with fitz.open(stream=result.pdf) as output:
            page = output[0]
            self.assertIn("Stereopsis (18[DATE_031]2-[DATE_032]5)", page.get_text())
            self.assertIn("Keep 3 and 185 here", page.get_text())
            self.assertEqual(page.rect, fitz.Rect(0, 0, 490, 240))
            self.assertTrue(all(abs(glyph.size - 18) < 0.001 for glyph in _glyphs(page, fitz)
                                if glyph.char == "["))

    def test_filled_and_stroked_cell_keeps_replacement_inside(self):
        with fitz.open() as document:
            page = document.new_page(width=350, height=220)
            cell = fitz.Rect(25, 45, 175, 84)
            page.draw_rect(cell, color=(0.4, 0.5, 0.5), fill=(0.9, 0.95, 0.9))
            page.draw_line((175, 45), (175, 84))
            page.insert_text((35, 70), "Mike", fontsize=14, fontname="cour")
            page.insert_text((186, 70), "Unselected neighbour", fontsize=12)
            data = document.tobytes()
        source = parse_snapshot(data, "table.pdf")["text"]
        result = export_pdf_layout(data, source, self.replacement(source, "Mike", "[PERSON_001]"))
        with fitz.open(stream=result.pdf) as output:
            page = output[0]
            self.assertEqual(page.rect, fitz.Rect(0, 0, 350, 220))
            self.assertTrue(cell.contains(page.search_for("[PERSON_001]")[0]))
            self.assertEqual(next(span["font"] for block in page.get_text("dict")["blocks"]
                                  for line in block.get("lines", []) for span in line["spans"]
                                  if "[PERSON_001]" in span["text"]), "Courier")
            self.assertIn("Unselected neighbour", page.get_text())

    def test_standalone_alias_can_expand_left_at_original_size(self):
        with fitz.open() as document:
            page = document.new_page(width=320, height=200)
            page.insert_text((275, 75), "Ivy", fontsize=16)
            page.insert_text((30, 75), "Preserve this label", fontsize=11)
            data = document.tobytes()
        source = parse_snapshot(data, "right-label.pdf")["text"]
        result = export_pdf_layout(data, source, self.replacement(source, "Ivy", "[PERSON_001]"))
        with fitz.open(stream=result.pdf) as output:
            page = output[0]
            mark = next(glyph for glyph in _glyphs(page, fitz) if glyph.char == "[")
            self.assertEqual(page.rect, fitz.Rect(0, 0, 320, 200))
            self.assertLess(mark.origin[0], 275)
            self.assertEqual(mark.origin[1], 75)
            self.assertEqual(mark.size, 16)
            self.assertIn("Preserve this label", page.get_text())

    def test_white_caption_stays_visible_even_if_it_has_to_leave_panel(self):
        for width in (250, 70):
            with self.subTest(width=width), fitz.open() as document, fitz.open() as artwork:
                page = document.new_page(width=320, height=190)
                panel = fitz.Rect(30, 40, 30 + width, 83)
                image = artwork.new_page(width=250, height=60)
                image.draw_rect(image.rect, fill=(0.4, 0.7, 0.5))
                page.insert_image(fitz.Rect(30, 30, 280, 90), pixmap=image.get_pixmap())
                page.draw_rect(panel, color=None, fill=(0.05, 0.1, 0.1))
                page.insert_text((38, 66), "Mike", fontsize=14, color=(1, 1, 1))
                data = document.tobytes()
                source = parse_snapshot(data, "caption.pdf")["text"]
                result = export_pdf_layout(data, source, self.replacement(source, "Mike", "[PERSON_001]"))
                with fitz.open(stream=result.pdf) as output:
                    after = output[0]
                    mark = next(glyph for glyph in _glyphs(after, fitz) if glyph.char == "[")
                    if width == 250:
                        self.assertTrue(panel.contains(after.search_for("[PERSON_001]")[0]))
                        self.assertEqual(mark.color, 0xffffff)
                    else:
                        self.assertGreater(mark.origin[1], 190)
                        self.assertEqual(mark.color, 0)
                    self.assertEqual(mark.size, 14)

    def test_wraps_long_alias_line_inside_filled_panel(self):
        with fitz.open() as document:
            page = document.new_page(width=595, height=842)
            panel = fitz.Rect(46, 193, 551, 258)
            page.draw_rect(panel, color=None, fill=(0.9, 0.95, 0.92))
            page.insert_text((60, 233), "Archives (1802-75) / Reference copy", fontsize=20)
            data = document.tobytes()
        source = parse_snapshot(data, "test.pdf")["text"]
        edits = (self.replacement(source, "1802", "[POSTCODE_009]")
                 + self.replacement(source, "7", "[POSTCODE_010]"))
        result = export_pdf_layout(data, source, edits)
        with fitz.open(stream=result.pdf) as output:
            page = output[0]
            self.assertEqual(page.rect, fitz.Rect(0, 0, 595, 842))
            self.assertTrue(panel.contains(page.search_for("[POSTCODE_009]")[0]))
            self.assertGreater(page.search_for("copy")[0].y0, page.search_for("Archives")[0].y0)

    def test_tight_cell_can_keep_alias_at_original_size_with_regular_weight(self):
        with fitz.open() as document:
            page = document.new_page(width=400, height=230)
            cell = fitz.Rect(46, 60, 158, 121)
            page.draw_rect(cell, color=(0.5, 0.6, 0.6), fill=(1, 1, 1))
            page.draw_rect(fitz.Rect(158, 60, 370, 121), fill=(0.9, 0.95, 0.92))
            page.insert_text((53, 97), "Ivy Li", fontsize=16, fontname="hebo")
            page.insert_text((178, 97), "Equipment control", fontsize=12)
            data = document.tobytes()
        source = parse_snapshot(data, "test.pdf")["text"]
        result = export_pdf_layout(data, source, self.replacement(source, "Ivy Li", "[PERSON_045]"))
        with fitz.open(stream=result.pdf) as output:
            page = output[0]
            self.assertEqual(page.rect, fitz.Rect(0, 0, 400, 230))
            first = next(g for g in _glyphs(page, fitz) if g.char == "[")
            self.assertEqual(first.size, 16)
            self.assertEqual(first.face, "Helvetica")
            self.assertTrue(cell.contains(_ink_bounds("[PERSON_045]", first.origin, first.size,
                                                      fitz.Font(first.face), fitz)))

    def test_wraps_long_bracketed_alias_inside_roster_cell(self):
        alias = "[FIELD_EQUIPMENT_COORDINATOR_001]"
        with fitz.open() as document:
            page = document.new_page(width=595, height=842)
            cell = fitz.Rect(46, 174, 161, 217)
            page.draw_rect(cell, fill=(0.9, 0.95, 0.92))
            page.draw_rect(fitz.Rect(161, 174, 405, 217), fill=(1, 1, 1))
            page.insert_text((55, 202), "Ivy Li", fontsize=11)
            page.insert_text((170, 202), "ivy.li@example.org", fontsize=11)
            page.insert_text((46, 810), "Page 2", fontsize=9)
            data = document.tobytes()
        source = parse_snapshot(data, "test.pdf")["text"]
        result = export_pdf_layout(data, source, self.replacement(source, "Ivy Li", alias))
        with fitz.open(stream=result.pdf) as output:
            page = output[0]
            self.assertEqual(page.rect, fitz.Rect(0, 0, 595, 842))
            self.assertNotIn("Ivy Li", page.get_text())
            glyphs = [g for g in _glyphs(page, fitz) if g.box and not g.char.isspace()
                      and cell.contains(fitz.Point(g.origin))]
            self.assertEqual("".join(g.char for g in glyphs), alias)
            self.assertEqual({g.size for g in glyphs}, {11})
            self.assertEqual(len({g.origin[1] for g in glyphs}), 2)
            with fitz.open(stream=data) as original:
                for retained in ("ivy.li@example.org", "Page 2"):
                    self.assertEqual(page.search_for(retained), original[0].search_for(retained))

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

    def test_whitespace_difference_preserves_selected_duplicate(self):
        data = self.extraction_mismatch(repeat_on_selected_page=True)
        source = parse_snapshot(data, "test.pdf")["text"]
        result = export_pdf_layout(data, source, self.replacement(source))
        with fitz.open(stream=result.pdf) as output:
            self.assertTrue(output[2].search_for("Employee: Mira Vale"))
            self.assertFalse(output[2].search_for("Manager: Mira Vale"))
            self.assertTrue(output[2].search_for("Manager: R. Quinn"))

    def test_layout_import_and_export_use_the_same_text(self):
        data = self.extraction_mismatch(repeat_on_selected_page=True)
        request = {"action": "parse_snapshot", "file_name": "slides.pdf",
                   "size": len(data), "pdf_layout": True}
        reply = subprocess.run(
            [sys.executable, "-m", "veil_engine.bridge"],
            input=json.dumps(request).encode() + b"\n" + data,
            capture_output=True, check=True, timeout=30,
        )
        document = json.loads(reply.stdout)["document"]
        self.assertTrue(document["pdf_layout_export"])
        source = document["text"]
        self.assertIn("Field\nStatus", source)
        self.assertNotEqual(source, parse_snapshot(data, "slides.pdf")["text"])
        result = export_pdf_layout(data, source, self.replacement(source, alias="[R. Quinn]"))
        with fitz.open(stream=result.pdf) as output:
            self.assertTrue(output[2].search_for("Employee: Mira Vale"))
            self.assertFalse(output[2].search_for("Manager: Mira Vale"))
            self.assertTrue(output[2].search_for("Manager: [R. Quinn]"))

    def test_import_keeps_text_without_layout_backend(self):
        from unittest.mock import patch
        from veil_engine.pdf_layout_export import review_pdf_layout

        data = self.extraction_mismatch()
        parsed = parse_snapshot(data, "slides.pdf")
        with patch.dict(sys.modules, {"pymupdf": None}):
            result = review_pdf_layout(data, parsed)
        self.assertEqual(result, {**parsed, "pdf_layout_reason": "missing_runtime"})
        self.assertFalse(result.get("pdf_layout_export", False))

    def test_reordered_lines_match_repeated_value_by_complete_line(self):
        data = self.extraction_mismatch(repeat_on_selected_page=True)
        with fitz.open(stream=data) as original:
            glyphs = _glyphs(original[2], fitz)
        source = "Manager: Mira Vale\nFieldStatus\nEmployee: Mira Vale"
        edits = _placements(source, [source], [glyphs], self.replacement(source))
        start, end, alias = edits[0][0]
        self.assertEqual(alias, "R. Quinn")
        self.assertEqual("".join(g.char for g in glyphs[glyphs[start].line:end]), "Employee: Mira Vale")

    def test_reordered_lines_reject_ambiguous_occurrences(self):
        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((40, 80), "Field")
            page.insert_text((40, 130), "Employee: Mira Vale")
            page.insert_text((40, 180), "Employee: Mira Vale")
            glyphs = _glyphs(page, fitz)
        source = "Employee: Mira Vale\nField\nEmployee: Mira Vale"
        with self.assertRaisesRegex(DocumentError, "Page 1:.*located uniquely"):
            _placements(source, [source], [glyphs], self.replacement(source))

    def test_approved_range_cannot_cross_pages(self):
        data = self.extraction_mismatch()
        source = parse_snapshot(data, "test.pdf")["text"]
        value = "Mira Vale\nFieldStatus"
        with self.assertRaisesRegex(DocumentError, "crosses a page boundary"):
            export_pdf_layout(data, source, self.replacement(source, name=value))

    def test_bridge_renders_the_requested_output_page(self):
        data = self.sample()
        source = parse_snapshot(data, "sample.pdf")["text"]
        request = {
            "action": "export_pdf_layout", "preview_page": 2,
            "source_pdf": base64.b64encode(data).decode("ascii"), "text": source,
            "replacements": self.replacement(source),
        }
        reply = subprocess.run(
            [sys.executable, "-m", "veil_engine.bridge"],
            input=json.dumps(request) + "\n", capture_output=True, text=True,
            check=True, timeout=30,
        )
        response = json.loads(reply.stdout)
        self.assertEqual(response["pages"], 2)
        self.assertNotIn("pdf", response)
        preview = fitz.Pixmap(base64.b64decode(response["png"]))
        result = export_pdf_layout(data, source, request["replacements"])
        with fitz.open(stream=result.pdf) as expected:
            self.assertEqual(preview.samples, expected[1].get_pixmap(matrix=fitz.Matrix(2, 2)).samples)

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
        exported = base64.b64decode(response["pdf"])
        with fitz.open(stream=exported) as output:
            self.assertFalse(output[1].search_for("Mira Vale"))
            self.assertTrue(output[1].search_for("R. Quinn"))
        before = PdfReader(BytesIO(data))
        after = PdfReader(BytesIO(exported))
        self.assertEqual(len(after.pages), 2)
        self.assertEqual(after.pages[0].extract_text(), before.pages[0].extract_text())
        second = after.pages[1].extract_text()
        self.assertNotIn("Mira Vale", second)
        self.assertIn("R. Quinn", second)
        self.assertIn("Status: Active", second)
        self.assertEqual(after.pages[1].mediabox, before.pages[1].mediabox)
        self.assertNotIn("Mira Vale", str(after.metadata))

    def test_import_rejects_annotated_layout_and_retains_review_text(self):
        from veil_engine.pdf_layout_export import review_pdf_layout

        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((40, 80), "Fictional Morgan Example")
            page.add_text_annot((40, 125), "Fictional annotation")
            data = document.tobytes()
        parsed = parse_snapshot(data, "fixture.pdf")
        reviewed = review_pdf_layout(data, parsed)
        self.assertEqual(reviewed["text"], parsed["text"])
        self.assertEqual(reviewed["pdf_layout_reason"], "annotations_or_forms")
        self.assertFalse(reviewed.get("pdf_layout_export", False))
