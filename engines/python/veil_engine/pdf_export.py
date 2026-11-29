"""Render reviewed text into a fresh PDF and check its extracted content."""
from collections import Counter
from io import BytesIO
import html
import logging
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


def _content(text):
    return "".join(char for char in text if not char.isspace() and char not in DIRECTIONAL_MARKS)


def _reject_url(*args, **kwargs):
    raise ValueError("External resources are unavailable during PDF export.")


def export_pdf(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("There is no processed text to export.")
    if len(text.encode("utf-8")) > 5_000_000 or text.count("\n") > 100_000:
        raise ValueError("Processed text exceeds the PDF export size limit.")
    if any(unicodedata.category(char) == "Cc" and char not in "\t\n" for char in text):
        raise ValueError("PDF export cannot represent a control character in the preview.")
    try:
        from weasyprint import HTML
    except (ImportError, OSError):
        raise ValueError("The PDF renderer or its system font libraries are missing. Check the runtime installation.") from None

    paragraphs = "".join(f'<p dir="{_first_direction(line)}">{html.escape(line) or "&#160;"}</p>'
                         for line in text.split("\n"))
    glyphs = MissingGlyphs()
    logger = logging.getLogger("weasyprint")
    propagate = logger.propagate
    logger.propagate = False
    logger.addHandler(glyphs)
    try:
        rendered = HTML(string=f"<!doctype html><meta charset='utf-8'><style>{PAGE_CSS}</style>{paragraphs}",
                        url_fetcher=_reject_url).render()
        if len(rendered.pages) > 1000:
            raise ValueError("The PDF exceeds the 1,000-page export limit.")
        data = rendered.write_pdf()
    finally:
        logger.removeHandler(glyphs)
        logger.propagate = propagate
    if glyphs.missing:
        raise ValueError("The installed fonts cannot render every character. Save TXT or DOCX, or install fonts that cover the source.")
    if len(data) > MAX_PDF_BYTES:
        raise ValueError("The rendered PDF exceeds the output size limit.")

    pdf = PdfReader(BytesIO(data), strict=True)
    root = pdf.root_object
    if (pdf.is_encrypted or any(page.get("/Annots") for page in pdf.pages)
            or any(name in root for name in ("/AcroForm", "/Names", "/AA", "/OpenAction", "/Metadata"))):
        raise ValueError("The fresh PDF contains an unexpected structure.")
    expected = _content(text)
    actual = _content("".join(page.extract_text() for page in pdf.pages))
    # PDF extractors may return visual run order for mixed directional text.
    bidi = any(unicodedata.bidirectional(char) in {"R", "AL", "AN"} for char in expected)
    if (Counter(actual) != Counter(expected) if bidi else actual != expected):
        raise ValueError("PDF verification found missing or changed text. Save TXT or DOCX instead.")
    return data
