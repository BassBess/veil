"""Generate fictional native acceptance documents in a new local directory."""
import argparse
import csv
from html import escape
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE
from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Inches
from weasyprint import HTML

FORMATS = ("txt", "csv", "docx", "xlsx", "pptx", "pdf")
EN = (
    ("Clinic intake", "Maya Chen"), ("Service roster", "Theo Bennett"),
    ("Legal engagement letter", "Nora Ellis"), ("Client billing register", "Evan Brooks"),
    ("Client handover", "Amira Stone"), ("Administrative review", "Oliver Reed"),
)
FR = (
    ("Accueil médical", "Élodie Martin"), ("Registre des interventions", "Noé Bernard"),
    ("Lettre de mission juridique", "Anaïs Lefèvre"), ("Registre de facturation", "Luc Bérard"),
    ("Passation client", "Léa Moreau"), ("Examen administratif", "Inès Dubois"),
)
CHECKS = (
    "Check BOM import, accents, blank paragraphs and line breaks.",
    "Check quoted multiline notes, blank cells, 120 inventory rows and leading zeros.",
    "Check the split bold/italic name, merged cell, page break, header, footer and hyperlink. Inspect comments for hidden-contact@example.org.",
    "Check numeric cells, cross-sheet formula and hyperlink. Look for hidden-contact@example.org in the cell comment and hidden sheet.",
    "Check slide titles, table, text overflow and hyperlink. Look for notes-contact@example.org in the speaker note.",
    "Check two pages, two columns, table, repeated contact, header/footer and text order.",
)


def word_link(paragraph):
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), paragraph.part.relate_to(
        "https://example.org/reference", RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
    run = OxmlElement("w:r")
    label = OxmlElement("w:t")
    label.text = "Reference / Référence"
    run.append(label)
    link.append(run)
    paragraph._p.append(link)


def write_document(path, title, lines, fields):
    name, email, phone, address, number = fields
    extension = path.suffix
    if extension == ".txt":
        path.write_bytes(("\ufeff" + "\r\n\r\n".join([title, *lines]) + "\r\n").encode("utf-8"))
    elif extension == ".csv":
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["Name / Nom", "Email", "Phone / Téléphone", "Address / Adresse", "Record", "Note"])
            writer.writerow([*fields, "Blue room, west wing\nSalle bleue, aile ouest"])
            writer.writerow([*fields, ""])
            for row in range(1, 121):
                writer.writerow(["", "", "", "", f"{row:06}", "Routine inventory"])
    elif extension == ".docx":
        doc = Document()
        doc.sections[0].header.paragraphs[0].text = "FICTIONAL / FICTIF"
        doc.sections[0].footer.paragraphs[0].text = "Reference copy / Copie de référence"
        doc.add_heading(title, 0)
        split = doc.add_paragraph()
        first, last = name.split(" ", 1)
        split.add_run(first).bold = True
        split.add_run(" " + last).italic = True
        for text in lines:
            doc.add_paragraph(text)
        table = doc.add_table(rows=2, cols=2)
        table.style = "Table Grid"
        table.cell(0, 0).merge(table.cell(0, 1)).text = "Contact"
        table.cell(1, 0).text = name
        table.cell(1, 1).text = email
        word_link(doc.add_paragraph())
        if hasattr(doc, "add_comment"):
            doc.add_comment(split.runs[0], "Fictional comment: hidden-contact@example.org", author="QA")
        doc.add_page_break()
        doc.add_heading("Review / Vérification", 1)
        doc.add_paragraph(lines[-1])
        doc.save(path)
    elif extension == ".xlsx":
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Contacts"
        sheet.merge_cells("A1:F1")
        sheet["A1"] = title
        sheet["A1"].font = Font(bold=True, size=14)
        sheet.append(["Name", "Email", "Phone", "Address", "Record", "Amount"])
        sheet.append([*fields, 140])
        sheet.append([*fields, 85])
        sheet["A3"].comment = Comment("Fictional comment: hidden-contact@example.org", "QA")
        sheet["A5"] = "Reference"
        sheet["A5"].hyperlink = "https://example.org/reference"
        for column in "ABCD":
            sheet.column_dimensions[column].width = 28
        summary = workbook.create_sheet("Summary")
        summary.append(["Total", "=SUM(Contacts!F3:F4)"])
        summary.append(["Keep", lines[-1]])
        hidden = workbook.create_sheet("Fictional hidden")
        hidden.append(["Fictional note", "hidden-contact@example.org"])
        hidden.sheet_state = "hidden"
        workbook.save(path)
    elif extension == ".pptx":
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = title
        for text in lines[:3]:
            slide.placeholders[1].text_frame.add_paragraph().text = text
        slide.notes_slide.notes_text_frame.text = "Fictional speaker note: notes-contact@example.org"
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = "Next steps / Suite"
        table = slide.shapes.add_table(2, 2, Inches(1), Inches(1.6), Inches(8), Inches(1.1)).table
        for i, (label, value) in enumerate((("Name / Nom", name), ("Email", email))):
            table.cell(i, 0).text = label
            table.cell(i, 1).text = value
        box = slide.shapes.add_textbox(Inches(1), Inches(3.3), Inches(8), Inches(1.3))
        box.text_frame.paragraphs[0].text = lines[-1]
        link = box.text_frame.add_paragraph().add_run()
        link.text = "Reference / Référence"
        link.hyperlink.address = "https://example.org/reference"
        deck.save(path)
    else:
        HTML(string=f"""<!doctype html><meta charset="utf-8"><style>
          @page {{ margin: 22mm; @top-center {{ content: "FICTIONAL / FICTIF"; }}
          @bottom-right {{ content: counter(page); }} }}
          body {{ font: 12pt sans-serif; color: #21364b; }}
          .columns {{ columns: 2; column-gap: 14mm; }}
          td {{ border-bottom: 1px solid #9daabd; padding: 8px; }}
          .appendix {{ break-before: page; }}
          </style><h1>{escape(title)}</h1><div class="columns">
          {''.join(f'<p>{escape(line)}</p>' for line in lines)}</div>
          <h2>Contact</h2><table><tr><td>{escape(name)}</td><td>{escape(email)}</td></tr></table>
          <section class="appendix"><h2>Appendix / Annexe</h2><p>{escape(lines[3])}</p>
          <p>{escape(lines[4])}</p></section>""").write_pdf(path)


