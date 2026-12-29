"""Local-only document extraction. No detector or network dependencies are loaded here."""
import csv
import io
import logging
from itertools import islice
from pathlib import Path, PurePosixPath
import stat
import unicodedata
from zipfile import ZipFile, BadZipFile

MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_TEXT_BYTES = 500_000
MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
MAX_MEMBER_BYTES = 32 * 1024 * 1024
MAX_MEMBERS = 4096
MAX_WORKBOOK_CELLS = 1_000_000
MAX_WORKBOOK_COLUMNS = 4096
MAX_STRUCTURED_CELLS = 25_000
SUPPORTED_TYPES = {"txt", "docx", "pdf", "csv", "xlsx", "pptx"}
PDF_WARNING = "This PDF may be scanned or image-based. OCR is not yet supported."


class DocumentError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _join(parts):
    result = []
    size = 0
    for part in parts:
        if not part:
            continue
        size += len(part.encode("utf-8")) + (1 if result else 0)
        if size > MAX_TEXT_BYTES:
            raise DocumentError("text_too_large", "Extracted text exceeds the 500,000-byte limit. Use a smaller document.")
        result.append(part)
    return "\n".join(result)


def _read_text(source):
    try:
        text = source.getvalue().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise DocumentError("encoding", "This file is not valid UTF-8. Save it as UTF-8 and try again.") from None
    if "\x00" in text:
        raise DocumentError("invalid_file", "This file contains binary data. Choose a plain-text UTF-8 file.")
    return text


def _txt(path):
    return _read_text(path), None, []


def _docx(source):
    from docx import Document
    from veil_engine.docx_export import extract_docx
    from lxml import etree

    excluded = set()
    with ZipFile(source) as archive:
        for name in archive.namelist():
            lower = name.lower()
            if lower.startswith(("word/media/", "word/embeddings/")):
                excluded.add("images or embedded objects")
            if lower.startswith(("word/comments", "word/endnotes", "word/footnotes")):
                excluded.add("comments or notes")
            if lower.startswith(("docprops/", "customxml/")):
                excluded.add("document properties or custom data")
            if lower.startswith("word/") and lower.endswith(".xml"):
                root = xml_root(archive.read(name))
                for node in root.iter():
                    tag = etree.QName(node).localname if isinstance(node.tag, str) else ""
                    if tag in {"ins", "del", "moveFrom", "moveTo"}:
                        excluded.add("tracked changes")
                    if tag in {"txbxContent", "vanish", "webHidden"}:
                        excluded.add("text boxes or hidden runs")
                    if tag in {"object", "drawing", "pict"}:
                        excluded.add("images or embedded objects")
    warnings = [f"Word extraction may omit {item}." for item in sorted(excluded)]
    return extract_docx(Document(source)).text, None, warnings


class _PdfDiagnostics(logging.Handler):
    warning = False

    def emit(self, record):
        self.warning |= record.levelno >= logging.WARNING


def _pdf(path, page_texts=None):
    from pypdf import PdfReader, apply_configuration
    from pypdf.errors import LimitReachedError
    from pypdf.generic import ContentStream

    logger = logging.getLogger("pypdf")
    diagnostics = _PdfDiagnostics()
    propagate = logger.propagate
    logger.propagate = False
    logger.addHandler(diagnostics)
    try:
        with apply_configuration(
            maximum_declared_stream_length=MAX_MEMBER_BYTES,
            array_based_stream_maximum_output_length=MAX_MEMBER_BYTES,
            zlib_maximum_output_length=MAX_MEMBER_BYTES,
            lzw_maximum_output_length=MAX_MEMBER_BYTES,
            run_length_maximum_output_length=MAX_MEMBER_BYTES,
            brotli_maximum_output_length=MAX_MEMBER_BYTES,
            stream_decoding_work_maximum_length=MAX_ARCHIVE_BYTES,
            stream_parsing_work_maximum_count=200_000,
            # pypdf counts dictionary fields, not pages.
            page_tree_maximum_page_entries=64_000,
            page_tree_maximum_entries=4096,
            page_tree_maximum_depth=32,
            xform_maximum_invocations_per_extraction=1000,
            jbig2dec_binary=None,
        ):
            reader = PdfReader(path, root_object_recovery_limit=1000)
            if reader.is_encrypted:
                raise DocumentError("encrypted", "Password-protected PDFs are not supported. Choose an unlocked copy.")
            page_count = len(reader.pages)
            if page_count > 500:
                raise DocumentError("too_many_pages", "This PDF exceeds the 500-page limit. Use a smaller document.")
            text, warnings = _pdf_pages(reader, ContentStream, page_texts)
        if diagnostics.warning:
            warnings.append("The PDF structure required recovery or contained unsupported content. Review the extracted text for omissions.")
        return text, page_count, warnings
    except (LimitReachedError, RecursionError):
        raise DocumentError("pdf_complexity", "PDF structure or content streams exceed the parsing limit.") from None
    finally:
        logger.removeHandler(diagnostics)
        logger.propagate = propagate


