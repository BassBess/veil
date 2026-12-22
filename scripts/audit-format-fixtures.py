"""Create and independently inspect fictional native acceptance documents."""
import csv
from pathlib import Path
import sys
from zipfile import ZipFile

from docx import Document
from lxml import etree
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/main"
PRESENTATION = "http://schemas.openxmlformats.org/presentationml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def create(folder, value="Morgan Example"):
    (folder / "scope-input.csv").write_bytes(f'Name,Note\r\n{value},"Keep\r\nline"\r\n'.encode("utf-8"))
    document = Document()
    document.add_paragraph(value)
    document.add_paragraph("Keep this paragraph")
    document.save(folder / "scope-input.docx")

    workbook = Workbook()
    workbook.active.append([value, "Keep\nline"])
    workbook.active["A1"].font = Font(bold=True)
    workbook.save(folder / "scope-input.xlsx")

    with ZipFile(folder / "scope-input.pptx", "w") as archive:
        archive.writestr("ppt/presentation.xml", f'<p:presentation xmlns:p="{PRESENTATION}" xmlns:r="{REL}">'
                         '<p:sldIdLst><p:sldId r:id="rId1"/></p:sldIdLst></p:presentation>')
        archive.writestr("ppt/_rels/presentation.xml.rels",
                         '<Relationships><Relationship Id="rId1" Target="slides/slide1.xml"/></Relationships>')
        archive.writestr("ppt/slides/slide1.xml", f'<p:sld xmlns:p="{PRESENTATION}" xmlns:a="{DRAWING}">'
                         '<p:cSld><p:spTree><p:sp><p:txBody>'
                         f'<a:p><a:r><a:t>{value[:6]}</a:t></a:r><a:r><a:t>{value[6:]}</a:t></a:r></a:p>'
                         '<a:p><a:r><a:t>Keep this paragraph</a:t></a:r></a:p>'
                         '</p:txBody></p:sp></p:spTree></p:cSld></p:sld>')


def verify(folder, expected=None):
    with (folder / "scope-saved.csv").open(encoding="utf-8", newline="") as csv_file:
        rows = list(csv.reader(csv_file, strict=True))
    token = rows[1][0]
    if expected is None:
        assert token.startswith("[PERSON_") and token.endswith("]")
    else:
        assert token == expected
    assert rows == [["Name", "Note"], [token, "Keep\r\nline"]]

    document = Document(folder / "scope-saved.docx")
    assert [paragraph.text for paragraph in document.paragraphs] == [token, "Keep this paragraph"]
    with (folder / "scope-saved.xlsx").open("rb") as fixture:
        workbook = load_workbook(fixture)
        assert workbook.active["A1"].value == token and workbook.active["A1"].font.bold
        assert workbook.active["B1"].value == "Keep\nline"
        workbook.close()

    with ZipFile(folder / "scope-saved.pptx") as archive:
        xml = etree.fromstring(archive.read("ppt/slides/slide1.xml"))
        assert ["".join(node.itertext()) for node in xml.iter(f"{{{DRAWING}}}p")] == [token, "Keep this paragraph"]
    print("Independent physical CSV, Word, Excel and PowerPoint fixture checks passed")


def create_cycle(folder):
    value = "morgan@example.org met morgan@example.org"
    create(folder, value)
    (folder / "scope-input.txt").write_bytes(("\ufeff" + value + "\r\n").encode("utf-8"))


def verify_cycle(folder):
    from pypdf import PdfReader
    expected = "[EMAIL_001] met morgan@example.org"
    verify(folder, expected)
    assert (folder / "scope-saved.txt").read_text(encoding="utf-8").strip() == expected
    assert PdfReader(folder / "scope-saved.pdf", strict=True).pages[0].extract_text().strip() == expected


if __name__ == "__main__":
    action, directory = sys.argv[1:]
    {"create": create, "verify": verify, "create-cycle": create_cycle, "verify-cycle": verify_cycle}[action](Path(directory))
