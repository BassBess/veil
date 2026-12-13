"""Offline synthetic profile verification. Run with Veil's Python, using -I."""
from contextlib import contextmanager
from io import BytesIO
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
PYTHON = Path.home() / ".cache/veil-76-screen/env/bin/python"
WORKER = Path(__file__).with_name("worker.py")
sys.path.insert(0, str(ROOT / "engines/python"))
from veil_engine.local_only import offline
from veil_engine.components import EngineError, algorithms
from veil_engine.document_parser import parse_snapshot
from veil_engine.model_store import Store
from veil_engine.preview_profiles import CellBounds, register_profile, detect_preview
from veil_engine.runtime import ModelSessions
from veil_engine.service import Engine


def require(ok, msg):
    if not ok:
        raise RuntimeError(msg)


class Predictor:
    """Single outstanding request, with cancellation and a bounded reply."""

    def __init__(self, proc, *, tracer=False):
        self.proc = proc
        self.tracer = tracer
        self.rows = None

    def receive(self, checkpoint, *, timeout=170, max_reply=262144):
        deadline = None if timeout is None else time.monotonic() + timeout
        buf = bytearray()
        try:
            while True:
                checkpoint()
                if deadline is not None and time.monotonic() >= deadline:
                    raise EngineError("Worker timed out.", "timeout")
                if not select.select([self.proc.stdout], [], [], .1)[0]:
                    continue
                data = os.read(self.proc.stdout.fileno(), 65536)
                if not data or len(buf) + len(data) > max_reply:
                    raise EngineError("Invalid worker reply.", "invalid_prediction")
                buf.extend(data)
                if b"\n" in data:
                    return json.loads(buf)
        except BaseException:
            self.proc.kill()
            raise

    def __call__(self, text, checkpoint):
        self.rows = None
        require(0 < len(text.encode("utf-8")) <= 500_000 if self.tracer else 0 < len(text) <= 512,
                "Input is outside the preview size limit")
        checkpoint()
        self.proc.stdin.write(json.dumps(text, ensure_ascii=False).encode("utf-8") + b"\n")
        self.proc.stdin.flush()
        if self.tracer:
            self.rows = self.receive(checkpoint, timeout=None, max_reply=16_000_000)
        else:
            self.rows = self.receive(checkpoint)
        return self.rows


@contextmanager
def running(name, pack=None):
    command = [str(PYTHON), "-I", "-B", "-u", str(WORKER), name]
    env = dict(os.environ)
    if pack:
        env["VEIL79_PACK"] = str(pack)
    with subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            predict = Predictor(proc, tracer=name == "tracer")
            info = predict.receive(lambda: None)
            require(info["ready"] == name, "Wrong worker")
            yield predict, info
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()