def _pdf_pages(reader, content_stream, page_texts=None):
    all_sparse = True
    sparse_image_page = images = False
    root = reader.root_object
    names = root.get("/Names")
    embedded = bool(root.get("/AcroForm") or root.get("/AF")
                    or (names is not None and names.get_object().get("/EmbeddedFiles")))
    decoded_bytes = operations = forms = 0

    def scan(stream, resources, ancestors):
        nonlocal decoded_bytes, operations, forms, page_has_images
        if stream is None:
            return
        decoded_bytes += len(stream.get_data())
        if decoded_bytes > MAX_ARCHIVE_BYTES:
            raise DocumentError("pdf_complexity", "PDF content streams exceed the parsing limit.")
        commands = stream.operations
        operations += len(commands)
        if operations > 500_000:
            raise DocumentError("pdf_complexity", "PDF content streams contain too many operations.")
        for operands, operator in commands:
            if operator == b"INLINE IMAGE":
                page_has_images = True
            elif operator == b"Do" and resources:
                xobjects = resources.get("/XObject")
                if xobjects is None:
                    continue  # The extractor reports missing resource references.
                reference = xobjects.get_object().get(operands[0])
                if reference is None:
                    continue
                obj = reference.get_object()
                subtype = obj.get("/Subtype")
                if subtype == "/Image":
                    page_has_images = True
                elif subtype == "/Form":
                    forms += 1
                    key = id(obj)
                    if forms > 5000 or len(ancestors) >= 16 or key in ancestors:
                        raise DocumentError("pdf_complexity", "PDF forms repeat recursively or exceed the parsing limit.")
                    form_resources = obj.get("/Resources", resources)
                    scan(content_stream(obj, reader), form_resources.get_object(), (*ancestors, key))

    page_has_images = False

    def pages():
        nonlocal all_sparse, sparse_image_page, images, page_has_images, embedded
        for page in reader.pages:
            resources = page.get("/Resources")
            page_has_images = False
            forms_before = forms
            scan(page.get_contents(), resources.get_object() if resources is not None else None, ())
            if forms - forms_before > 1000:
                raise DocumentError("pdf_complexity", "This PDF page contains too many form invocations.")
            embedded |= bool(page.get("/Annots") or page.get("/AF"))
            content = page.extract_text() or ""
            sparse = sum(char.isalnum() for char in content) < 10
            all_sparse &= sparse
            sparse_image_page |= sparse and page_has_images
            images |= page_has_images
            if page_texts is not None:
                page_texts.append(content.replace("\r\n", "\n").replace("\r", "\n"))
            yield content

    text = _join(pages())
    warnings = [PDF_WARNING] if all_sparse or sparse_image_page else []
    if images:
        warnings.append("PDF pages contain images. Text inside images was omitted.")
    if embedded:
        warnings.append("PDF annotations, forms and attachments are outside text extraction.")
    return text, warnings


