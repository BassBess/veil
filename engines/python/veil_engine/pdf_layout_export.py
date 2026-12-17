"""Layout-preserving PDF export for the local desktop preview."""
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass
import re

from veil_engine.document_parser import DocumentError, MAX_FILE_BYTES, MAX_TEXT_BYTES, parse_snapshot


@dataclass
class Glyph:
    char: str
    box: tuple
    origin: tuple
    size: float
    line: int
    horizontal: bool
    color: int


@dataclass
class LayoutExport:
    pdf: bytes
    unreviewed_pages: list[int]
    removed_links: int


def _fail(message, page=None):
    if page is not None:
        message = f"Page {page + 1}: {message}"
    raise DocumentError("pdf_layout_unsupported", message + " Use the regular PDF export for a fresh layout.")


def _glyphs(page, fitz):
    flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
    glyphs = []
    for block in page.get_text("rawdict", flags=flags)["blocks"]:
        for line in block.get("lines", ()):
            line_start = len(glyphs)
            horizontal = line["dir"] == (1.0, 0.0) and line["wmode"] == 0
            for span in line["spans"]:
                for char in span["chars"]:
                    glyphs.append(Glyph(
                        char["c"], char["bbox"], char["origin"], span["size"],
                        line_start, horizontal, span["color"],
                    ))
            # PDF extraction ordinarily joins lines with whitespace.
            glyphs.append(Glyph("\n", (), (), 0, line_start, horizontal, 0))
    return glyphs


def _visible(glyphs):
    return Counter(
        (glyph.char, tuple(round(value, 2) for value in glyph.origin))
        for glyph in glyphs if not glyph.char.isspace()
    )


def _normalize_for_layout(text):
    """Collapse whitespace while retaining offsets into the original sequence."""
    tokens = []
    offsets = []
    for word in re.finditer(r"\S+", text):
        if tokens:
            offsets.append(offsets[-1] + 1)
        tokens.append(word.group())
        offsets.extend(range(word.start(), word.end()))
    return " ".join(tokens), offsets


def _unique_position(text, value):
    start = text.find(value)
    return start if start >= 0 and text.find(value, start + 1) == -1 else None


def _token_edges(text, start, end):
    def word_character(index):
        return 0 <= index < len(text) and (text[index].isalnum() or text[index] == "_")

    return word_character(start - 1), word_character(end)


def _placement(page, glyphs, canonical, rendered, start, end, alias):
    source_text, source_offsets = canonical
    glyph_text, glyph_offsets = rendered
    first = bisect_left(source_offsets, start)
    last = bisect_left(source_offsets, end - 1)
    if (last >= len(source_offsets) or source_offsets[first] != start
            or source_offsets[last] != end - 1
            or source_text[first].isspace() or source_text[last].isspace()):
        _fail("An approved range begins or ends with unmapped spacing.", page)
    value = source_text[first:last + 1]
    match = first
    if source_text != glyph_text:
        # An ordering difference invalidates ordinal mapping. Even a single
        # duplicated value on either side makes the fallback ambiguous.
        match = _unique_position(glyph_text, value)
        if (_unique_position(source_text, value) != first or match is None
                or _token_edges(source_text, first, last + 1)
                != _token_edges(glyph_text, match, match + len(value))):
            _fail("The approved text cannot be located uniquely on this page.", page)
    glyph_start = glyph_offsets[match]
    glyph_end = glyph_offsets[match + len(value) - 1]
    if glyphs[glyph_start].line != glyphs[glyph_end].line or not glyphs[glyph_start].horizontal:
        _fail("An approved range wraps across lines or uses unsupported text direction.", page)
    return glyph_start, glyph_end + 1, alias


def _placements(source, page_texts, page_glyphs, replacements):
    if len(page_texts) != len(page_glyphs) or "\n".join(filter(None, page_texts)) != source:
        _fail("The reviewed text could not be mapped to the original pages.")
    bounds = []
    cursor = 0
    for part in page_texts:
        start = cursor + int(bool(part and cursor))
        cursor = start + len(part)
        bounds.append((start, cursor))
    page_ends = [end for _, end in bounds]

    edits = {}
    page_maps = {}
    cursor = 0
    for replacement in replacements:
        start, end = replacement["start"], replacement["end"]
        alias = replacement["replacement"]
        if (type(start) is not int or type(end) is not int or not cursor <= start < end <= len(source)
                or replacement["text"] != source[start:end]
                or not isinstance(alias, str) or not 1 <= len(alias) <= 1000
                or not alias.isascii() or not alias.isprintable() or not alias.strip()):
            _fail("A reviewed range or pseudonym cannot be exported in place.")
        page = bisect_right(page_ends, start)
        page_start, page_end = bounds[page]
        if start < page_start or end > page_end:
            _fail("An approved range crosses a page boundary.", page)
        glyphs = page_glyphs[page]
        if page not in page_maps:
            page_maps[page] = (
                _normalize_for_layout(page_texts[page]),
                _normalize_for_layout("".join(glyph.char for glyph in glyphs)),
            )
        canonical, rendered = page_maps[page]
        edit = _placement(page, glyphs, canonical, rendered, start - page_start, end - page_start, alias)
        edits.setdefault(page, []).append(edit)
        cursor = end
    return edits


