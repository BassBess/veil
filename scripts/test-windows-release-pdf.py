"""Exercise both PDF paths with the staged private Windows interpreter."""
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys

import pymupdf
from pypdf import PdfReader

from veil_engine.document_parser import parse_snapshot


def export(action, **fields):
    response = subprocess.run(
        [sys.executable, "-I", "-B", "-m", "veil_engine.bridge"],
        input=json.dumps(dict(fields, action=action)), text=True, encoding="utf-8",
        capture_output=True, check=True, timeout=60,
    )
    result = json.loads(response.stdout)
    if "pdf" not in result:
        raise RuntimeError(result)
    return PdfReader(BytesIO(base64.b64decode(result["pdf"])))


def main():
    native = Path(sys.executable).parent / "native"
    os.environ["WEASYPRINT_DLL_DIRECTORIES"] = str(native)
    if (native / "fonts.conf").is_file():
        os.environ["FONTCONFIG_FILE"] = str(native / "fonts.conf")
        os.environ["FONTCONFIG_PATH"] = str(native)

    name, alias = "Maya Chen", "PERSON_001"
    with pymupdf.open() as document:
        page = document.new_page(width=430, height=550)
        page.draw_rect(pymupdf.Rect(30, 35, 400, 220))
        page.insert_text((40, 65), "Fictional report")
        page.insert_text((40, 105), name)
        page.insert_text((40, 165), "Status: Active")
        data = document.tobytes()

    text = parse_snapshot(data, "fictional.pdf")["text"]
    start = text.index(name)
    original = PdfReader(BytesIO(data))
    layout = export("export_pdf_layout", text=text, source_pdf=base64.b64encode(data).decode("ascii"),
                    replacements=[{"start": start, "end": start + len(name),
                                   "text": name, "replacement": alias}])
    fresh = export("export_pdf", text=text.replace(name, alias))
    for result in (layout, fresh):
        assert len(result.pages) == 1
        extracted = result.pages[0].extract_text()
        assert name not in extracted and name not in str(result.metadata)
        assert alias in extracted and "Status: Active" in extracted and "Fictional report" in extracted
    assert layout.pages[0].mediabox == original.pages[0].mediabox
    print("Passed staged original-layout and fresh PDF exports, independently reopened with pypdf.")


if __name__ == "__main__":
    main()
