"""Explicit offline OCR of rendered pages for a separate TXT review, never a redacted PDF."""
import argparse
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

MAX_BYTES = 100 * 1024 * 1024
MAX_TEXT = 500_000


def recognize(path, language, dpi, tesseract):
    import pymupdf as fitz
    if not re.fullmatch(r"[a-zA-Z0-9_]+(?:\+[a-zA-Z0-9_]+)*", language):
        raise ValueError("Invalid language code.")
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError("Choose a non-empty local file up to 100 MiB.")
    result = bytearray()
    empty = []
    with fitz.open(path) as doc:
        if not doc.is_pdf or doc.needs_pass or doc.is_repaired or not 1 <= len(doc) <= 500:
            raise ValueError("Choose an unlocked PDF with 1 to 500 readable pages.")
        for number, page in enumerate(doc, 1):
            scale = dpi / 72
            width, height = (math.ceil(value * scale) for value in (page.rect.width, page.rect.height))
            if not min(width, height) or max(width, height) > 16000 or width * height > 24_000_000:
                raise ValueError("Page too large. Try a lower DPI.")
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, colorspace=fitz.csGRAY)
            run = subprocess.run([tesseract, "stdin", "stdout", "-l", language, "--dpi", str(dpi)],
                                 input=pix.tobytes("png"), capture_output=True, timeout=60,
                                 env={**os.environ, "OMP_THREAD_LIMIT": "1"})
            if run.returncode:
                raise ValueError("OCR failed. Check tesseract --list-langs for installed language data.")
            text = run.stdout.decode("utf-8").strip()
            if not text:
                empty.append(number)
            if number > 1:
                result.extend(b"\n\n")
            result.extend(text.encode("utf-8"))
            if len(result) > MAX_TEXT or 0 in result:
                raise ValueError("OCR text exceeds the review limits. Split the PDF first.")
    if not result.strip():
        raise ValueError("No text recognized. Try a different language or resolution.")
    if empty:
        print("No text recognized on pages", *empty, file=sys.stderr)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--lang", default="eng", help="Installed language codes, e.g. ara+eng")
    parser.add_argument("--dpi", type=int, choices=(150, 200, 250, 300), default=250)
    args = parser.parse_args()
    tool = shutil.which("tesseract")
    if not tool or args.output.suffix.lower() != ".txt" or args.output.exists():
        parser.error("Install Tesseract and choose a new .txt output path.")
    try:
        if sys.platform == "linux":
            import resource
            soft, hard = resource.getrlimit(resource.RLIMIT_AS)
            limit = min(v for v in (soft, hard, 1_610_612_736) if v != resource.RLIM_INFINITY)
            resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
        content = recognize(args.pdf, args.lang, args.dpi, tool)
        with open(args.output, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as output:
            output.write(content)
    except (OSError, RuntimeError, ValueError, MemoryError, subprocess.TimeoutExpired) as exc:
        parser.error("OCR could not finish. Check the file, language, output and size." if
                     type(exc) is not ValueError else str(exc))
    print("Sensitive plaintext written. Check every page against the scan. Import TXT into Veil and export a fresh copy.")


if __name__ == "__main__":
    main()
