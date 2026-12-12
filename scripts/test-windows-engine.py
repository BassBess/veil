"""Exercise the shipped isolated worker and document bridge on Windows."""
import base64
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys

from docx import Document
from pypdf import PdfReader

prefix, test_dir = map(Path, sys.argv[1:])
spec = importlib.util.spec_from_file_location("windows_setup", prefix / "setup.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)
setup.verify_runtime(prefix)
catalog = setup.roaming_app_data() / (prefix / "app-id.txt").read_text().strip() / "privacy-engine"

fixtures = (
    ("en", "Jean Martin lives in London. Contact jean@example.com."),
    ("fr", "Jean Martin habite à Paris. Contact : jean@example.com."),
    ("es", "María García vive en Madrid. Contacto: maria@example.com."),
    ("ar", "يعيش محمد أحمد في بيروت. بريده هو ali@example.com."),
)


def worker(module, payload, *args):
    command = [sys.executable, "-I", "-B", "-X", "utf8", "-m", module, *args]
    response = subprocess.run(command, input=payload, stdout=subprocess.PIPE, check=True, timeout=180)
    return [json.loads(line) for line in response.stdout.splitlines()]


requests = [{"action": "status"}]
for lang, content in fixtures:
    requests.extend([{"action": "detect", "language": lang, "text": content,
                      "entities": ["PERSON", "EMAIL_ADDRESS"]}, {"action": "status"}])
frames = worker("veil_engine.service", b"".join(
    json.dumps({**request, "request_id": number}).encode() + b"\n"
    for number, request in enumerate(requests, 1)), "serve", str(catalog))
assert len(frames) == len(requests), "Worker returned incomplete responses"
for number, frame in enumerate(frames, 1):
    assert frame.get("request_id") == number, f"Worker protocol error at request {number}: {frame.get('code')}"
    assert "result" in frame, f"Worker failure at request {number}: {frame.get('code')}"
initial = frames[0]["result"]
assert initial["active_profile"] == initial["recommended_profile"]["saved_id"] and initial["active_profile"]
assert initial["runtime_status"] == {"onnx": True, "gliner": False}
assert len(initial["models"]) == 2 and all(m["active"] for m in initial["models"])
for (lang, content), frame, state in zip(fixtures, frames[1::2], frames[2::2], strict=True):
    detections = frame["result"]["detections"]
    assert any(span["entity_type"] == "EMAIL_ADDRESS" and span["text"] in content for span in detections), lang
    trace = state["result"]["last_run"]
    calls = [stage["model_calls"] for stage in trace["metrics"] if stage["component"].startswith("model:")]
    assert trace["complete"] and len(calls) == 2 and all(calls), f"Both models must execute for {lang}"
    print(f"PASS offline {lang} inference through the framed worker with both bundled models")
assert all(m["loaded"] for m in frames[-1]["result"]["models"]), "Both neural sessions must be loaded"
print("PASS both pinned CPU model sessions loaded under Veil Default v1")


def bridge(action, **parameters):
    payload = json.dumps({"action": action, **parameters}).encode()
    response, = worker("veil_engine.bridge", payload)
    assert "error" not in response, f"Document bridge rejected {action}"
    return response


text = fixtures[1][1]
original = test_dir / "Dossier fictif été.docx"
source = Document()
source.add_paragraph(text)
source.save(original)
parsed = bridge("parse_document", file_path=str(original))["document"]
assert parsed["text"].strip() == text
protected = text.replace("Jean Martin", "PERSON_001").replace("jean@example.com", "EMAIL_001")
replacements = [{"start": text.index(value), "end": text.index(value) + len(value), "text": value,
                 "replacement": replacement}
                for value, replacement in (("Jean Martin", "PERSON_001"), ("jean@example.com", "EMAIL_001"))]
retained = base64.b64decode(bridge("export_docx", source_docx=base64.b64encode(original.read_bytes()).decode(),
                                   text=text, replacements=replacements, inspect=True)["docx"])
assert Document(io.BytesIO(retained)).paragraphs[0].text == protected
fresh = base64.b64decode(bridge("export_fresh_docx", text=protected)["docx"])
assert Document(io.BytesIO(fresh)).paragraphs[0].text == protected
pdf = base64.b64decode(bridge("export_pdf", text=protected)["pdf"])
assert "PERSON_001" in PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
print("PASS French DOCX import, both DOCX export modes and PDF export through the shipped bridge")