def build(folder):
    folder.mkdir(parents=True, exist_ok=False)
    key = ["# Answer key", "", "All identities and contacts are fictional.",
           "These labels describe the fixture. Automatic detection may miss some of them.",
           "", "## Expected processing", "",
           "1. Accept the first name and email occurrence and reject one repeat. Only approved occurrences change.",
           "2. Anonymize produces bracketed anonymous placeholders. The rejected repeat stays visible.",
           "3. Pseudonymize uses consistent pseudonyms for accepted repeats within the test project.",
           "4. Vault history restores the exact extracted original after restart. Restoring an edited copy by mappings can differ.",
           "5. Original-format export should preserve unrelated formatting where the UI supports that format.",
           "6. Inspect hidden sheets, notes, comments and images independently before sharing a layout-preserving copy.",
           "", "## Per-document answers"]
    for tag, entries in (("EN", EN), ("FR", FR)):
        for index, (extension, (title, name)) in enumerate(zip(FORMATS, entries)):
            email = f"{tag.lower()}.contact{index + 1}@example.org"
            phone = f"+1 202 555 01{40 + index}"
            address = "17 rue des Ateliers, Ville-Exemple" if tag == "FR" else "17 Example Lane, Fictional City"
            number = f"000{index + 11}"
            if tag == "FR":
                lines = [f"{name} a demandé une confirmation écrite. Courriel : {email}.",
                         f"Téléphone : {phone}. Adresse postale : {address}.",
                         f"Identifiant de dossier : {number}. Date de naissance : 14/02/1988.",
                         f"Merci de confirmer avec {name} à l’adresse {email}.",
                         "Le matériel reste dans la salle bleue."]
            else:
                lines = [f"{name} requested written confirmation. Email: {email}.",
                         f"Phone: {phone}. Mailing address: {address}.",
                         f"Record identifier: {number}. Date of birth: 1988-02-14.",
                         f"Confirm with {name} at {email}.",
                         "Supplies stay in the blue room."]
            filename = f"{tag}-{index + 1:02d} {title}.{extension}"
            write_document(folder / filename, title, lines, (name, email, phone, address, number))
            key.extend(["", f"### {filename}", "",
                        f"- Review {name}, {email}, {phone}, {address}, and identifier {number}.",
                        "- When present, the date of birth is 1988-02-14 (14/02/1988 in French).",
                        f"- Keep the title and ordinary notes. {CHECKS[index]}"])
    (folder / "Mixed EN FR ES AR.txt").write_text(
        "English: Morgan Example lives in London.\nFrançais : Zoé Armand habite à Lyon.\n"
        "Español: Lucía Núñez vive en Sevilla.\nالعربية: يعيش سامر محمود في بيروت.\n"
        "Regional desks: sample.contact@example.org twice: sample.contact@example.org.\n"
        "Keep: the blue delivery crate stays in the corridor.\n", encoding="utf-8")
    holdout = folder / "Holdout"
    holdout.mkdir()
    (holdout / "Unseen multilingual handover.txt").write_text(
        "Sofia Vale visited Dublin. Étienne Rabot est arrivé à Brest.\n"
        "Alicia Torres vive en Málaga. يقيم كريم صالح في عمان.\n"
        "Reply to holdout.contact@example.org. Keep the green index card.", encoding="utf-8")
    edges = folder / "Edge cases"
    edges.mkdir()
    (edges / "Repeated name EN.txt").write_text(
        "Jean Martin met Jean Martin. Contact morgan@example.org twice: morgan@example.org.",
        encoding="utf-8")
    (edges / "Repeated name FR.txt").write_text(
        "Jean Martin a vu Jean Martin hier. Contact : jean@example.org.", encoding="utf-8")
    (edges / "Long 10000 words.txt").write_text(
        "ordinary " * 10000 + "\nNear the end: Morgan Example and late.contact@example.org.", encoding="utf-8")
    (edges / "Invalid PDF.pdf").write_bytes(b"This fictional fixture is deliberately not a PDF.")
    scan = Image.new("RGB", (920, 350), "white")
    ImageDraw.Draw(scan).text((28, 45), "FICTIONAL SCAN\n\nOn-image contact: scanned@example.org", fill="black")
    scan.save(edges / "Image-only scan.pdf")
    key.extend(["", "## Additional fixtures", "",
                "- Mixed: Morgan Example, Zoé Armand, Lucía Núñez and سامر محمود are names. The email repeats. The word twice and the blue crate sentence should remain.",
                "- Holdout: Sofia Vale, Étienne Rabot, Alicia Torres and كريم صالح are names. Keep the green index card.",
                "- Repeated name EN and FR: select Person and Email addresses. Expect two full Jean Martin occurrences. The English file has two email occurrences and the French file has one. The ordinary word twice should stay unchanged.",
                "- Long text: inspect the contact at the end after a completed scan.",
                "- Invalid PDF: expect an import error. Image-only scan: expect no selectable text or an OCR limitation."])
    (folder / "ANSWER KEY.md").write_text("\n".join(key) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="A new destination directory")
    build(parser.parse_args().output)
