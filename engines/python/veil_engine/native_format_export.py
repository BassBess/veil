"""Edit reviewed occurrences in their source cells or slide text runs."""
from bisect import bisect_right
from collections import defaultdict
import csv
from io import BytesIO, StringIO
import posixpath
import re
from zipfile import ZipFile

from lxml import etree

from veil_engine.document_parser import DocumentError, MAX_FILE_BYTES, _join, parse_snapshot, xml_root

REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def _fail(message):
    raise DocumentError("unsupported_native_export", message)


def _ordered_parts(archive, directory, file, xpath):
    base = f"{directory}/{file}.xml"
    root = xml_root(archive.read(base))
    links = xml_root(archive.read(f"{directory}/_rels/{file}.xml.rels"))
    targets = {node.get("Id"): node.get("Target") for node in links if node.get("TargetMode") != "External"}
    for node in root.findall(xpath):
        target = targets.get(node.get(REL + "id"))
        if not target or "\\" in target:
            _fail("A source slide or worksheet has an unsupported relationship.")
        name = posixpath.normpath(target.lstrip("/") if target.startswith("/") else f"{directory}/{target}")
        if not name.startswith(directory + "/") or name not in archive.namelist():
            _fail("A source slide or worksheet is unavailable.")
        yield name


def _slide_runs(archive):
    for name in _ordered_parts(archive, "ppt", "presentation", f"{P}sldIdLst/{P}sldId"):
        part = xml_root(archive.read(name))
        # Only text stored in slide shapes and tables. Split at actual breaks
        # and fields rather than combining unrelated text into one target.
        groups = []
        tree = part.find(f"{P}cSld/{P}spTree")
        for para in (() if tree is None else tree.iter(A + "p")):
            run = []
            for item in para:
                node = item.find(A + "t") if item.tag == A + "r" else None
                if node is not None:
                    run.append(node)
                elif item.tag in {A + "br", A + "fld"} and run:
                    groups.append(run)
                    run = []
            if run:
                groups.append(run)
        yield name, part, groups


def _slide_text(nodes):
    return "".join(node.text or "" for node in nodes).replace("\r", " ").replace("\n", " ")


def extract_pptx(source):
    lines = []
    with ZipFile(source) as archive:
        for _, _, groups in _slide_runs(archive):
            lines.extend(_slide_text(nodes) for nodes in groups)
    return _join(lines), None, [
        "PowerPoint review covers selectable slide text. Notes, layouts, masters, fields, charts, and images can contain information outside review."
    ]


def _group_edits(source, spans, replacements, kind):
    starts = [span[0] for span in spans]
    groups = defaultdict(list)
    cursor = 0
    for edit in replacements:
        start, end, value, alias = (edit[key] for key in ("start", "end", "text", "replacement"))
        if (type(start) is not int or type(end) is not int or not cursor <= start < end <= len(source)
                or value != source[start:end] or not isinstance(alias, str) or not 1 <= len(alias) <= 1000
                or any(ord(c) < 32 for c in alias)):
            _fail("The approved replacements no longer match the imported document.")
        index = bisect_right(starts, start) - 1
        if index < 0 or end > spans[index][1]:
            if kind == "pptx":
                _fail("An approved PowerPoint selection crosses separate slide text regions. Review each region separately.")
            if kind == "xlsx" and (index < 0 or start >= spans[index][1]):
                _fail("An approved Excel selection starts outside an editable cell. Sheet headings and row separators cannot be replaced.")
            _fail("An approved range crosses a cell or slide text boundary. Review the parts separately.")
        first, _, key = spans[index]
        groups[key].append((start - first, end - first, alias))
        cursor = end
    return groups


def _replacement_text(text, edits):
    for start, end, alias in reversed(edits):
        text = text[:start] + alias + text[end:]
    return text


def _table_spans(parsed):
    layout = parsed["structure"]
    if not layout["complete"]:
        _fail("This document has more cells than Veil can safely map for export.")
    return [(cell["start"], cell["end"], (cell["table"], cell["row"], cell["column"]))
            for cell in layout["cells"]]