class _TableLayout:
    """Optional offsets recorded from the same values that form canonical text."""

    def __init__(self):
        self.cells = []
        self.offset = 0
        self.complete = True

    def line(self, value):
        if value:
            self.offset += len(value.replace("\r\n", "\n")) + 1

    def row(self, value, cells, table, row):
        offset = self.offset
        for column, cell in enumerate(cells):
            if cell and self.complete:
                if len(self.cells) == MAX_STRUCTURED_CELLS:
                    self.complete = False
                else:
                    self.cells.append({"table": table, "row": row, "column": column,
                                       "start": offset, "end": offset + len(cell)})
            offset += len(cell) + 3
        self.line(value)


def _frame_rows(frame, layout=None, table=0, first_row=0):
    for row, values in enumerate(frame.itertuples(index=False, name=None), first_row):
        cells = [str(cell).replace("\r", " ").replace("\n", " ") for cell in values]
        line = " | ".join(cells)
        if layout is not None:
            layout.row(line, cells, table, row)
        yield line


def csv_records(text):
    """Yield physical record text and values, with the same locators for review and export."""
    lines = io.StringIO(text, newline="").readlines()
    reader = csv.reader(lines, strict=True)
    previous = 0
    width = None
    try:
        for number, row in enumerate(reader, 1):
            record = "".join(lines[previous:reader.line_num])
            previous = reader.line_num
            if not record.strip():
                yield record, []
                continue
            if len(row) > MAX_WORKBOOK_COLUMNS:
                raise DocumentError("csv_complexity", "This CSV has too many columns.")
            if width is None:
                width = len(row)
            if len(row) != width:
                raise DocumentError("csv_width", f"CSV record {number} has {len(row)} fields; expected {width}.")
            yield record, row
    except csv.Error:
        raise DocumentError("invalid_file", "CSV quoting is malformed or a field exceeds the 131,072-character limit.") from None


def _csv(path, layout=None):
    text = _read_text(path)
    # A consistent alternative delimiter is ambiguous without the sender's intent.
    # Reject it only when the comma reader sees a single column.
    sample = text[:8192]
    alternative = False
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        if dialect.delimiter != ",":
            alternate_records = csv.reader(io.StringIO(text, newline=""), delimiter=dialect.delimiter, strict=True)
            widths = {len(row) for row in islice(alternate_records, 8) if row and any(field.strip() for field in row)}
            alternative = len(widths) == 1 and next(iter(widths)) > 1
    except csv.Error:
        pass

    def rows():
        for index, (_, row) in enumerate(csv_records(text)):
            if not row:
                continue
            if len(row) == 1 and alternative:
                raise DocumentError("csv_delimiter", "This CSV appears to use semicolons or tabs. Save it as comma-separated UTF-8 or import it as text.")
            cells = [value.replace("\r", " ").replace("\n", " ") for value in row]
            line = " | ".join(cells)
            if layout is not None:
                layout.row(line, cells, 0, index)
            yield line

    return _join(rows()), None, []


def xml_root(data):
    from lxml import etree
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    root = etree.fromstring(data, parser)
    if root.getroottree().docinfo.doctype:
        raise DocumentError("unsafe_xml", "XML document type declarations are unsupported.")
    return root


