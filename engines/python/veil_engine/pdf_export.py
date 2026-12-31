"""Render reviewed text into a fresh PDF and check its extracted content."""
from io import BytesIO
import html
import logging
import re
import unicodedata

from pypdf import PdfReader

MAX_PDF_BYTES = 60_000_000
DIRECTIONAL_MARKS = "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
PAGE_CSS = """
@page { size: A4; margin: 14mm 16mm; }
body { font-family: sans-serif; font-size: 11pt; }
p { white-space: pre-wrap; overflow-wrap: anywhere; margin: 0 0 6pt; }
"""


class MissingGlyphs(logging.Handler):
    missing = False

    def emit(self, record):
        self.missing |= str(record.msg).startswith(".notdef glyph")


def _first_direction(line):
    return next(("rtl" if direction in {"R", "AL"} else "ltr"
                 for char in line if (direction := unicodedata.bidirectional(char))
                 in {"L", "R", "AL"}), "ltr")


_ALIAS = re.compile(r"\[[A-Z][A-Z0-9_]{0,63}\]")


def _paragraph(line):
    direction = _first_direction(line)
    body = html.escape(line) or "&#160;"
    # In an Arabic paragraph the brackets are neutral. If Pango resolves
    # them separately from the identifier, readers can extract ]PERSON_001[.
    # Isolate complete ASCII tokens without inserting directional characters
    # into the reviewed text or interpreting user-provided HTML.
    if direction == "rtl" and "[" in line:
        body = _ALIAS.sub(r'<bdi dir="ltr">\g<0></bdi>', body)
    return f'<p dir="{direction}">{body}</p>'


def _content(text):
    return "".join(char for char in text if not char.isspace() and char not in DIRECTIONAL_MARKS)


def _reject_url(*args, **kwargs):
    raise ValueError("External resources are unavailable during PDF export.")


def _visual_box(box):
    """Read Pango's visual clusters while retaining the scalars within each cluster."""
    from weasyprint.text.ffi import ffi, pango

    layout = box.pango_layout
    layout.reactivate(box.style)
    try:
        pango.pango_layout_set_single_paragraph_mode(layout.layout, True)
        line, _ = layout.get_first_line()
        encoded = layout.text.encode()
        pieces = []
        runs = line.runs
        while runs != ffi.NULL:
            run = runs.data
            runs = runs.next
            start = run.item.offset
            length = run.item.length
            offsets = dict.fromkeys(run.glyphs.log_clusters[i] for i in range(run.glyphs.num_glyphs))
            boundaries = sorted(offsets.keys() | {length})
            ends = dict(zip(boundaries, boundaries[1:]))
            pieces.extend(encoded[start + offset:start + ends[offset]].decode() for offset in offsets)
        return _content("".join(pieces))
    finally:
        layout.deactivate()


def _pdf_text_objects(page):
    """Decode text objects in the pinned renderer's emitted glyph order."""
    from pypdf.generic import ByteStringObject, ContentStream
    from pypdf.generic._font import Font

    resources = page["/Resources"]
    fonts = {}
    font = None
    group = []
    for operands, operator in ContentStream(page.get("/Contents"), page.pdf, "bytes").operations:
        # The PDF writer can merge adjacent BT/ET pairs. A new text matrix
        # establishes the origin of each laid-out box in this renderer.
        if operator in {b"BT", b"ET", b"Tm"}:
            if text := _content("".join(group)):
                yield text
            group = []
        elif operator == b"Tf":
            key = operands[0]
            if key not in fonts:
                fonts[key] = Font.from_font_resource(resources["/Font"][key])
            font = fonts[key]
        elif operator in {b"TJ", b"Tj"}:
            for operand in operands[0] if operator == b"TJ" else operands:
                if not isinstance(operand, ByteStringObject):
                    continue
                if isinstance(font.encoding, str):
                    encoded = operand.decode(font.encoding, "surrogatepass")
                else:
                    encoded = "".join(font.encoding.get(byte, chr(byte)) for byte in operand)
                group.append("".join(font.character_map.get(char, char) for char in encoded))
        elif operator in {b"'", b'"'}:
            raise ValueError("Unexpected text operator")