def _csv_bytes(data, groups):
    text = data.decode("utf-8-sig")
    # Use the reader's physical line offsets to retain untouched records and
    # distinguish newlines inside quoted fields from record separators.
    physical = StringIO(text, newline="")
    lines = physical.readlines()
    reader = csv.reader(lines, strict=True)
    edits_by_row = defaultdict(dict)
    for (_, row, column), edits in groups.items():
        edits_by_row[row][column] = edits
    fields = re.compile(r'(?:"(?:[^"]|"")*"|[^,]*)')
    output = []
    previous = 0
    row_index = 0
    for row in reader:
        record = "".join(lines[previous:reader.line_num])
        previous = reader.line_num
        if not row:
            output.append(record)
            continue
        edits = edits_by_row.get(row_index)
        row_index += 1
        if not edits:
            output.append(record)
            continue
        ending = next((marker for marker in ("\r\n", "\n", "\r") if record.endswith(marker)), "")
        body = record.removesuffix(ending)
        raw = []
        offset = 0
        for column, value in enumerate(row):
            match = fields.match(body, offset)
            stop = match.end()
            raw_field = match.group()
            if column in edits:
                value = _replacement_text(value, edits[column])
                if value.lstrip().startswith(("=", "+", "-", "@")):
                    _fail("A CSV replacement would produce a formula-like field. Use a bracketed pseudonym.")
                if raw_field.startswith('"') or any(char in value for char in ',"\r\n') or (len(row) == 1 and not value):
                    value = '"' + value.replace('"', '""') + '"'
                raw_field = value
            raw.append(raw_field)
            if column < len(row) - 1 and body[stop:stop + 1] != ",":
                _fail("A CSV field could not be safely located.")
            offset = stop + 1
        if stop != len(body):
            _fail("A CSV record could not be safely located.")
        output.append(",".join(raw) + ending)
    encoding = "utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf-8"
    return "".join(output).encode(encoding)


def _rewrite(archive, parts):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as output:
        output.comment = archive.comment
        for info in archive.infolist():
            replacement = parts.get(info.filename)
            output.writestr(info, archive.read(info) if replacement is None else etree.tostring(replacement))
    return buffer.getvalue()


def _xlsx_values(data, keys):
    from openpyxl import load_workbook

    sheets = defaultdict(set)
    for table, row, column in keys:
        sheets[table].add((row, column))
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
    try:
        values = {}
        for table, coordinates in sheets.items():
            sheet = workbook.worksheets[table]
            first_row = min(row for row, _ in coordinates)
            last_row = max(row for row, _ in coordinates)
            last_column = max(column for _, column in coordinates)
            for row, cells in enumerate(sheet.iter_rows(min_row=first_row + 1,
                    max_row=last_row + 1, max_col=last_column + 1, values_only=True), first_row):
                for column, value in enumerate(cells):
                    if (row, column) in coordinates:
                        values[table, row, column] = value
        return values
    finally:
        workbook.close()


