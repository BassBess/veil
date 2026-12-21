"""Compare bridge page-switch costs on a disposable PDF. Run from engines/python."""
import argparse
import base64
import json
import re
import subprocess
import sys
import time

import pymupdf

from veil_engine.document_parser import parse_snapshot
from veil_engine.pdf_layout_export import review_pdf_layout


def bridge(request, payload=b""):
    framed = json.dumps(request).encode() + b"\n" + payload
    start = time.perf_counter()
    result = subprocess.run(
        [sys.executable, "-B", "-m", "veil_engine.bridge"], input=framed,
        capture_output=True, check=True,
    )
    elapsed = (time.perf_counter() - start) * 1000
    response = json.loads(result.stdout)
    if "error" in response:
        raise RuntimeError(response["error"]["code"])
    return response, elapsed, len(framed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=int, default=50)
    args = parser.parse_args()
    with pymupdf.open() as document:
        for page in range(args.pages):
            document.new_page().insert_text((55, 90), f"Fictional Morgan Example on page {page + 1}")
        original = document.tobytes()

    start = time.perf_counter()
    source = review_pdf_layout(original, parse_snapshot(original, "fixture.pdf"))["text"]
    print(f"Import and structural eligibility: {(time.perf_counter() - start) * 1000:.0f} ms")
    edits = [
        {"start": match.start(), "end": match.end(), "text": match[0], "replacement": "[PERSON_001]"}
        for match in re.finditer("Morgan Example", source)
    ]
    request = {"action": "export_pdf_layout", "source_pdf": base64.b64encode(original).decode(),
               "text": source, "replacements": edits}
    verified, elapsed, _ = bridge(request)
    artifact = base64.b64decode(verified["pdf"])
    with pymupdf.open(stream=artifact, filetype="pdf") as document:
        assert len(document) == args.pages
        assert all("[PERSON_001]" in page.get_text() and "Morgan Example" not in page.get_text()
                   for page in document)
    print(f"One rewrite and verification: {elapsed:.0f} ms")
    for page in (1, max(1, args.pages // 2), args.pages):
        previous, previous_ms, previous_bytes = bridge({**request, "preview_page": page})
        preview, preview_ms, preview_bytes = bridge(
            {"action": "preview_verified_pdf", "size": len(artifact), "page": page,
             "unreviewed_pages": verified["unreviewed_pages"]}, artifact,
        )
        assert previous["png"] == preview["png"]
        print(f"Page {page}: {previous_ms:.0f} → {preview_ms:.0f} ms; "
              f"request {previous_bytes} → {preview_bytes} bytes; identical PNG")


if __name__ == "__main__":
    main()
