"""Create a reviewable, untagged page copy without copying the catalog.

Treat markup as PDF operations, never search/replace raw stream bytes. A
property list can itself contain strings, dictionaries and nested delimiters.
"""
from collections import Counter
from contextlib import contextmanager
from io import BytesIO

from PIL import Image, ImageChops
from pypdf import PdfReader, apply_configuration
from pypdf.generic import ContentStream, DecodedStreamObject, DictionaryObject, NameObject

from veil_engine.document_parser import (
    DocumentError, MAX_ARCHIVE_BYTES, MAX_FILE_BYTES, MAX_MEMBER_BYTES, MAX_PDF_STREAM_TOKENS,
)

TAG_WARNING = ("Original-layout export removes accessibility tags, links, attachments and invisible text. "
               "Check the preview and all images before sharing.")


def _unsupported():
    raise DocumentError("unsupported_structure",
                        "Veil could not safely remove PDF accessibility data. Use a fresh PDF.")


def _remove_properties(doc, owner):
    # Resource dictionaries can be inline, indirect, or shared across pages.
    # The complete dictionary is removed only on this disposable page copy.
    kind, value = doc.xref_get_key(owner, "Resources")
    if kind == "xref":
        owner = int(value.split()[0])
        key = "Properties"
    elif kind == "dict":
        key = "Resources/Properties"
    else:
        return
    if doc.xref_get_key(owner, key)[0] != "null":
        doc.xref_set_key(owner, key, "null")


def _strip(raw, *, tagged=True):
    if len(raw) > MAX_MEMBER_BYTES:
        _unsupported()
    decoded = DecodedStreamObject()
    decoded.set_data(raw)
    # Font codes must never pass through PDFDocEncoding or Unicode.
    content = ContentStream(decoded, None, forced_encoding="bytes")
    retained = []
    depth = 0
    for args, op in content.operations:
        if op in (b"BDC", b"BMC", b"MP", b"DP"):
            properties = op in (b"BDC", b"DP")
            if (len(args) != 1 + properties or not isinstance(args[0], NameObject)
                    or args[0] == "/OC" or (properties and (
                        not isinstance(args[1], (DictionaryObject, NameObject))
                        or isinstance(args[1], DictionaryObject) and "/OC" in args[1]))):
                _unsupported()
            if properties and not tagged and (
                    not isinstance(args[1], DictionaryObject)
                    or set(args[1]) - {"/MCID", "/Lang", "/Type", "/Attached", "/Subtype", "/BBox"}):
                raise DocumentError("unsupported_structure",
                                    "The PDF has unreviewed alternate content. Use a fresh PDF.")
            if op in (b"BDC", b"BMC"):
                depth += 1
        elif op == b"EMC":
            if args or not depth:
                _unsupported()
            depth -= 1
        else:
            retained.append((args, op))
    if depth:
        _unsupported()
    if len(retained) == len(content.operations):
        return raw  # No markup. Keep the original graphics precision and encoding.
    content.operations = retained
    return content.get_data()