def cases():
    """All values are fictional test fixtures. No file input is accepted."""
    from docx import Document
    from openpyxl import Workbook

    def case(name, data, value, kind):
        doc = parse_snapshot(data, name, include_structure=True)
        text = doc["text"]
        require(text.count(value) == 1, "Fixture was parsed unexpectedly")
        return name, text, doc.get("structure"), value, kind

    for name, pattern, value, kind in [
        ("person", "📄 Résumé — The employee is {}.", "Alex Chen", "PERSON"),
        ("email", "Send the receipt to {}.", "alex.chen+lab@example.org", "EMAIL_ADDRESS"),
        ("phone", "Call {}.", "+1 (202) 555-0147", "PHONE_NUMBER"),
        ("employee", "Employee ID {}", "EMP-004271", "EMPLOYEE_ID"),
        ("iban", "IBAN {}", "GB82 WEST 1234 5698 7654 32", "IBAN_CODE"),
        ("ip", "Client IP {}", "192.0.2.42", "IP_ADDRESS"),
        ("card_wrap", "Payment card number is {}.", "4242 4242\n4242 4242", "CREDIT_CARD"),
        ("control_stock", "Stock code {}", "EMP-004271", None),
        ("control_invoice", "Public invoice reference {}", "1234567890123456", None),
        ("control_rows", "Total rows processed {}", "1234567890", None),
    ]:
        yield case(name + ".txt", pattern.format(value).encode(), value, kind)
    for tag, value in [("plain", "4242424242424242"), ("spaces", "4242 4242 4242 4242"),
                       ("hyphens", "4242-4242-4242-4242"), ("wrap", "4242 4242\r\n4242 4242"),
                       ("amex", "3782 822463 10005")]:
        data = f'card_number,currency\r\n"{value}",USD\r\n'.encode()
        yield case("card_" + tag + ".csv", data, value.replace("\r\n", "  "), "CREDIT_CARD")
    for name, prefix, value, kind in [
        ("count2", "Record count: ", "2025550147", None),
        ("phone2", "Telephone: ", "2025550147", "PHONE_NUMBER"),
        ("sku2", "Inventory SKU: ", "HR-88319", None),
        ("staff2", "Employee ID: ", "HR-88319", "EMPLOYEE_ID"),
        ("account2", "Bank account number: ", "1234567890123456", "BANK_ACCOUNT"),
    ]:
        yield case(name + ".txt", (prefix + value).encode(), value, kind)
    stream = BytesIO()
    book = Workbook()
    book.active.append(["card_number", "currency"])
    book.active.append(["4242 4242\n4242 4242", "USD"])
    book.save(stream)
    book.close()
    yield case("card_wrap.xlsx", stream.getvalue(), "4242 4242 4242 4242", "CREDIT_CARD")
    stream = BytesIO()
    doc = Document()
    doc.add_paragraph("Payment card number is 4242 4242\n4242 4242.")
    doc.save(stream)
    yield case("card_wrap.docx", stream.getvalue(), "4242 4242\n4242 4242", "CREDIT_CARD")


def measure(ranges, text, value):
    start = text.index(value)
    end = start + len(value)
    hits = {i for a, b, _ in ranges for i in range(a, b)}
    n = len(hits.intersection(range(start, end)))
    return dict(coverage="full" if n == len(value) else "partial" if n else "none",
                digits_exposed=sum(text[i].isdigit() and i not in hits for i in range(start, end)),
                outside_chars=len(hits) - n,
                exact_types=sorted({kind for a, b, kind in ranges if a == start and b == end}),
                overlapping_types=sorted({kind for a, b, kind in ranges if a < end and b > start}))


def run_case(engine, mode, predictor, fixture):
    name, text, layout, value, kind = fixture
    predictor.rows = None
    before = time.monotonic()
    spans = detect_preview(engine, dict(action="detect", text=text, language="en", structure=layout))["detections"]
    elapsed = round((time.monotonic() - before) * 1000, 1)
    calls = sum(m["model_calls"] for m in engine.last_run["metrics"]
                if m["component"] == f"veil-{mode}-preview")
    require(engine.last_run["complete"] and calls == 1 and predictor.rows is not None,
            "No model call recorded")
    bounds, previous = CellBounds(layout, len(text)), 0
    auto, all_spans = [], []
    for span in spans:
        a, b, label = span["start"], span["end"], span["entity_type"]
        require(previous <= a < b <= len(text) and text[a:b] == span["text"], "Bad final offsets")
        require(bounds.contains(a, b), "Final span crosses a cell boundary")
        previous = b
        all_spans.append((a, b, label))
        if not span.get("requires_review"):
            auto.append((a, b, label))
    raw = measure(predictor.rows, text, value)
    selected = measure(auto, text, value)
    return dict(expected=kind, ms=elapsed, model=raw, automatic=selected,
                extra_types=[x["entity_type"] for x in spans
                             if x["end"] <= text.index(value) or x["start"] >= text.index(value)+len(value)],
                review_types=[x["entity_type"] for x in spans if x.get("requires_review")],
                including_review=measure(all_spans, text, value),
                exact_typed=kind in selected["exact_types"] if kind else None)