def _edit_page(page, glyphs, edits, fitz):
    if page.rotation:
        _fail("An approved range is on a rotated page.", page.number)
    images = [fitz.Rect(image["bbox"]) for image in page.get_image_info()]
    planned = []
    for start, end, alias in edits:
        selected = [glyph for glyph in glyphs[start:end] if not glyph.char.isspace()]
        first = selected[0]
        area = fitz.Rect(first.box)
        for glyph in selected[1:]:
            area |= fitz.Rect(glyph.box)
        if area.is_empty or area.is_infinite or not page.rect.contains(area):
            _fail("An approved range clips the edge of a page.", page.number)
        if any(area.intersects(image) for image in images):
            _fail("An approved range overlaps an image.", page.number)
        # Use a strip through the selected glyphs to avoid adjacent lines.
        strip = fitz.Rect(area.x0 + 0.01, first.origin[1] - first.size * 0.35,
                          area.x1 - 0.01, first.origin[1] - first.size * 0.15)
        touched = [
            index for index, glyph in enumerate(glyphs)
            if not glyph.char.isspace() and strip.intersects(fitz.Rect(glyph.box))
        ]
        expected = [index for index in range(start, end) if not glyphs[index].char.isspace()]
        if touched != expected:
            _fail("An approved range overlaps neighbouring text or uses incompatible glyphs.", page.number)
        width = fitz.get_text_length(alias, fontname="helv", fontsize=first.size)
        size = min(first.size, first.size * (area.x1 - first.origin[0]) / width)
        if size < first.size * 0.8 or size < 4:
            _fail("A pseudonym is too long for its original space. Choose a shorter pseudonym.", page.number)
        if any(area.intersects(previous[0]) for previous in planned):
            _fail("Two approved replacements overlap on the page.", page.number)
        planned.append((area, strip, first, size, alias))

    for _, strip, _, _, _ in planned:
        page.add_redact_annot(strip, fill=False, cross_out=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)

    removed = {index for start, end, _ in edits for index in range(start, end)}
    expected = _visible(glyph for index, glyph in enumerate(glyphs) if index not in removed)
    if _visible(_glyphs(page, fitz)) != expected:
        _fail("Veil could not verify removal of the original glyphs and preservation of surrounding text.", page.number)

    for _, _, first, size, alias in planned:
        if page.insert_text(first.origin, alias, fontname="helv", fontsize=size,
                            color=fitz.sRGB_to_pdf(first.color)) != 1:
            _fail("Veil could not place a pseudonym on the page.", page.number)
    updated = _glyphs(page, fitz)
    for area, _, first, _, alias in planned:
        placed = [glyph.char for glyph in updated
                  if not glyph.char.isspace()
                  and abs(glyph.origin[1] - first.origin[1]) < 0.02
                  and area.x0 - 0.02 <= glyph.origin[0] < area.x1 - 0.02]
        if "".join(placed) != "".join(alias.split()):
            _fail("Veil could not verify the placed pseudonym.", page.number)


def export_pdf_layout(data, source, replacements):
    try:
        import pymupdf as fitz
    except ImportError:
        _fail("The local PDF layout preview needs PyMuPDF in Veil's development environment.")
    if (not isinstance(source, str) or len(source.encode("utf-8")) > MAX_TEXT_BYTES
            or not isinstance(replacements, list) or not 1 <= len(replacements) <= 2000):
        _fail("Process the original PDF before exporting its layout.")
    parsed = parse_snapshot(data, "document.pdf", include_pdf_pages=True)
    if parsed["text"] != source:
        _fail("The reviewed text no longer matches the original PDF.")
    previous_heights = fitz.TOOLS.set_small_glyph_heights()
    fitz.TOOLS.set_small_glyph_heights(True)
    try:
        with fitz.open(stream=data, filetype="pdf") as original, fitz.open() as output:
            catalog = original.pdf_catalog()
            blocked = ("AcroForm", "AF", "OCProperties", "StructTreeRoot", "Perms")
            if (original.is_repaired or original.is_encrypted or original.embfile_count()
                    or any(original.xref_get_key(catalog, key)[0] != "null" for key in blocked)):
                _fail("This PDF has repaired, protected, tagged, layered, or interactive content.")
            unreviewed_pages = []
            removed_links = 0
            for page in original:
                number = page.number + 1
                if page.first_annot or page.first_widget:
                    _fail(f"Page {number} contains annotations or form fields.")
                if any(span["type"] == 3 or span["opacity"] == 0 for span in page.get_texttrace()):
                    _fail(f"Page {number} contains hidden text.")
                if not page.get_text().strip():
                    unreviewed_pages.append(number)
                removed_links += len(page.get_links())
            # Copy page graphics into a fresh container without document metadata,
            # embedded files, outlines, or the original file's previous revisions.
            output.insert_pdf(original, links=False, annots=False, widgets=False)
            glyphs = [_glyphs(page, fitz) for page in output]
            edits = _placements(source, parsed["pdf_page_texts"], glyphs, replacements)
            expected = []
            for index, page in enumerate(output):
                if index in edits:
                    _edit_page(page, glyphs[index], edits[index], fitz)
                expected.append(_visible(_glyphs(page, fitz)))
            result = output.tobytes(garbage=4, clean=True, deflate=True)
        if len(result) > MAX_FILE_BYTES:
            _fail("The exported PDF exceeds the local document size limit.")
        with fitz.open(stream=result, filetype="pdf") as reopened:
            if reopened.page_count != len(expected) or any(
                _visible(_glyphs(page, fitz)) != expected[index] for index, page in enumerate(reopened)
            ):
                _fail("Veil could not verify the saved PDF text.")
            if any(reopened.xref_get_key(page.xref, "Annots") not in {("null", "null"), ("array", "[]")}
                   for page in reopened):
                _fail("Veil could not verify removal of interactive elements.")
        return LayoutExport(result, unreviewed_pages, removed_links)
    except (DocumentError, MemoryError):
        raise
    except Exception:
        _fail("Veil could not rewrite and verify this PDF layout.")
    finally:
        fitz.TOOLS.set_small_glyph_heights(bool(previous_heights))