def _verified_bidi(text, rendered, pdf):
    from weasyprint.formatting_structure.boxes import TextBox

    # Plain PDF extraction applies its own bidi heuristics. For generated PDFs
    # compare each page's text objects with the visual order of the source layout.
    logical = []
    for laid_out, page in zip(rendered.pages, pdf.pages, strict=True):
        boxes = [box for box in laid_out._page_box.descendants() if isinstance(box, TextBox)]
        logical.extend(box.text for box in boxes)
        visual = [value for box in boxes if _content(box.text) and (value := _visual_box(box))]
        if visual != list(_pdf_text_objects(page)):
            return False
    return _content("".join(logical)) == _content(text)


def export_pdf(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("There is no processed text to export.")
    if len(text.encode("utf-8")) > 5_000_000 or text.count("\n") > 100_000:
        raise ValueError("Processed text exceeds the PDF export size limit.")
    # U+00AD marks a discretionary break. Shaping may silently discard
    # it or insert a hyphen at the new page width. Resolve the hint before
    # laying out and comparing, preserving every printable hyphen.
    text = text.replace("\u00ad", "")
    if not text.strip():
        raise ValueError("There is no processed text to export.")
    if any(unicodedata.category(char) == "Cc" and char not in "\t\n" for char in text):
        raise ValueError("PDF export cannot represent a control character in the preview.")
    try:
        from weasyprint import HTML
    except (ImportError, OSError):
        raise ValueError("The PDF renderer or its system font libraries are missing. Check the runtime installation.") from None

    paragraphs = "".join(_paragraph(line) for line in text.split("\n"))
    # Retry only font/round-trip failures. Every attempt runs the full verifier.
    # A precomposed ligature and an ordinary letter sequence can use
    # the same glyph ID but need different ToUnicode entries. Preserve
    # the actual source scalars by disabling optional substitutions here.
    base_css = PAGE_CSS
    if any("\ufb00" <= ch <= "\ufb06" for ch in text):
        base_css += "\nbody { font-variant-ligatures: none; }"
    for family in (None, '"DejaVu Sans", Arial, sans-serif', '"Liberation Sans", "Times New Roman", serif'):
        css = base_css if family is None else base_css + "\nbody { font-family: " + family + "; }"
        try:
            return _render_pdf(text, paragraphs, HTML, css)
        except _FontMismatch as error:
            last = error
    raise last


class _FontMismatch(ValueError):
    pass


def _render_pdf(text, paragraphs, HTML, css):
    glyphs = MissingGlyphs()
    logger = logging.getLogger("weasyprint")
    propagate = logger.propagate
    logger.propagate = False
    logger.addHandler(glyphs)
    try:
        rendered = HTML(string=f"<!doctype html><meta charset='utf-8'><style>{css}</style>{paragraphs}",
                        url_fetcher=_reject_url).render()
        if len(rendered.pages) > 1000:
            raise ValueError("The PDF exceeds the 1,000-page export limit.")
        data = rendered.write_pdf()
    finally:
        logger.removeHandler(glyphs)
        logger.propagate = propagate
    # A fallback box from LastResort can round-trip the Unicode scalar
    # through ToUnicode without displaying it or emitting a .notdef warning.
    if glyphs.missing or any(font.family in {".LastResort", "LastResort", "Last Resort"}
                             for font in rendered.fonts.values()):
        raise _FontMismatch("The installed fonts cannot render every character. Save TXT or DOCX, or install fonts that cover the source.")
    if len(data) > MAX_PDF_BYTES:
        raise ValueError("The rendered PDF exceeds the output size limit.")

    pdf = PdfReader(BytesIO(data), strict=True)
    root = pdf.root_object
    if (pdf.is_encrypted or any(page.get("/Annots") for page in pdf.pages)
            or any(name in root for name in ("/AcroForm", "/Names", "/AA", "/OpenAction", "/Metadata"))):
        raise ValueError("The fresh PDF contains an unexpected structure.")
    expected = _content(text)
    bidi = any(unicodedata.bidirectional(char) in {"R", "AL", "AN"} for char in expected)
    if bidi:
        try:
            verified = _verified_bidi(text, rendered, pdf)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            verified = False
    else:
        verified = _content("".join(page.extract_text() for page in pdf.pages)) == expected
    if not verified:
        raise _FontMismatch("PDF text order or content could not be verified. Save TXT or DOCX instead.")
    return data