def _xlsx(path, layout=None):
    from openpyxl.utils.cell import range_boundaries
    import pandas as pd

    cell_count = 0
    formulas = hidden = False
    with ZipFile(path) as archive:
        sheets = [name for name in archive.namelist()
                  if name.startswith("xl/worksheets/") and name.endswith(".xml")]
        if len(sheets) > 100:
            raise DocumentError("xlsx_complexity", "This workbook has more than 100 worksheets.")
        for name in sheets:
            root = xml_root(archive.read(name))
            max_row = max_column = 0
            for node in root.iter():
                tag = node.tag.rsplit("}", 1)[-1] if isinstance(node.tag, str) else ""
                if tag in {"dimension", "c"}:
                    reference = node.get("ref" if tag == "dimension" else "r")
                    if reference:
                        _, _, column, row = range_boundaries(reference)
                        max_column = max(max_column, column)
                        max_row = max(max_row, row)
                if tag == "row" and node.get("r"):
                    max_row = max(max_row, int(node.get("r")))
                if tag == "c":
                    cell_count += 1
                formulas |= tag == "f"
                hidden |= tag in {"row", "col"} and node.get("hidden") in {"1", "true"}
                if tag == "t" and len(node.text or "") > 32_767:
                    raise DocumentError("xlsx_complexity", "A spreadsheet cell exceeds the supported size.")
            if (max_column > MAX_WORKBOOK_COLUMNS or max_row > MAX_WORKBOOK_CELLS
                    or max_column * max_row > MAX_WORKBOOK_CELLS or cell_count > MAX_WORKBOOK_CELLS):
                raise DocumentError("xlsx_complexity", "Spreadsheet dimensions exceed the supported parsing limit.")
        if "xl/sharedStrings.xml" in archive.namelist():
            strings = xml_root(archive.read("xl/sharedStrings.xml"))
            if len(strings) > MAX_WORKBOOK_CELLS or any(
                    sum(len(text) for text in entry.itertext()) > 32_767 for entry in strings):
                raise DocumentError("xlsx_complexity", "Spreadsheet shared strings exceed the supported limit.")
        hidden |= any(node.get("state") in {"hidden", "veryHidden"}
                      for node in xml_root(archive.read("xl/workbook.xml")).iter())

    def sheets_text():
        with pd.ExcelFile(path, engine="openpyxl",
                          engine_kwargs={"keep_links": False, "data_only": True}) as workbook:
            for table, name in enumerate(workbook.sheet_names):
                title = f"Sheet: {name}"
                if layout is not None:
                    layout.line(title)
                yield title
                frame = pd.read_excel(workbook, sheet_name=name, header=None,
                                      dtype=str, keep_default_na=False)
                yield from _frame_rows(frame, layout, table)
    warnings = ["Spreadsheet preview flattens cell values. Workbook layout, links, comments and objects are outside extraction."]
    if formulas:
        warnings.append("Formula cells use saved values when available. Formulas are never evaluated.")
    if hidden:
        warnings.append("Hidden sheets, rows or columns can contribute values to the preview.")
    return _join(sheets_text()), None, warnings