def _xlsx_bytes(data, canonical, groups, review):
    from openpyxl.utils.cell import get_column_letter

    original = _xlsx_values(data, groups)
    expected_values = {}
    with ZipFile(BytesIO(data)) as archive:
        names = list(_ordered_parts(archive, "xl", "workbook", f"{S}sheets/{S}sheet"))
        parts, cells = {}, {}
        obsolete = set()
        numeric_inputs = 0
        for (table, row, column), edits in groups.items():
            name = names[table]
            if name not in parts:
                parts[name] = xml_root(archive.read(name))
                cells[name] = {cell.get("r"): cell for cell in parts[name].iter(S + "c")}
            address = f"{get_column_letter(column + 1)}{row + 1}"
            cell = cells[name].get(address)
            location = f"Worksheet {table + 1}, cell {address}"
            if cell is None:
                _fail(f"{location} could not be safely located.")
            if cell.find(S + "f") is not None:
                _fail(f"{location} is a formula result. Review the editable inputs instead.")
            stored = cell.findtext(S + "v")
            if stored is not None and cell.get("t", "n") in {"n", "b"}:
                numeric_inputs += 1
            if cell.get("t") == "s" and stored is not None:
                obsolete.add(int(stored))
            for child in list(cell):
                if child.tag in {S + "v", S + "is"}:
                    cell.remove(child)
            cell.set("t", "inlineStr")
            inline = etree.SubElement(cell, S + "is")
            node = etree.SubElement(inline, S + "t", {SPACE: "preserve"})
            key = table, row, column
            value = original.get(key)
            if isinstance(value, str):
                # Review projects CR and LF to one space per character.
                if value.replace("\r", " ").replace("\n", " ") != canonical[key]:
                    _fail(f"{location} does not match the reviewed cell text.")
            else:
                value = canonical[key]
            expected_values[key] = node.text = _replacement_text(value, edits)
        if obsolete:
            # Remove an old shared value only after every cell reference is gone.
            for name in names:
                sheet = parts.get(name)
                if sheet is None:
                    sheet = xml_root(archive.read(name))
                for cell in sheet.iter(S + "c"):
                    if cell.get("t") == "s":
                        obsolete.discard(int(cell.findtext(S + "v")))
            if obsolete:
                shared = xml_root(archive.read("xl/sharedStrings.xml"))
                for index in obsolete:
                    item = shared[index]
                    item.clear()
                    etree.SubElement(item, S + "t").text = ""
                parts["xl/sharedStrings.xml"] = shared
        review["xlsx_inputs_converted_to_text"] = numeric_inputs
        output = _rewrite(archive, parts)
    if len(output) > MAX_FILE_BYTES or _xlsx_values(output, groups) != expected_values:
        _fail("Veil could not verify the saved workbook cell values.")
    return output


def _replace_slide_runs(nodes, edits):
    boundaries = [0]
    for node in nodes:
        boundaries.append(boundaries[-1] + len(node.text or ""))
    for start, end, alias in reversed(edits):
        left = bisect_right(boundaries, start) - 1
        right = bisect_right(boundaries, end - 1) - 1
        before = nodes[left].text[:start - boundaries[left]]
        after = (nodes[right].text or "")[end - boundaries[right]:]
        nodes[left].text = before + alias + (after if left == right else "")
        nodes[left].set(SPACE, "preserve")
        for index in range(left + 1, right + 1):
            nodes[index].text = after if index == right else ""


def _pptx_bytes(data, source, replacements):
    with ZipFile(BytesIO(data)) as archive:
        spans, runs_to_edit, offset = [], {}, 0
        for name, root, runs in _slide_runs(archive):
            for nodes in runs:
                value = _slide_text(nodes)
                if value:
                    index = len(spans)
                    spans.append((offset, offset + len(value), index))
                    runs_to_edit[index] = name, root, nodes
                    offset += len(value) + 1
        groups = _group_edits(source, spans, replacements, "pptx")
        parts = {}
        for index, edits in groups.items():
            name, root, nodes = runs_to_edit[index]
            _replace_slide_runs(nodes, edits)
            parts[name] = root
        return _rewrite(archive, parts)


def export_native(data, kind, source, replacements, *, review=None):
    if kind not in {"csv", "xlsx", "pptx"} or not isinstance(replacements, list) or not replacements:
        _fail("Choose a supported imported file and process reviewed replacements first.")
    name = f"document.{kind}"
    parsed = parse_snapshot(data, name, include_structure=True)
    if source != parsed["text"]:
        _fail("The reviewed text no longer matches the imported file.")
    if kind == "pptx":
        output = _pptx_bytes(data, source, replacements)
    else:
        spans = _table_spans(parsed)
        groups = _group_edits(source, spans, replacements, kind)
        if kind == "csv":
            output = _csv_bytes(data, groups)
        else:
            output = _xlsx_bytes(data, {key: source[start:end] for start, end, key in spans}, groups,
                                 review if review is not None else {})
    expected = _replacement_text(source, [(r["start"], r["end"], r["replacement"]) for r in replacements])
    if len(output) > MAX_FILE_BYTES or parse_snapshot(output, name)["text"] != expected:
        _fail("Veil could not verify the saved text against the reviewed replacements.")
    return output