def _pixels(page, fitz):
    side = max(page.rect.width, page.rect.height)
    if not 0 < side <= 14400:
        _unsupported()
    scale = min(1.5, 1200 / side)
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, annots=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _remove_invisible(page, fitz):
    # Only remove hidden text when no painted characters or pixels change.
    def trace():
        visible, invisible = [], []
        for span in page.get_texttrace():
            if span["type"] == 3 or span["opacity"] == 0:
                invisible.extend(box for _, _, _, box in span["chars"])
            else:
                visible.extend((code, round(x, 2), round(y, 2)) for code, _, (x, y), _ in span["chars"])
        return visible, invisible

    before, hidden = trace()
    if not hidden:
        return
    if len(hidden) > 2000:
        _unsupported()
    rotation = page.rotation
    if rotation:
        page.set_rotation(0)
    for x0, y0, x1, y1 in hidden:
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        page.add_redact_annot((x - .04, y - .04, x + .04, y + .04), fill=False, cross_out=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    if rotation:
        page.set_rotation(rotation)
    if trace() != (before, []):
        _unsupported()


def verify_untagged(document):
    """Also check non-page objects left in the garbage-collected file."""
    if document.embfile_count() or document.is_repaired or document.xref_length() > 100_000:
        _unsupported()
    forbidden = {"StructTreeRoot", "StructParent", "StructParents", "MarkInfo", "ParentTree",
                 "ActualText", "Alt", "AF", "EF", "EmbeddedFiles", "Metadata", "PieceInfo",
                 "OC", "OCProperties", "AcroForm", "OpenAction", "AA", "JS", "Properties"}
    for index in range(1, document.xref_length()):
        if any(document.xref_get_key(index, key)[0] != "null"
               for key in forbidden.intersection(document.xref_get_keys(index))):
            _unsupported()
        if document.xref_get_key(index, "Type")[1] in ("/EmbeddedFile", "/Filespec", "/StructElem", "/OCG", "/OCMD"):
            _unsupported()


def _copy_pages(source, target, fitz, *, tagged=True):
    # No forms, layers, edits to repaired PDFs, or page-level annotations.
    # Document-level attachments leave with the tag tree and Names dictionary.
    if any(source.xref_get_key(source.pdf_catalog(), key)[0] != "null"
           for key in ("AcroForm", "AF", "OCProperties", "Perms")):
        _unsupported()
    for page in source:
        if page.first_annot or page.first_widget:
            raise DocumentError("annotations_or_forms", "This PDF contains annotations or forms. Use a fresh PDF.")
        if page.cropbox != page.mediabox or page.mediabox.x0 or page.mediabox.y0:
            _unsupported()
    target.insert_pdf(source, links=False, annots=False, widgets=False)
    if target.xref_length() > 100_000:
        _unsupported()
    seen = set()
    budget = MAX_ARCHIVE_BYTES
    with apply_configuration(stream_parsing_work_maximum_count=MAX_PDF_STREAM_TOKENS,
                             maximum_declared_stream_length=MAX_MEMBER_BYTES):
        for page in target:
            for xref, *_ in page.get_xobjects():
                if xref in seen:
                    continue
                seen.add(xref)
                raw = target.xref_stream(xref)
                budget -= len(raw)
                if budget < 0:
                    _unsupported()
                target.update_stream(xref, _strip(raw, tagged=tagged))
                for key in ("StructParent", "StructParents"):
                    if key in target.xref_get_keys(xref):
                        target.xref_set_key(xref, key, "null")
            raw = page.read_contents()
            budget -= len(raw)
            if budget < 0:
                _unsupported()
            # Replace the page's Contents pointer. Other pages may share the
            # original stream or an array of streams with different suffixes.
            stream = target.get_new_xref()
            target.update_object(stream, "<<>>")
            target.update_stream(stream, _strip(raw, tagged=tagged))
            page.set_contents(stream)
            for key in ("StructParents", "StructParent", "Tabs"):
                if key in target.xref_get_keys(page.xref):
                    target.xref_set_key(page.xref, key, "null")
            if tagged:
                _remove_invisible(page, fitz)
    for owner in seen:
        _remove_properties(target, owner)
    for page in target:
        _remove_properties(target, page.xref)
    for index in range(1, target.xref_length()):
        if target.xref_get_key(index, "Subtype")[1] == "/Image":
            # An image XObject may retain an XMP stream even when the
            # document catalog is rebuilt. Drop the reference on the copy.
            for key in ("StructParent", "Metadata"):
                if key in target.xref_get_keys(index):
                    target.xref_set_key(index, key, "null")
    # Preserve the original drawing operations until final redaction.
    # An additional clean=True pass can change antialiasing of thin lines.
    result = target.tobytes(garbage=3, deflate=True)
    if len(result) > MAX_FILE_BYTES:
        _unsupported()
    return result


def _needs_clean_copy(source):
    if source.embfile_count():
        return True
    for page in source:
        if any(x > 0 and source.xref_get_key(x, "Metadata")[0] != "null"
               for x, *_ in page.get_images()):
            return True
        # Some producers leave marked content identifiers without a tag
        # tree. This is only a routing hint. _strip parses the operations.
        if b"/MCID" in page.read_contents():
            return True
    return False


@contextmanager
def layout_input(data, fitz):
    with fitz.open(stream=data, filetype="pdf") as source:
        if source.is_encrypted or source.is_repaired:
            _unsupported()
        tagged = (source.xref_get_key(source.pdf_catalog(), "StructTreeRoot")[0] != "null"
                  or source.xref_get_key(source.pdf_catalog(), "MarkInfo/Marked")[1] == "true")
        if not tagged and not _needs_clean_copy(source):
            yield source, False, 0
            return
        try:
            links = sum(len(page.get_links()) for page in source)
            with fitz.open() as copy:
                result = _copy_pages(source, copy, fitz, tagged=tagged)
        except (DocumentError, MemoryError):
            raise
        except Exception:
            _unsupported()
        with fitz.open(stream=result, filetype="pdf") as clean:
            verify_untagged(clean)
            # A page copy can expose text not present in the painted
            # layout. Mirror the saved-file check before offering this
            # new path, so the user reviews the full fallback extraction.
            if not tagged:
                reader = PdfReader(BytesIO(result), strict=True)
                for page, other in zip(clean, reader.pages, strict=True):
                    painted = Counter(c for c in page.get_text() if not c.isspace())
                    extracted = Counter(c for c in other.extract_text() if not c.isspace())
                    if painted != extracted:
                        _unsupported()
            if len(clean) != len(source):
                _unsupported()
            for old, new in zip(source, clean, strict=True):
                if old.rect != new.rect:
                    _unsupported()
                # Stream serialization can round a channel by one level.
                delta = ImageChops.difference(_pixels(old, fitz), _pixels(new, fitz))
                if any(high > 1 for _, high in delta.getextrema()):
                    _unsupported()
            yield clean, True, links