def _check_archive(path):
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_MEMBERS:
            raise DocumentError("archive_complexity", "This document contains too many package entries.")
        if sum(entry.file_size for entry in entries) > MAX_ARCHIVE_BYTES:
            raise DocumentError("archive_too_large", "This document expands beyond the safe parsing limit. Use a smaller document.")
        names = set()
        total = 0
        for entry in entries:
            name = entry.orig_filename
            canonical = unicodedata.normalize("NFC", name.rstrip("/")).casefold()
            mode = stat.S_IFMT(entry.external_attr >> 16)
            if (not name or len(name) > 1024 or name.startswith("/") or "\\" in name
                    or ":" in name or any(ord(char) < 32 for char in name)
                    or any(part in {"", ".", ".."} for part in name.rstrip("/").split("/"))
                    or canonical in names or mode not in {0, stat.S_IFREG, stat.S_IFDIR}):
                raise DocumentError("unsafe_archive", "The document contains an unsafe or duplicate package entry.")
            names.add(canonical)
            if entry.flag_bits & 1:
                raise DocumentError("encrypted", "Encrypted documents are not supported. Choose an unlocked copy.")
            lower = canonical.rsplit("/", 1)[-1]
            if (lower.endswith(".bin") and "vba" in lower) or "macroenabled" in lower:
                raise DocumentError("unsafe_archive", "Macro-enabled documents are unsupported.")
            if entry.file_size > MAX_MEMBER_BYTES:
                raise DocumentError("archive_too_large", "A document package entry exceeds the safe parsing limit.")
            with archive.open(entry) as stream:
                actual = 0
                signature = stream.read(4)
                if signature in {b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"}:
                    raise DocumentError("unsafe_archive", "Embedded ZIP archives are unsupported.")
                actual += len(signature)
                while block := stream.read(256 * 1024):
                    actual += len(block)
                    if actual > MAX_MEMBER_BYTES or total + actual > MAX_ARCHIVE_BYTES:
                        raise DocumentError("archive_too_large", "This document expands beyond the safe parsing limit.")
            total += actual
            if canonical.endswith((".xml", ".rels")):
                xml_root(archive.read(entry))
        types = "[Content_Types].xml"
        if types in archive.namelist():
            data = archive.read(types)
            if b"macroenabled" in data.lower() or b"vbaproject" in data.lower():
                raise DocumentError("unsafe_archive", "Macro-enabled documents are unsupported.")


def parse_document(file_path, max_file_bytes=None):
    # Compatibility entrypoint for local CLI/tests. Desktop uses the authorized byte snapshot.
    path = Path(file_path)
    limit = validate_limit(max_file_bytes)
    if path.suffix.lower().lstrip(".") not in SUPPORTED_TYPES:
        raise DocumentError("unsupported_type", "Choose a TXT, DOCX, PDF, CSV, XLSX, or PPTX document.")
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise DocumentError("invalid_file", "Select a regular document file.")
    try:
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
    except FileNotFoundError:
        raise DocumentError("missing_file", "The selected file no longer exists. Select it again.") from None
    except OSError:
        raise DocumentError("unreadable_file", "Veil cannot read this file. Check its permissions or select another copy.") from None
    return parse_snapshot(data, path.name, limit)


def validate_limit(limit):
    limit = MAX_FILE_BYTES if limit is None else limit
    if type(limit) is not int or not 1 <= limit <= MAX_FILE_BYTES:
        raise DocumentError("invalid_limit", "Choose an import limit no larger than 100 MB.")
    return limit


def parse_snapshot(data, name, max_file_bytes=None, *, include_structure=False, include_pdf_pages=False):
    limit = validate_limit(max_file_bytes)
    kind = PurePosixPath(name).suffix.lower().lstrip(".")
    if kind not in SUPPORTED_TYPES:
        raise DocumentError("unsupported_type", "Choose a TXT, DOCX, PDF, CSV, XLSX, or PPTX document.")
    if len(data) > limit:
        raise DocumentError("file_too_large", f"The file exceeds your {limit // (1024 * 1024)} MB import limit. Change it in Settings (maximum 100 MB).")
    if not data:
        raise DocumentError("empty_file", "The selected file is empty.")
    try:
        source = io.BytesIO(data)
        if kind in {"docx", "xlsx", "pptx"}:
            _check_archive(source)
        layout = _TableLayout() if include_structure and kind in {"csv", "xlsx"} else None
        pdf_page_texts = [] if include_pdf_pages and kind == "pdf" else None
        if kind == "pdf":
            text, pages, warnings = _pdf(source, pdf_page_texts)
        elif kind == "pptx":
            from veil_engine.native_format_export import extract_pptx
            text, pages, warnings = extract_pptx(source)
        elif kind in {"csv", "xlsx"}:
            text, pages, warnings = {"csv": _csv, "xlsx": _xlsx}[kind](source, layout)
        else:
            text, pages, warnings = {"txt": _txt, "docx": _docx}[kind](source)
        # Textareas normalize line endings; keep stored text and review offsets aligned.
        text = _join([text.replace("\r\n", "\n").replace("\r", "\n")])
        if not text.strip() and kind != "pdf":
            raise DocumentError("empty_document", "No readable text was found in this document.")
        result = {"text": text, "file_name": name, "file_type": kind,
                  "pages": pages, "warnings": warnings}
        if layout is not None:
            result["structure"] = {"complete": layout.complete, "cells": layout.cells}
        if pdf_page_texts is not None:
            result["pdf_page_texts"] = pdf_page_texts
        return result
    except (DocumentError, MemoryError):
        raise
    except PermissionError:
        raise DocumentError("unreadable_file", "Veil cannot read this file. Check its permissions or select another copy.") from None
    except ImportError:
        raise DocumentError("parser_unavailable", "Document parsing dependencies are missing. Install the Python requirements and restart Veil.") from None
    except (OSError, BadZipFile):
        raise DocumentError("invalid_file", "The document could not be read. It may be damaged, locked, or in the wrong format.") from None
    except Exception:
        # Never expose document contents or local paths in parser errors.
        raise DocumentError("invalid_file", "The document could not be parsed. It may be damaged, encrypted, or in the wrong format.") from None
