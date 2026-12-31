"""Edit reviewed occurrences in their source cells or slide text runs."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from copy import deepcopy
import csv
from io import BytesIO, StringIO
from itertools import zip_longest
import posixpath
import re
from zipfile import ZipFile

from lxml import etree

from veil_engine.document_parser import (
    DocumentError, MAX_FILE_BYTES, _join, csv_delimiter, csv_records,
    parse_snapshot, text_encoding, xml_root,
)
from veil_engine.office_package import rewrite_package
from veil_engine.strict_workbook import REL, STRICT_REL, SHEET, STRICT_SHEET, reader_view

P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def _fail(message):
    raise DocumentError("unsupported_native_export", message)


def _ordered_parts(archive, directory, file, xpath, relationship_type=None):
    base = f"{directory}/{file}.xml"
    root = xml_root(archive.read(base))
    links = xml_root(archive.read(f"{directory}/_rels/{file}.xml.rels"))
    targets = {node.get("Id"): node.get("Target") for node in links if node.get("TargetMode") != "External"}
    types = {node.get("Id"): node.get("Type", "").rsplit("/", 1)[-1] for node in links}
    for node in root.findall(xpath):
        key = node.get(REL + "id") or node.get(STRICT_REL + "id")
        if relationship_type and types.get(key) in {"chartsheet", "dialogsheet", "macrosheet"}:
            continue
        target = targets.get(key)
        if not target or "\\" in target:
            _fail("A source slide or worksheet has an unsupported relationship.")
        name = posixpath.normpath(target.lstrip("/") if target.startswith("/") else f"{directory}/{target}")
        if not name.startswith(directory + "/") or name not in archive.namelist():
            _fail("A source slide or worksheet is unavailable.")
        yield name


DGM = "{http://schemas.openxmlformats.org/drawingml/2006/diagram}"
DSP = "{http://schemas.microsoft.com/office/drawing/2008/diagram}"


def _paragraph_runs(tree, *, shared=False):
    groups = []
    for para in (() if tree is None else tree.iter(A + "p")):
        if shared:
            shape = next(para.iterancestors(P + "sp"), None)
            # Layout placeholders contain editing prompts, inherited fields,
            # or examples, not the actual filled-in text of slide instances.
            if shape is None or shape.find(f"{P}nvSpPr/{P}nvPr/{P}ph") is not None:
                continue
        run = []
        for item in para:
            node = item.find(A + "t") if item.tag == A + "r" else None
            if node is not None:
                run.append(node)
            elif item.tag == A + "br" and run:
                run.append(item)
            elif item.tag == A + "fld" and run:
                groups.append(run)
                run = []
        if run:
            groups.append(run)
    return groups


def _slide_links(archive, name):
    directory, leaf = posixpath.split(name)
    rels = posixpath.join(directory, "_rels", leaf + ".rels")
    if rels not in archive.NameToInfo:
        return {}
    folders = {"slideLayout": "slideLayouts", "slideMaster": "slideMasters",
               "diagramDrawing": "diagrams", "diagramData": "diagrams"}
    links = {}
    for node in xml_root(archive.read(rels)):
        kind = node.get("Type", "").rsplit("/", 1)[-1]
        rid = node.get("Id")
        if kind not in folders or not rid or node.get("TargetMode", "Internal") != "Internal":
            continue
        target = posixpath.normpath(posixpath.join(directory, node.get("Target", ""))).lstrip("/")
        if (posixpath.dirname(target) == "ppt/" + folders[kind]
                and target.endswith(".xml") and target in archive.NameToInfo):
            if rid in links:
                _fail("PowerPoint has conflicting part references.")
            links[rid] = kind, target
    return links


def _diagram_runs(data, drawing):
    # SmartArt stores the same text in an editable node and a cached
    # presentation shape. Match using presOf links, never text alone.
    shapes = {}
    for shape in drawing.iter(DSP + "sp"):
        key = shape.get("modelId")
        if not key or key in shapes:
            return
        shapes[key] = _paragraph_runs(shape.find(DSP + "txBody"))
    targets = defaultdict(list)
    for link in data.iter(DGM + "cxn"):
        if link.get("type") == "presOf":
            targets[link.get("srcId")].append(link.get("destId"))
    pairs = []
    for point in data.iter(DGM + "pt"):
        runs = _paragraph_runs(point.find(DGM + "t"))
        if not any(map(_slide_text, runs)):
            continue
        # A point can also own non-text geometry (connector, backdrop).
        keys = [k for k in targets.get(point.get("modelId"), ()) if shapes.get(k)]
        if len(keys) != 1:
            return
        mirror = shapes.pop(keys[0], None)
        if mirror is None or list(map(_slide_text, mirror)) != list(map(_slide_text, runs)):
            return
        pairs.extend(zip(runs, mirror, strict=True))
    if not any(_slide_text(row) for rows in shapes.values() for row in rows):
        yield from pairs


def _slide_runs(archive, mirrors=None):
    shared = {}
    diagrams = {}
    for name in _ordered_parts(archive, "ppt", "presentation", f"{P}sldIdLst/{P}sldId"):
        part = xml_root(archive.read(name))
        tree = part.find(f"{P}cSld/{P}spTree")
        yield name, part, _paragraph_runs(tree)
        links = _slide_links(archive, name)
        for kind, target in links.values():
            if kind == "slideLayout" and target not in shared:
                shared[target] = None
                for rel, master in _slide_links(archive, target).values():
                    if rel == "slideMaster":
                        shared[master] = None
        for ids in part.iter(DGM + "relIds"):
            kind, target = links.get(ids.get(REL + "dm"), (None, None))
            if kind == "diagramData":
                diagrams.setdefault(target, []).append(links)

    # Preserve offsets in the ordinary slide text. Shared stories occur
    # once, even when dozens of slides use the same master.
    for name in shared:
        root = xml_root(archive.read(name))
        yield name, root, _paragraph_runs(root.find(f"{P}cSld/{P}spTree"), shared=True)
    pending = []
    owners = defaultdict(set)
    for name, references in diagrams.items():
        data = xml_root(archive.read(name))
        ids = {n.get("relId") for n in data.iter("{*}dataModelExt")}
        if len(ids) != 1:
            continue
        rid = ids.pop()
        for links in references:
            kind, target = links.get(rid, (None, None))
            if kind == "diagramDrawing":
                owners[target].add(name)
                if len(references) == 1:
                    pending.append((name, target))
    for name, target in pending:
        if len(owners[target]) != 1:
            continue
        data = xml_root(archive.read(name))
        drawing = xml_root(archive.read(target))
        groups = []
        for row, mirror in _diagram_runs(data, drawing):
            groups.append(row)
            if mirrors is not None:
                mirrors[row[0]] = target, drawing, mirror
        yield name, data, groups


def _slide_text(nodes):
    return "".join("\n" if node.tag == A + "br" else
                   (node.text or "").replace("\r", " ").replace("\n", " ") for node in nodes)


def extract_pptx(source):
    warnings = ["PowerPoint review covers selectable slide text. Notes, unsupported diagrams, layouts, "
                "masters, fields, charts and images can contain information outside review."]
    with ZipFile(source) as archive:
        def lines():
            warned = False
            for name, _, groups in _slide_runs(archive):
                if groups and not warned and name.startswith(("ppt/slideLayouts/", "ppt/slideMasters/")):
                    warnings.append("Shared layout and master text appears once. Editing it affects every slide that uses it.")
                    warned = True
                yield from map(_slide_text, groups)
        return _join(lines()), None, warnings


def _group_edits(source, spans, replacements, kind):
    starts = [span[0] for span in spans]
    groups = defaultdict(list)
    cursor = 0
    whitespace = "\t\r\n" if kind in {"csv", "xlsx"} else ""
    for edit in replacements:
        start, end, value, alias = (edit[key] for key in ("start", "end", "text", "replacement"))
        if (type(start) is not int or type(end) is not int or not cursor <= start < end <= len(source)
                or value != source[start:end] or not isinstance(alias, str) or not 1 <= len(alias) <= 1000
                or any(ord(c) < 32 and c not in whitespace for c in alias)):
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
    # _group_edits has validated ascending, disjoint source ranges.
    pieces = []
    cursor = 0
    for start, end, alias in edits:
        pieces.extend((text[cursor:start], alias))
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def _table_spans(parsed):
    layout = parsed["structure"]
    if not layout["complete"]:
        _fail("This document has more cells than Veil can safely map for export.")
    return [(cell["start"], cell["end"], (cell["table"], cell["row"], cell["column"]))
            for cell in layout["cells"]]


def _csv_bytes(data, groups):
    bom, encoding = text_encoding(data)
    text = data[len(bom):].decode(encoding)
    delimiter = csv_delimiter(text)
    edits_by_row = defaultdict(dict)
    for (_, row, column), edits in groups.items():
        edits_by_row[row][column] = edits
    fields = re.compile(rf'(?:"(?:[^"]|"")*"|[^{re.escape(delimiter)}]*)')
    output = []
    expected = {}
    for row_index, (record, row) in enumerate(csv_records(text, delimiter)):
        edits = edits_by_row.get(row_index)
        if not edits:
            output.append(record)
            continue
        expected[row_index] = list(row)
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
                expected[row_index][column] = value
                if value.lstrip().startswith(("=", "+", "-", "@")):
                    _fail("A CSV replacement would produce a formula-like field. Choose a fresh text or Word copy to preserve this value safely.")
                if raw_field.startswith('"') or any(char in value for char in ',;\t"\r\n') or (len(row) == 1 and not value):
                    value = '"' + value.replace('"', '""') + '"'
                raw_field = value
            raw.append(raw_field)
            if column < len(row) - 1 and body[stop:stop + 1] != delimiter:
                _fail("A CSV field could not be safely located.")
            offset = stop + 1
        if stop != len(body):
            _fail("A CSV record could not be safely located.")
        output.append(delimiter.join(raw) + ending)
    saved = "".join(output)
    # Verify the physical records independently of the flattened review text.
    before = csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
    after = csv.reader(StringIO(saved, newline=""), delimiter=delimiter, strict=True)
    for index, (original, actual) in enumerate(zip_longest(before, after)):
        if original is None or actual != expected.get(index, original):
            _fail("Veil could not verify the saved CSV records and field values.")
    if expected.keys() != edits_by_row.keys():
        _fail("An edited CSV record could not be found.")
    if csv_delimiter(saved) != delimiter:
        _fail("A replacement changed the inferred CSV delimiter. Choose a fresh text copy.")
    return bom + saved.encode(encoding)


def _drop_orphan_links(archive, name, root, candidates, changed):
    if not candidates:
        return
    used = {value for node in root.iter() for key, value in node.attrib.items() if key.startswith((REL, STRICT_REL))}
    rels = posixpath.join(posixpath.dirname(name), "_rels", posixpath.basename(name) + ".rels")
    if rels not in archive.namelist():
        return
    relationships = xml_root(archive.read(rels))
    for node in list(relationships):
        if node.get("Id") in candidates - used and node.get("Type", "").endswith("/hyperlink"):
            relationships.remove(node)
    changed[rels] = relationships


def _xlsx_values(data, keys):
    from openpyxl import load_workbook

    sheets = defaultdict(set)
    for table, row, column in keys:
        sheets[table].add((row, column))
    workbook = load_workbook(reader_view(BytesIO(data)), read_only=True, data_only=True, keep_links=False)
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


def _xlsx_bytes(data, canonical, groups, review, sensitive):
    from openpyxl.utils.cell import get_column_letter, range_boundaries

    original = _xlsx_values(data, groups)
    expected_values = {}
    with ZipFile(BytesIO(data)) as archive:
        strict = xml_root(archive.read("xl/workbook.xml")).tag == STRICT_SHEET + "workbook"
        S, rel = (STRICT_SHEET, STRICT_REL) if strict else (SHEET, REL)
        names = list(_ordered_parts(archive, "xl", "workbook", f"{S}sheets/{S}sheet", "worksheet"))
        parts, cells = {}, {}
        obsolete = set()
        detached = defaultdict(set)
        shared = None
        touched = defaultdict(list)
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
            old_inline = cell.find(S + "is")
            if cell.get("t") == "s" and stored is not None:
                if shared is None:
                    shared = xml_root(archive.read("xl/sharedStrings.xml"))
                old_inline = shared[int(stored)]
            key = table, row, column
            value = original.get(key)
            if isinstance(value, str):
                if value.replace("\r", " ").replace("\n", " ") != canonical[key]:
                    _fail(f"{location} does not match the reviewed cell text.")
            else:
                value = canonical[key]
            expected_values[key] = _replacement_text(value, edits)

            for child in list(cell):
                if child.tag in {S + "v", S + "is"}:
                    cell.remove(child)
            cell.set("t", "inlineStr")
            inline = etree.SubElement(cell, S + "is")
            if old_inline is not None and old_inline.find(S + "r") is not None:
                # Phonetic guides refer to the original string by character
                # position. Reusing them can disclose the edited value.
                inline.extend(deepcopy(child) for child in old_inline if child.tag == S + "r")
                nodes = list(inline.findall(f"{S}r/{S}t"))
                if "".join(node.text or "" for node in nodes) != value:
                    _fail(f"{location} has rich text that could not be mapped safely.")
                _replace_runs(nodes, edits)
            else:
                etree.SubElement(inline, S + "t", {SPACE: "preserve"}).text = expected_values[key]
            touched[name].append((row + 1, column + 1))
        for name, positions in touched.items():
            positions.sort()
            links = parts[name].find(S + "hyperlinks")
            if links is None:
                continue
            for link in list(links):
                x0, y0, x1, y1 = range_boundaries(link.get("ref", ""))
                i = bisect_left(positions, (y0 or 1, x0 or 1))
                while i < len(positions) and positions[i][0] <= (y1 or 1048576):
                    if (x0 or 1) <= positions[i][1] <= (x1 or 16384):
                        if link.get(rel + "id"):
                            detached[name].add(link.get(rel + "id"))
                        links.remove(link)
                        break
                    i += 1
            if not len(links):
                parts[name].remove(links)
        for name, identifiers in detached.items():
            _drop_orphan_links(archive, name, parts[name], identifiers, parts)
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
        output = rewrite_package(archive, parts, sensitive)
    if len(output) > MAX_FILE_BYTES or _xlsx_values(output, groups) != expected_values:
        _fail("Veil could not verify the saved workbook cell values.")
    return output


def _replace_runs(nodes, edits, touched=None):
    boundaries = [0]
    for node in nodes:
        boundaries.append(boundaries[-1] + (1 if node.tag == A + "br" else len(node.text or "")))
    for start, end, alias in reversed(edits):
        left = bisect_right(boundaries, start) - 1
        right = bisect_right(boundaries, end - 1) - 1
        if nodes[left].tag == A + "br" or nodes[right].tag == A + "br":
            _fail("Begin and end a PowerPoint selection on text.")
        if touched is not None:
            touched.update(node for node in nodes[left:right + 1] if node.tag != A + "br")
        before = (nodes[left].text or "")[:start - boundaries[left]]
        after = (nodes[right].text or "")[end - boundaries[right]:]
        nodes[left].text = before + alias + (after if left == right else "")
        nodes[left].set(SPACE, "preserve")
        for index in range(left + 1, right + 1):
            if nodes[index].tag == A + "br":
                nodes[index].getparent().remove(nodes[index])
                continue
            nodes[index].text = after if index == right else ""
            if nodes[index].text:
                nodes[index].set(SPACE, "preserve")


def _pptx_bytes(data, source, replacements):
    with ZipFile(BytesIO(data)) as archive:
        spans, runs_to_edit, offset = [], {}, 0
        mirrors = {}
        for name, root, runs in _slide_runs(archive, mirrors):
            for nodes in runs:
                value = _slide_text(nodes)
                if value:
                    index = len(spans)
                    spans.append((offset, offset + len(value), index))
                    runs_to_edit[index] = [(name, root, nodes)]
                    if nodes[0] in mirrors:
                        runs_to_edit[index].append(mirrors[nodes[0]])
                    offset += len(value) + 1
        groups = _group_edits(source, spans, replacements, "pptx")
        parts = {}
        detached = defaultdict(set)
        for index, edits in groups.items():
            for name, root, nodes in runs_to_edit[index]:
                label = _slide_text(nodes)
                removed = {label[a:b].strip().casefold() for a, b, _ in edits}
                removed.add(label.strip().casefold())
                touched = set()
                _replace_runs(nodes, edits, touched)
                properties = {node.getparent().find(A + "rPr") for node in touched}
                for node in touched:
                    shape = next(node.iterancestors(P + "sp"), None)
                    if shape is not None:
                        properties.add(shape.find(f"{P}nvSpPr/{P}cNvPr"))
                for owner in properties:
                    if owner is None:
                        continue
                    # Office can duplicate the visible label in a shape's
                    # accessibility description. Preserve unrelated alt text.
                    for attr in ("descr", "title"):
                        if attr in owner.attrib and owner.get(attr).strip().casefold() in removed:
                            del owner.attrib[attr]
                    for link in list(owner):
                        if link.tag in {A + "hlinkClick", A + "hlinkMouseOver"}:
                            if link.get(REL + "id"):
                                detached[name].add(link.get(REL + "id"))
                            owner.remove(link)
                parts[name] = root
        for name, identifiers in detached.items():
            _drop_orphan_links(archive, name, parts[name], identifiers, parts)
        return rewrite_package(archive, parts, {item["text"] for item in replacements})


def export_native(data, kind, source, replacements, *, review=None):
    if kind not in {"csv", "xlsx", "pptx"} or not isinstance(replacements, list) or not replacements:
        _fail("Choose a supported imported file and process reviewed replacements first.")
    name = f"document.{kind}"
    if any(not isinstance(item, dict) or type(item.get("start")) is not int for item in replacements):
        _fail("Invalid replacement range.")
    selected = sorted(item["start"] for item in replacements)
    parsed = parse_snapshot(data, name, include_structure=True, selected_cells=selected)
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
                                 review if review is not None else {}, {item["text"] for item in replacements})
    def reviewed_value(value):
        return value.replace("\r", " ").replace("\n", " ") if kind in {"csv", "xlsx"} else value

    expected = _replacement_text(source, [(r["start"], r["end"], reviewed_value(r["replacement"]))
                                          for r in replacements])
    if len(output) > MAX_FILE_BYTES or parse_snapshot(output, name)["text"] != expected:
        _fail("Veil could not verify the saved text against the reviewed replacements.")
    return output
