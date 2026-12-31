"""Apply reviewed replacements to a DOCX without rebuilding its formatting."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from io import BytesIO
import posixpath
from urllib.parse import unquote
from zipfile import ZipFile

from docx import Document
from lxml import etree
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from veil_engine.document_parser import (
    DocumentError, MAX_FILE_BYTES, MAX_TEXT_BYTES, _check_archive,
)
from veil_engine.office_package import rewrite_package
from veil_engine.strict_workbook import SHEET, STRICT_SHEET


def _normalize(value):
    return value.replace("\r\n", "\n").replace("\r", "\n")


@dataclass
class TextNode:
    start: int
    end: int
    element: object
    part: object


@dataclass
class DocumentText:
    text: str
    nodes: list


def _join_mapped(items, separator="\n", keep_empty=False):
    parts = []
    nodes = []
    length = 0
    for item in items:
        if not item.text and not keep_empty:
            continue
        if parts:
            length += len(separator)
        parts.append(item.text)
        nodes.extend(TextNode(node.start + length, node.end + length,
                              node.element, node.part) for node in item.nodes)
        length += len(item.text)
    return DocumentText(separator.join(parts), nodes)


def _control_children(parent):
    """Read only the displayed content, never tag/alias or prompt XML."""
    for child in parent:
        if child.tag != qn("w:sdt"):
            yield child
            continue
        body = child.find(qn("w:sdtContent"))
        if body is not None and child.find(qn("w:sdtPr") + "/" + qn("w:showingPlcHdr")) is None:
            yield from _control_children(body)


def _paragraph_runs(parent):
    for child in _control_children(parent):
        if child.tag == qn("w:r"):
            yield child
        elif child.tag == qn("w:hyperlink"):
            yield from _paragraph_runs(child)


def _paragraph_text(paragraph):
    nodes = []
    parts = []
    length = 0
    for run in _paragraph_runs(paragraph._p):
        before = len(parts)
        for element in run.xpath("w:br | w:cr | w:noBreakHyphen | w:ptab | w:t | w:tab"):
            value = _normalize(str(element))
            if value and (element.tag in {qn("w:t"), qn("w:cr")} or
                          element.tag == qn("w:br") and value == "\n"):
                nodes.append(TextNode(length, length + len(value), element, paragraph.part))
            parts.append(value)
            length += len(value)
        if "".join(parts[before:]) != _normalize(run.text):
            raise DocumentError("unsupported_docx", "This Word run cannot be mapped safely for export.")
    text = "".join(parts)
    if (paragraph._p.find(qn("w:sdt")) is None and
            paragraph._p.find(qn("w:hyperlink") + "/" + qn("w:sdt")) is None
            and text != _normalize(paragraph.text)):
        raise DocumentError("unsupported_docx", "This Word paragraph cannot be mapped safely for export.")
    return DocumentText(text, nodes)


def _blocks(container):
    parent = container._element
    if parent.tag == qn("w:document"):
        parent = parent.body
    for element in _control_children(parent):
        if element.tag == qn("w:p"):
            block = Paragraph(element, container)
        elif element.tag == qn("w:tbl"):
            block = Table(element, container)
        else:
            continue
        if isinstance(block, Table):
            seen = set()
            for row in block.rows:
                cells = []
                for cell in row.cells:
                    # python-docx repeats the same physical cell in merged grid positions.
                    if cell._tc not in seen:
                        seen.add(cell._tc)
                        cells.append(_join_mapped(_blocks(cell)))
                yield _join_mapped(cells, " | ", keep_empty=True)
        else:
            yield _paragraph_text(block)
            # WordprocessingML and VML text boxes share txbxContent. Their
            # paragraphs are physical nodes, not included in Paragraph.text.
            # Keep separate offsets even for duplicate compatibility branches.
            for para in block._p.iterdescendants(qn("w:p")):
                if any(parent.tag == qn("w:txbxContent") for parent in para.iterancestors()):
                    yield _paragraph_text(Paragraph(para, block))


def extract_docx(document):
    """Keep the importer's header/body/footer order and synthetic separators."""
    def sections(kind):
        seen = set()
        for section in document.sections:
            for variant in ("", "first_page_", "even_page_"):
                container = getattr(section, variant + kind)
                if container.is_linked_to_previous:
                    continue
                name = str(container.part.partname)
                if name in seen:
                    continue
                seen.add(name)
                yield from _blocks(container)

    result = _join_mapped([
        *sections("header"), *_blocks(document), *sections("footer"),
    ])
    if len(result.text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise DocumentError("text_too_large", "Extracted text exceeds the 500,000-byte limit. Use a smaller document.")
    return result


def export_docx(source, expected_text, replacements):
    """Return DOCX bytes using Python/Rust character offsets and exact tokens.

    Each replacement has start, end, text (original), and replacement (token).
    Validate the whole request before changing XML. Layout follows Word's reflow.
    """
    if not isinstance(source, bytes) or not source or len(source) > MAX_FILE_BYTES:
        raise DocumentError("invalid_file", "Choose a DOCX within the import size limit.")
    _check_archive(BytesIO(source))
    document = Document(BytesIO(source))
    mapped = extract_docx(document)
    if not isinstance(expected_text, str) or mapped.text != expected_text:
        raise DocumentError("stale_document", "The Word document no longer matches the processed text. Import and process it again.")
    if not isinstance(replacements, list) or not replacements:
        raise DocumentError("invalid_replacements", "Process at least one detection before DOCX export.")
    ordered = []
    for item in replacements:
        if not isinstance(item, dict):
            raise DocumentError("invalid_replacements", "Invalid DOCX replacement.")
        start, end = item.get("start"), item.get("end")
        token = item.get("replacement")
        if (type(start) is not int or type(end) is not int
                or not 0 <= start < end <= len(mapped.text)
                or mapped.text[start:end] != item.get("text")
                or not isinstance(token, str) or not token
                or len(token) > 1000 or any(ord(char) < 32 for char in token)):
            raise DocumentError("invalid_replacements", "Invalid or outdated DOCX replacement.")
        ordered.append(item)
    ordered.sort(key=lambda item: item["start"])
    if any(first["end"] > second["start"] for first, second in zip(ordered, ordered[1:])):
        raise DocumentError("overlap", "DOCX replacements overlap.")

    # One XML text node can have multiple appearances through merged cells.
    edits = {}
    node_starts = [node.start for node in mapped.nodes]
    node_ends = [node.end for node in mapped.nodes]
    for item in ordered:
        cursor = item["start"]
        first_node = True
        first = bisect_right(node_ends, item["start"])
        last = bisect_left(node_starts, item["end"])
        for node in mapped.nodes[first:last]:
            left, right = max(node.start, item["start"]), min(node.end, item["end"])
            if left != cursor:
                break
            edit = (left - node.start, right - node.start,
                    item["replacement"] if first_node else "")
            edits.setdefault(node.element, []).append(edit)
            first_node = False
            cursor = right
        if cursor != item["end"]:
            raise DocumentError("unsupported_span", "A selection crosses a paragraph, cell boundary, tab, or line break. Review smaller selections before DOCX export.")

    unique_edits = {element: sorted(set(values)) for element, values in edits.items()}
    # Require identical requested edits at every appearance of shared XML.
    replacement_starts = [item["start"] for item in ordered]
    replacement_ends = [item["end"] for item in ordered]
    for node in mapped.nodes:
        if node.element not in unique_edits:
            continue
        actual = []
        first = bisect_right(replacement_ends, node.start)
        last = bisect_left(replacement_starts, node.end)
        for item in ordered[first:last]:
            left, right = max(node.start, item["start"]), min(node.end, item["end"])
            if left < right:
                actual.append((left - node.start, right - node.start,
                               item["replacement"] if left == item["start"] else ""))
        if sorted(set(actual)) != unique_edits[node.element]:
            raise DocumentError("shared_cell_conflict", "A merged Word cell has conflicting review decisions. Apply the same replacements to all its repeated occurrences.")

    changed_parts = {}
    affected_links = {}
    for node in mapped.nodes:
        element = node.element
        if element not in unique_edits:
            continue
        for control in element.iterancestors(qn("w:sdt")):
            properties = control.find(qn("w:sdtPr"))
            if properties is not None and any(
                    isinstance(child.tag, str) and etree.QName(child).localname in {
                        "dataBinding", "date", "dropDownList", "comboBox", "checkBox", "repeatingSection"
                    } for child in properties):
                # The host can regenerate these values when Word opens it.
                raise DocumentError("unsupported_span", "A Word control can restore the original value. Use a fresh document.")
        value = _normalize(element.text or "")
        values = unique_edits.pop(element)
        if element.tag != qn("w:t"):
            # A selection can bridge a physical soft break. Never replace
            # arbitrary XML separators or insert a token in a break element.
            if values != [(0, 1, "")]:
                raise DocumentError("unsupported_span", "Begin a Word selection on a text character.")
            element.getparent().remove(element)
            changed_parts[str(node.part.partname).lstrip("/")] = node.part
            continue
        # Replacing visible link text must not retain its original destination
        # or tooltip. Keep its styled runs, but remove the hyperlink wrapper.
        for ancestor in element.iterancestors(qn("w:hyperlink")):
            affected_links[ancestor] = node.part
        if any(first[1] > second[0] for first, second in zip(values, values[1:])):
            raise DocumentError("shared_cell_conflict", "Conflicting replacements affect the same Word text.")
        for start, end, token in reversed(values):
            value = value[:start] + token + value[end:]
        element.text = value
        element.set(qn("xml:space"), "preserve")
        changed_parts[str(node.part.partname).lstrip("/")] = node.part

    removed_relationships = {}
    for link, part in affected_links.items():
        relationship_id = link.get(qn("r:id"))
        if relationship_id:
            removed_relationships.setdefault(part, set()).add(relationship_id)
        parent = link.getparent()
        index = parent.index(link)
        for child in list(link):
            parent.insert(index, child)
            index += 1
        parent.remove(link)

    # Copy all unmodified ZIP members verbatim at the content level, including
    # styles, images, and fonts. Edited links also lose unused relationships.
    with ZipFile(BytesIO(source)) as original:
        changed_relationships = {}
        for part, candidates in removed_relationships.items():
            used = {
                value for element in part._element.iter()
                for attribute, value in element.attrib.items()
                if attribute.startswith(qn("r:id").rsplit("}", 1)[0] + "}")
            }
            unused = candidates - used
            if not unused:
                continue
            name = str(part.partname).lstrip("/")
            rel_name = posixpath.join(posixpath.dirname(name), "_rels", posixpath.basename(name) + ".rels")
            root = etree.fromstring(original.read(rel_name), parser=etree.XMLParser(resolve_entities=False, no_network=True))
            for relationship in list(root):
                if relationship.get("Id") in unused:
                    root.remove(relationship)
            changed_relationships[rel_name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        changes = {name: part.blob for name, part in changed_parts.items()}
        data = rewrite_package(original, {**changes, **changed_relationships},
                               {item["text"] for item in ordered})
    if len(data) > MAX_FILE_BYTES:
        raise DocumentError("file_too_large", "The edited Word copy exceeds the file limit.")
    _check_archive(BytesIO(data))
    pieces = []
    cursor = 0
    for item in ordered:
        pieces.extend((expected_text[cursor:item["start"]], item["replacement"]))
        cursor = item["end"]
    pieces.append(expected_text[cursor:])
    if extract_docx(Document(BytesIO(data))).text != "".join(pieces):
        raise DocumentError("verification_failed", "The exported Word document differs from the reviewed text. Use text-derived DOCX.")
    return data


def inspect_package(data, *, nested=False):
    """Extract bounded known-value search material from an Office package."""
    from veil_engine.document_parser import xml_root

    drawing = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    material = []
    parts = [(0, "ZIP archive")]
    size = 0
    limited = False
    opaque = False

    def add(value):
        nonlocal size, limited
        if not value or limited:
            return
        size += len(value.encode("utf-8")) + 1
        if size > 1_500_000:
            limited = True
        else:
            material.append(value)

    with ZipFile(BytesIO(data)) as archive:
        add(archive.comment.decode("utf-8", "replace"))
        for entry in archive.infolist():
            if limited:
                break
            parts.append((size, entry.filename))
            add(entry.filename)
            add(entry.comment.decode("utf-8", "replace"))
            if not entry.filename.lower().endswith((".xml", ".rels")):
                opaque |= not entry.is_dir()
                if (not nested and entry.filename.startswith(("word/embeddings/", "ppt/embeddings/"))
                        and entry.filename.lower().endswith(".xlsx")):
                    # _check_archive permits one level of validated chart data.
                    result = inspect_package(archive.read(entry), nested=True)
                    add(result["text"])
                    limited |= result["limited"]
                continue
            root = xml_root(archive.read(entry))
            for node in root.iter():
                if limited:
                    break
                for value in node.attrib.values():
                    add(value)
                    if "%" in value:
                        decoded = unquote(value)
                        if decoded != value:
                            add(decoded)
                if node.tag == qn("w:p"):
                    add("".join(node.itertext()))
                elif node.tag == drawing + "p":
                    runs = []
                    for child in node:
                        if child.tag == drawing + "br":
                            add("".join(runs))
                            runs.clear()
                        elif child.tag in {drawing + "r", drawing + "fld"}:
                            runs.append(child.findtext(drawing + "t") or "")
                    add("".join(runs))
                elif node.tag in {SHEET + "si", SHEET + "is", STRICT_SHEET + "si", STRICT_SHEET + "is"}:
                    sheet = STRICT_SHEET if node.tag.startswith(STRICT_SHEET) else SHEET
                    add("".join(child.findtext(sheet + "t") or "" if child.tag == sheet + "r"
                                else child.text or "" for child in node
                                if child.tag in {sheet + "r", sheet + "t"}))
                if node.text:
                    add(node.text)
                if node.tail:
                    add(node.tail)
    return {"text": "\n".join(material), "limited": limited, "opaque": opaque, "parts": parts}
