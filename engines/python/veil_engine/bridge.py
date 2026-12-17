import json
import os
import sys

from veil_engine.local_only import offline, limit_document_worker

MAX_REQUEST = 145_000_000


def main():
    try:
        offline()
        line = sys.stdin.buffer.readline(MAX_REQUEST + 1)
        if len(line) > MAX_REQUEST:
            raise ValueError("Local engine request exceeds the size limit.")
        request = json.loads(line)
        if request.get("action") in {"parse_snapshot", "parse_document", "export_docx",
                                      "export_fresh_docx", "export_pdf", "export_pdf_layout"}:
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
                json.dump({"document": result}, sys.stdout)
            except DocumentError as error:
                json.dump({"error": {"code": error.code, "message": str(error)}}, sys.stdout)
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
                json.dump({
                    "pdf": base64.b64encode(result.pdf).decode("ascii"),
                    "unreviewed_pages": result.unreviewed_pages,
                    "removed_links": result.removed_links,
                }, sys.stdout)
            except DocumentError as error:
                json.dump({"error": {"code": error.code, "message": str(error)}}, sys.stdout)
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
                json.dump(payload, sys.stdout)
            except DocumentError as error:
                json.dump({"error": {"code": error.code, "message": str(error)}}, sys.stdout)
            return

        if request.get("action") == "export_fresh_docx":
            import base64
            from veil_engine.fresh_docx import export_fresh_docx
            data = export_fresh_docx(request.get("text"))
            json.dump({"docx": base64.b64encode(data).decode("ascii")}, sys.stdout)
            return

        if request.get("action") == "export_pdf":
            import base64
            from veil_engine.pdf_export import export_pdf
            data = export_pdf(request["text"])
            json.dump({"pdf": base64.b64encode(data).decode("ascii")}, sys.stdout)
            return

        if request.get("action") == "parse_document":
            from veil_engine.document_parser import DocumentError, parse_document
            try:
                result = parse_document(request["file_path"], request.get("max_file_bytes"))
                json.dump({"document": result}, sys.stdout)
            except DocumentError as error:
                json.dump({"error": {"code": error.code, "message": str(error)}}, sys.stdout)
            return

        from veil_engine.pipeline import run_detection
        json.dump(run_detection(request["text"], request.get("entities"), request.get("language", "en"),
                                request.get("rules"), request.get("options")), sys.stdout)

    except MemoryError:
        json.dump({"error": {"code": "resource_limit", "message": "The document worker exceeded its memory limit."}}, sys.stdout)
    except ValueError as error:
        # These errors contain validated setup/rule messages, never document text.
        json.dump({"error": {"message": str(error)}}, sys.stdout)
    except Exception:
        print(
            "Detection request failed",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
