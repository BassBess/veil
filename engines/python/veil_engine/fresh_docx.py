"""Build a minimal, source-independent Word package from reviewed output text."""
from io import BytesIO
import unicodedata
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
PARTS = {
    "[Content_Types].xml": b"""<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>""",
    "_rels/.rels": b"""<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>""",
}


def export_fresh_docx(text):
    if not isinstance(text, str) or not text.strip() or len(text.encode("utf-8")) > 5_000_000:
        raise ValueError("Choose non-empty processed text within the Word export size limit.")
    if "\r" in text or text.count("\n") > 100_000:
        raise ValueError("Word export requires normalized text with at most 100,001 lines.")

    document = etree.Element(f"{{{W}}}document", nsmap={"w": W})
    body = etree.SubElement(document, f"{{{W}}}body")
    for line in text.split("\n"):
        paragraph = etree.SubElement(body, f"{{{W}}}p")
        direction = next((d for char in line if (d := unicodedata.bidirectional(char))
                          in {"R", "AL", "L"}), "L")
        if direction != "L":
            properties = etree.SubElement(paragraph, f"{{{W}}}pPr")
            etree.SubElement(properties, f"{{{W}}}bidi")
        run = etree.SubElement(paragraph, f"{{{W}}}r")
        for index, fragment in enumerate(line.split("\t")):
            if index:
                etree.SubElement(run, f"{{{W}}}tab")
            if fragment:
                node = etree.SubElement(run, f"{{{W}}}t")
                node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                try:
                    node.text = fragment
                except ValueError:
                    raise ValueError("Word export cannot represent a control character in the preview.") from None
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name, data in PARTS.items():
            archive.writestr(name, data)
        archive.writestr("word/document.xml", etree.tostring(document, encoding="UTF-8"))
    data = output.getvalue()
    reopened = Document(BytesIO(data))
    if "\n".join(paragraph.text for paragraph in reopened.paragraphs) != text:
        raise ValueError("Word export could not reproduce the processed preview exactly.")
    return data
