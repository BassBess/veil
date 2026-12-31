"""Give openpyxl a read-only view of an ISO Strict workbook.

Never save this temporary view. Native edits apply to the original XML and
relationships, including namespaces that the reader cannot round-trip.
"""
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree

from veil_engine.document_parser import DocumentError, MAX_ARCHIVE_BYTES, MAX_MEMBER_BYTES, xml_root

SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
STRICT_SHEET = "{http://purl.oclc.org/ooxml/spreadsheetml/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
STRICT_REL = "{http://purl.oclc.org/ooxml/officeDocument/relationships}"
_PACKAGE_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"


def _view_xml(data):
    root = xml_root(data)
    prefix = STRICT_REL[1:-1] + "/"
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        if node.tag.startswith(STRICT_SHEET):
            node.tag = SHEET + node.tag[len(STRICT_SHEET):]
        for key in list(node.attrib):
            if key.startswith(STRICT_REL):
                node.set(REL + key[len(STRICT_REL):], node.attrib.pop(key))
        if node.tag == _PACKAGE_REL and node.get("Type", "").startswith(prefix):
            node.set("Type", REL[1:-1] + "/" + node.get("Type")[len(prefix):])
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)


def reader_view(stream):
    # Caller has already checked the archive, XML and expansion limits.
    with ZipFile(stream) as archive:
        if xml_root(archive.read("xl/workbook.xml")).tag != STRICT_SHEET + "workbook":
            stream.seek(0)
            return stream
        view = BytesIO()
        total = 0
        with ZipFile(view, "w", compression=ZIP_DEFLATED) as target:
            for name in archive.namelist():
                if name != "[Content_Types].xml" and not (
                        name.startswith("xl/") and name.endswith((".xml", ".rels"))):
                    continue
                content = archive.read(name)
                if name.startswith("xl/"):
                    content = _view_xml(content)
                total += len(content)
                if len(content) > MAX_MEMBER_BYTES or total > MAX_ARCHIVE_BYTES:
                    raise DocumentError("xlsx_complexity", "Workbook conversion exceeds the parsing limit.")
                target.writestr(name, content)
    view.seek(0)
    return view
