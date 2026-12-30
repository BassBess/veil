"""Read-only regression probe. No fixture names or reviewed text in diagnostics."""
import argparse
import base64
from getpass import getpass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from time import perf_counter


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def worker(action, raw=b"", **fields):
    request = json.dumps(dict(fields, action=action)).encode("utf-8") + b"\n"
    start = perf_counter()
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "engines" / "python")
           + os.pathsep + os.environ.get("PYTHONPATH", "")}
    run = subprocess.run([sys.executable, "-B", "-m", "veil_engine.bridge"],
                         env=env, input=request + raw, capture_output=True, timeout=90)
    require(run.returncode == 0, f"{action} failed with status {run.returncode}")
    response = json.loads(run.stdout)
    if "error" in response:
        raise SystemExit(f"{action} failed ({response['error'].get('code', 'verification')})")
    print(f"{action} {perf_counter() - start:.2f}s")
    return response


def compact(string):
    return "".join(string.split())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    args = parser.parse_args()
    require(shutil.which("pdftotext"), "Install Poppler's pdftotext.")
    require(args.pdf.is_file() and args.pdf.stat().st_size <= 100 * 1024**2, "Choose a PDF up to 100 MiB.")
    data = args.pdf.read_bytes()
    doc = worker("parse_snapshot", data, file_name="fixture.pdf", size=len(data), pdf_layout=True)["document"]
    require(doc.get("pdf_layout_export"), f"Layout unavailable ({doc.get('pdf_layout_reason')})")
    text = doc["text"]
    print(f"{doc['pages']} pages, {len(text.encode())} review bytes")
    value = getpass("Exact single-line test value (all matching occurrences will be tested) ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\r\n")
    token = "[PERSON_001]"
    require(value.strip() and value in text and token not in text, "Choose a matching fixture value with no existing test alias.")
    edits = [dict(start=m.start(), end=m.end(), text=value, replacement=token)
             for m in re.finditer(re.escape(value), text)]
    require(len(edits) <= 2000, "Use a less common test value.")
    result = worker("export_pdf_layout", source_pdf=base64.b64encode(data).decode("ascii"),
                    text=text, replacements=edits)
    original_layout = base64.b64decode(result["pdf"], validate=True)
    require(not result["inspection_limited"] and value not in result["inspected_text"],
            "Inspection incomplete or source value still found.")
    print("Tagged copy flattened", result["tags_removed"], "exact extracted text", result["exact_text_match"],
          "margin pages", result["displaced_pages"])
    preview = worker("preview_verified_pdf", original_layout, size=len(original_layout),
                     page=result["changed_pages"][0], unreviewed_pages=result["unreviewed_pages"])
    require(preview["pages"] == doc["pages"] and base64.b64decode(preview["png"]).startswith(b"\x89PNG"),
            "Preview failed.")
    fresh = base64.b64decode(worker("export_pdf", text=text.replace(value, token))["pdf"], validate=True)
    for mode, output in (("layout", original_layout), ("fresh", fresh)):
        check = subprocess.run(["pdftotext", "-enc", "UTF-8", "-", "-"], input=output, capture_output=True, timeout=60)
        extracted = compact(check.stdout.decode("utf-8"))
        require(check.returncode == 0 and compact(value) not in extracted and extracted.count(token) == len(edits),
                f"{mode} independent extraction differs. Check the file manually.")
        print(mode, "Poppler verified replacement count", len(edits))
    print("This probe checks text only. Inspect images and layout separately.")


if __name__ == "__main__":
    main()
