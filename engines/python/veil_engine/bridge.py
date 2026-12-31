import json
import os
import sys

from veil_engine.local_only import offline, limit_document_worker

MAX_REQUEST = 145_000_000


def _preview_pdf(data, page_number, unreviewed_pages):
    import base64
    import pymupdf
    from veil_engine.document_parser import DocumentError

    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        if type(page_number) is not int or not 1 <= page_number <= len(pdf):
            raise DocumentError("invalid_page", "Choose a page in the PDF preview.")
        page = pdf[page_number - 1]
        longest_edge = max(page.rect.width, page.rect.height)
        if longest_edge <= 0:
            raise DocumentError("invalid_page", "This PDF page has no visible area.")
        scale = min(2.0, 1200 / longest_edge)
        image = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        return {"png": base64.b64encode(image.tobytes("png")).decode("ascii"),
                "pages": len(pdf), "unreviewed_pages": unreviewed_pages}


def main(reply=None):
    if reply is None:
        reply = sys.stdout
    try:
        offline()
        line = sys.stdin.buffer.readline(MAX_REQUEST + 1)
        if len(line) > MAX_REQUEST:
            raise ValueError("Local engine request exceeds the size limit.")
        request = json.loads(line)
        if request.get("action") in {"parse_snapshot", "parse_document", "export_docx",
                                      "export_fresh_docx", "export_pdf", "export_pdf_layout", "preview_verified_pdf", "export_native"}:
            for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
                os.environ[name] = "1"
            limit_document_worker()

        if request.get("action") == "parse_snapshot":
            from veil_engine.document_parser import DocumentError, parse_snapshot, validate_limit
            try:
                limit = validate_limit(request.get("max_file_bytes"))
                length = request.get("size")
                if type(length) is not int or not 0 <= length <= limit:
                    raise DocumentError("invalid_request", "Invalid document snapshot size.")
                data = sys.stdin.buffer.read(length)
                if len(data) != length or sys.stdin.buffer.read(1):
                    raise DocumentError("invalid_request", "Incomplete document snapshot.")
                result = parse_snapshot(data, request["file_name"], limit,
                                        include_structure=request.get("include_structure") is True)
                if request.get("pdf_layout") is True and result["file_type"] == "pdf":
                    from veil_engine.pdf_layout_export import review_pdf_layout
                    result = review_pdf_layout(data, result)
                json.dump({"document": result}, reply)
            except DocumentError as error:
                json.dump({"error": {"code": error.code, "message": str(error)}}, reply)
            return

        if request.get("action") == "preview_verified_pdf":
            from veil_engine.document_parser import DocumentError, MAX_FILE_BYTES
            try:
                size = request.get("size")
                if type(size) is not int or not 1 <= size <= MAX_FILE_BYTES:
                    raise DocumentError("invalid_file", "Choose a PDF within the import size limit.")
                data = sys.stdin.buffer.read(size)
                if len(data) != size:
                    raise DocumentError("invalid_file", "The PDF preview data is incomplete.")
                json.dump(_preview_pdf(data, request.get("page"), request.get("unreviewed_pages", [])), reply)
            except DocumentError as error:
                json.dump({"error": {"code": error.code, "message": str(error)}}, reply)
            return

        if request.get("action") == "export_pdf_layout":
            import base64
            import binascii
            from veil_engine.document_parser import DocumentError, MAX_FILE_BYTES
            from veil_engine.pdf_layout_export import export_pdf_layout
            try:
                source = request.get("source_pdf")
                if not isinstance(source, str) or len(source) > 4 * ((MAX_FILE_BYTES + 2) // 3):
                    raise DocumentError("invalid_file", "Choose a PDF within the import size limit.")
                try:
                    original = base64.b64decode(source, validate=True)
                except (ValueError, binascii.Error):
                    raise DocumentError("invalid_file", "The original PDF data is invalid. Import it again.") from None
                result = export_pdf_layout(original, request.get("text"), request.get("replacements"))
                preview_page = request.get("preview_page")
                if preview_page is not None:
                    json.dump(_preview_pdf(result.pdf, preview_page, result.unreviewed_pages), reply)
                else:
                    json.dump({
                        "pdf": base64.b64encode(result.pdf).decode("ascii"),
                        "unreviewed_pages": result.unreviewed_pages,
                        "image_pages": result.image_pages,
                        "spacing_only": result.spacing_only,
                        "removed_links": result.removed_links,
                        "tags_removed": result.tags_removed,
                        "graphics_pages": result.graphics_pages,
                        "substituted_pages": result.substituted_pages,
                        "inspected_text": result.inspected_text,
                        "inspection_limited": result.inspection_limited,
                        "exact_text_match": result.exact_text_match,
                        "displaced_pages": result.displaced_pages,
                        "changed_pages": result.changed_pages,
                    }, reply)
            except DocumentError as error:
                json.dump({"error": {"code": error.code, "message": str(error)}}, reply)
            return

        if request.get("action") == "export_native":
            import base64
            from veil_engine.document_parser import DocumentError, MAX_FILE_BYTES
            from veil_engine.native_format_export import export_native
            try:
                source = request.get("source")
                if not isinstance(source, str) or len(source) > 4 * ((MAX_FILE_BYTES + 2) // 3):
                    raise DocumentError("invalid_file", "Choose a source file within the import size limit.")
                review = {}
                try:
                    output = export_native(base64.b64decode(source, validate=True), request.get("format"),
                                           request.get("text"), request.get("replacements"), review=review)
                except (MemoryError, DocumentError):
                    raise
                except Exception:
                    raise DocumentError("native_export_failed", "Veil could not safely rewrite this document.") from None
                payload = {"document": base64.b64encode(output).decode("ascii"), **review}
                if request["format"] in {"xlsx", "pptx"}:
                    from veil_engine.docx_export import inspect_package
                    payload["package"] = inspect_package(output)
                json.dump(payload, reply)
            except DocumentError as error:
                json.dump({"error": {"code": error.code, "message": str(error)}}, reply)
            return

        if request.get("action") == "export_docx":
            import base64
            import binascii
            from veil_engine.document_parser import DocumentError, MAX_FILE_BYTES
            from veil_engine.docx_export import export_docx, inspect_package
            try:
                source = request.get("source_docx")
                if not isinstance(source, str) or len(source) > 4 * ((MAX_FILE_BYTES + 2) // 3):
                    raise DocumentError("invalid_file", "Choose a DOCX within the import size limit.")
                try:
                    original = base64.b64decode(source, validate=True)
                except (ValueError, binascii.Error):
                    raise DocumentError("invalid_file", "The original DOCX data is invalid. Import it again.") from None
                data = export_docx(original, request.get("text"), request.get("replacements"))
                payload = {"docx": base64.b64encode(data).decode("ascii")}
                if request.get("inspect") is True:
                    payload["package"] = inspect_package(data)
                json.dump(payload, reply)
            except DocumentError as error:
                json.dump({"error": {"code": error.code, "message": str(error)}}, reply)
            return

        if request.get("action") == "export_fresh_docx":
            import base64
            from veil_engine.fresh_docx import export_fresh_docx
            data = export_fresh_docx(request.get("text"))
            json.dump({"docx": base64.b64encode(data).decode("ascii")}, reply)
            return

        if request.get("action") == "export_pdf":
            import base64
            from veil_engine.pdf_export import export_pdf
            data = export_pdf(request["text"])
            json.dump({"pdf": base64.b64encode(data).decode("ascii")}, reply)
            return

        if request.get("action") == "parse_document":
            from veil_engine.document_parser import DocumentError, parse_document
            try:
                result = parse_document(request["file_path"], request.get("max_file_bytes"))
                json.dump({"document": result}, reply)
            except DocumentError as error:
                json.dump({"error": {"code": error.code, "message": str(error)}}, reply)
            return

        from veil_engine.pipeline import run_detection
        json.dump(run_detection(request["text"], request.get("entities"), request.get("language", "en"),
                                request.get("rules"), request.get("options")), reply)

    except MemoryError:
        json.dump({"error": {"code": "resource_limit", "message": "The document worker exceeded its memory limit."}}, reply)
    except ValueError as error:
        # These errors contain validated setup/rule messages, never document text.
        json.dump({"error": {"message": str(error)}}, reply)
    except Exception:
        print(
            "Detection request failed",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    # This process serves a single request. Native libraries can print
    # diagnostics (including document data) to descriptor 1, bypassing
    # redirect_stdout. Reserve the pipe exclusively for the JSON reply.
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8") as protocol:
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
            main(protocol)