def verify(mode, predict, fixtures, results):
    registry = algorithms()
    profile = register_profile(registry, mode, predict)
    with tempfile.TemporaryDirectory(prefix="veil77-") as folder, \
            Store(Path(folder) / "catalog") as store, ModelSessions() as sessions:
        engine = Engine(store, sessions, registry=registry)
        saved = engine.dispatch(dict(action="profile_save", profile=profile))
        engine.dispatch(dict(action="profile_activate", id=saved["id"]))
        require(engine.profiles.active_id() == saved["id"], "Profile did not activate")
        try:
            engine.dispatch(dict(action="detect", language="fr", text="Bonjour"))
        except EngineError as error:
            require(error.code == "unsupported_input", "Unexpected language error")
        else:
            raise RuntimeError("English-only profile accepted an unsupported language")
        for fixture in fixtures:
            name = fixture[0]
            try:
                row = run_case(engine, mode, predict, fixture)
                results[name] = row
                print(mode, name, row["model"]["coverage"], "->", row["automatic"]["coverage"],
                      row["automatic"]["overlapping_types"], row["ms"], "ms", flush=True)
            except Exception as error:
                traceback.print_exc()
                results[name] = {"error": getattr(error, "code", type(error).__name__)}
                if predict.proc.poll() is not None:
                    raise


def main():
    os.umask(0o077)
    offline()
    fixtures = list(cases())
    report = dict(scope="Synthetic engine preview only. No customer files or benchmark scores.",
                  fixtures=len(fixtures), profiles={}, complete=False)
    with tempfile.NamedTemporaryFile(mode="w", prefix="veil77b-results-", suffix=".json",
                                     dir=Path.home() / "Downloads", delete=False) as out:
        print("Report", out.name, flush=True)
        for mode, name in [("fast", "cbx"), ("accurate", "tracer")]:
            results = {}
            summary = dict(cases=results)
            report["profiles"][mode] = summary
            try:
                print("Verifying and loading", name, flush=True)
                started = time.monotonic()
                with running(name) as (predict, info):
                    summary.update(worker=info, load_seconds=round(time.monotonic() - started, 2))
                    verify(mode, predict, fixtures, results)
            except Exception as error:
                traceback.print_exc()
                summary["error"] = type(error).__name__
            good = {k: v for k, v in results.items() if "error" not in v}
            summary["successful_calls"] = len(good)
            summary["model_hits"] = sum(bool(v["model"]["overlapping_types"]) for v in good.values()
                                        if v["expected"])
            if not summary["model_hits"] and "error" not in summary:
                summary["error"] = "No raw matches on any positive fixture"
            summary["raw_coverage_lost"] = [k for k, v in good.items() if v["expected"]
                                            and v["model"]["coverage"] == "full"
                                            and v["automatic"]["coverage"] != "full"]
            summary["exact_typed_automatic"] = sum(v["exact_typed"] is True for v in good.values())
            summary["exposed_cards"] = [k for k, v in good.items()
                                        if v["expected"] == "CREDIT_CARD" and v["automatic"]["digits_exposed"]]
            summary["missed_or_partial"] = [k for k, v in good.items()
                                            if v["expected"] and v["automatic"]["coverage"] != "full"]
            summary["controls_touched"] = [k for k, v in good.items()
                                           if not v["expected"] and v["automatic"]["coverage"] != "none"]
            summary["review_controls"] = [k for k, v in good.items() if not v["expected"]
                                          and v["including_review"]["coverage"] != "none"
                                          and v["automatic"]["coverage"] == "none"]
            summary["extra_masking"] = {k: v["extra_types"] for k, v in good.items()
                                        if v["automatic"]["outside_chars"]}
            print(mode, {k: v for k, v in summary.items() if k not in ("cases", "worker")}, flush=True)
            report["complete"] = (len(report["profiles"]) == 2 and all(
                "error" not in s and s["successful_calls"] == len(fixtures) for s in report["profiles"].values()))
            out.seek(0)
            json.dump(report, out, indent=2, allow_nan=False)
            out.truncate()
            out.flush()
    print("Report", out.name)
    if not report["complete"] or any(s["exposed_cards"] for s in report["profiles"].values()):
        raise SystemExit("Incomplete execution or exposed card digits. Review the report.")
    for summary in report["profiles"].values():
        original = [v for k,v in summary["cases"].items() if v["expected"] and not k.endswith("2.txt")]
        if sum(v["exact_typed"] for v in original) != 14:
            raise SystemExit("Regression in original positive cases. Inspect report.")
    print("Execution complete. Inspect new cases, review counts and extra masking.")


if __name__ == "__main__":
    main()
