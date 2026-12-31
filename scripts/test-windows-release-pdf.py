"""Exercise both PDF paths with the staged private Windows interpreter."""
import base64
from collections import Counter
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import pymupdf
from pypdf import PdfReader

from veil_engine.document_parser import parse_snapshot


def export(action, **fields):
    response = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "faulthandler", "-m", "veil_engine.bridge"],
        input=json.dumps(dict(fields, action=action)), text=True, encoding="utf-8",
        capture_output=True, check=False, timeout=60,
    )
    if response.returncode != 0:
        raise RuntimeError(
            f"{action} subprocess failed: "
            f"exit={response.returncode} "
            f"(0x{response.returncode & 0xffffffff:08X})\n"
            f"stdout={response.stdout[:8000]!r}\n"
            f"stderr={response.stderr[:8000]!r}"
        )
    try:
        result = json.loads(response.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"{action} returned invalid JSON\n"
            f"stdout={response.stdout[:8000]!r}\n"
            f"stderr={response.stderr[:8000]!r}"
        ) from exc
    if "pdf" not in result:
        raise RuntimeError(result)
    return base64.b64decode(result["pdf"])


def main():
    native = Path(sys.executable).parent / "native"
    os.environ["WEASYPRINT_DLL_DIRECTORIES"] = str(native)
    if (native / "fonts.conf").is_file():
        os.environ["FONTCONFIG_FILE"] = str(native / "fonts.conf")
        os.environ["FONTCONFIG_PATH"] = str(native)

    print("Private interpreter:", sys.executable, flush=True)
    print("Native directory:", native, flush=True)
    print("Native DLL count:", len(list(native.glob("*.dll"))), flush=True)
    print("Font configuration:", os.environ.get("FONTCONFIG_FILE"), flush=True)

    probe = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "faulthandler", "-c",
         "from weasyprint import HTML; "
         "data = HTML(string='<p>Veil PDF probe</p>').write_pdf(); "
         "assert data.startswith(b'%PDF'); "
         "print('Direct WeasyPrint PDF probe passed:', len(data))"],
        capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=60,
    )
    print("WeasyPrint probe exit:", probe.returncode, flush=True)
    print("WeasyPrint probe stdout:", repr(probe.stdout), flush=True)
    print("WeasyPrint probe stderr:", repr(probe.stderr), flush=True)

    name, alias = "Maya Chen", "PERSON_001"
    email, email_alias = "maya.chen@example.com", "EMAIL_001"
    with pymupdf.open() as document:
        page = document.new_page(width=430, height=550)
        page.draw_rect(pymupdf.Rect(30, 35, 400, 220))
        page.insert_text((40, 65), "Fictional report")
        page.insert_text((40, 105), name)
        page.insert_text((40, 135), email)
        page.insert_text((40, 165), "Status: Active")
        data = document.tobytes()

    text = parse_snapshot(data, "fictional.pdf")["text"]
    name_start, email_start = text.index(name), text.index(email)
    original = PdfReader(BytesIO(data))
    layout = export("export_pdf_layout", text=text, source_pdf=base64.b64encode(data).decode("ascii"),
                    replacements=[{"start": name_start, "end": name_start + len(name),
                                   "text": name, "replacement": alias},
                                  {"start": email_start, "end": email_start + len(email),
                                   "text": email, "replacement": email_alias}])
    with pymupdf.open(stream=data, filetype="pdf") as tagged:
        tagged.xref_set_key(tagged.pdf_catalog(), "StructTreeRoot",
                            "<< /Type /StructTreeRoot /K [] /Alt (Maya Chen) >>")
        x = tagged[0].get_contents()[2]
        tagged.update_stream(x, b"/Span << /ActualText (Maya Chen) >> BDC\n"
                             + tagged.xref_stream(x) + b"\nEMC")
        tagged_bytes = tagged.tobytes()
    from veil_engine.pdf_layout_export import review_pdf_layout
    review = review_pdf_layout(tagged_bytes, parse_snapshot(tagged_bytes, "tagged.pdf"))
    assert review.get("pdf_layout_export") and review["text"] == text
    clean = export("export_pdf_layout", text=text, source_pdf=base64.b64encode(tagged_bytes).decode("ascii"),
                   replacements=[dict(start=i, end=i + len(v), text=v, replacement=a)
                                 for i, v, a in ((name_start, name, alias), (email_start, email, email_alias))])
    assert "/StructTreeRoot" not in PdfReader(BytesIO(clean)).root_object
    fresh = export("export_pdf", text=text.replace(name, alias).replace(email, email_alias))
    with TemporaryDirectory(prefix="veil-pdf-") as directory:
        for mode, payload in (("original-layout", layout), ("tagged", clean), ("fresh", fresh)):
            path = Path(directory) / f"Export {mode}.pdf"
            path.write_bytes(payload)
            with path.open("rb") as saved_file:
                result = PdfReader(saved_file)
                assert len(result.pages) == 1
                extracted = result.pages[0].extract_text()
                for original_value in (name, email):
                    assert original_value not in extracted and original_value not in str(result.metadata)
                for expected in (alias, email_alias, "Status: Active", "Fictional report"):
                    assert expected in extracted
                if mode != "fresh":
                    assert result.pages[0].mediabox == original.pages[0].mediabox
    shaped_alias = "ليلى ACME 27"
    shaped = export("export_pdf_layout", text=text, source_pdf=base64.b64encode(data).decode("ascii"),
                    replacements=[dict(start=name_start, end=name_start + len(name), text=name,
                                       replacement=shaped_alias)])
    independent = PdfReader(BytesIO(shaped), strict=True)
    assert name not in independent.pages[0].extract_text()
    with pymupdf.open(stream=shaped, filetype="pdf") as rendered:
        margin = pymupdf.Rect(0, 550, rendered[0].rect.width, rendered[0].rect.height)
        extracted = rendered[0].get_text(clip=margin)
        assert Counter("".join(extracted.split())) == Counter("".join(shaped_alias.split()))
        assert min(rendered[0].get_pixmap(clip=margin, colorspace=pymupdf.csGRAY).samples) < 128
    print("Passed original-layout and fresh PDF exports, independently reopened from disk with pypdf.")


if __name__ == "__main__":
    main()
