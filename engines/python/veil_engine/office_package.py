"""Rewrite selected OOXML parts without round-tripping drawings or styles."""
from copy import copy
from io import BytesIO
import posixpath
from urllib.parse import unquote
from zipfile import ZipFile

from lxml import etree

from veil_engine.document_parser import xml_root


def _remove(root, match):
    for node in list(root):
        if isinstance(node.tag, str) and match(node):
            root.remove(node)


def rewrite_package(archive, parts, sensitive=()):
    # Remove preview images, which may be screenshots of the original. Only
    # drop package thumbnails, never arbitrary paths from a relationship.
    skip = {name for name in archive.namelist() if name.lower().startswith("docprops/thumbnail.")}
    if "_rels/.rels" in archive.namelist():
        relationships = xml_root(archive.read("_rels/.rels"))
        for item in list(relationships):
            if item.get("Type", "").endswith("/metadata/thumbnail"):
                path = posixpath.normpath(unquote(item.get("Target", "")).lstrip("/"))
                if path.startswith("docProps/") and path.lower().endswith((".jpg", ".jpeg", ".png", ".wmf", ".emf")):
                    skip.add(path)
                relationships.remove(item)
                parts["_rels/.rels"] = relationships
    if skip and "[Content_Types].xml" in archive.namelist():
        types = xml_root(archive.read("[Content_Types].xml"))
        _remove(types, lambda n: unquote(n.get("PartName", "")).lstrip("/") in skip)
        parts["[Content_Types].xml"] = types
    # Remove exact copies in optional custom properties. Avoid rewriting
    # arbitrary template XML, formulas or other occurrences in body text.
    selected = {value.strip().casefold() for value in sensitive if value.strip()}
    # Core properties are optional. Leave the part and its references valid.
    for name in archive.namelist():
        if name.casefold() == "docprops/core.xml":
            root = xml_root(archive.read(name))
            root.clear()
            parts[name] = root
        elif selected and name.casefold() == "docprops/custom.xml":
            root = xml_root(archive.read(name))
            _remove(root, lambda prop: prop.get("name", "").strip().casefold() in selected or
                    any(value.strip().casefold() in selected for value in prop.itertext()))
            parts[name] = root
        elif name.casefold() == "docprops/app.xml":
            root = xml_root(archive.read(name))
            _remove(root, lambda n: etree.QName(n).localname in {
                "Manager", "Company", "HyperlinkBase", "HLinks", "Template",
                "TitlesOfParts", "HeadingPairs",
            })
            parts[name] = root
    buffer = BytesIO()
    with ZipFile(buffer, "w") as output:
        for entry in archive.infolist():
            name = entry.filename
            if name in skip:
                continue
            content = parts.get(name)
            if content is None:
                content = archive.read(entry)
            elif not isinstance(content, bytes):
                content = etree.tostring(content, encoding="UTF-8", xml_declaration=True)
            info = copy(entry)
            info.comment = info.extra = b""
            output.writestr(info, content)
    return buffer.getvalue()
