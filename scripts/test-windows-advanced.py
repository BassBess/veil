"""Compare the two detection recipes offline against fixed fictional annotations."""
import argparse
import json
from pathlib import Path
import sys
import threading
from time import perf_counter

from veil_engine.components import EngineError
from veil_engine.controller import memory_bytes
from veil_engine.language_pack import KEY
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.service import Engine
from veil_engine.tracer_runtime import LANGUAGES, runtime_folder


# These annotations are fixed independently of either detector's output.
DOCUMENTS = {
    "en": ("Contact Maya Chen at maya.chen@example.com. The committee approved the Blue Folder budget. "
           "Maya Chen will file the report on Monday.",
           [("PERSON", "Maya Chen"), ("EMAIL_ADDRESS", "maya.chen@example.com"), ("PERSON", "Maya Chen")]),
    "fr": ("Écrivez à Jean Martin à jean.martin@example.com. Le dossier Bleu reste ouvert. "
           "Jean Martin signera le compte rendu lundi.",
           [("PERSON", "Jean Martin"), ("EMAIL_ADDRESS", "jean.martin@example.com"), ("PERSON", "Jean Martin")]),
    "es": ("Lucía Herrera revisó el informe. Envíelo a lucia.herrera@example.com. "
           "El comité del Archivo Azul se reúne el lunes.",
           [("PERSON", "Lucía Herrera"), ("EMAIL_ADDRESS", "lucia.herrera@example.com")]),
    "ar": ("راجعت ليلى منصور التقرير. أرسل نسخة إلى layla.mansour@example.com.",
           [("PERSON", "ليلى منصور"), ("EMAIL_ADDRESS", "layla.mansour@example.com")]),
}
ENTITIES = ["PERSON", "EMAIL_ADDRESS"]


def annotations(text, marks):
    previous = 0
    expected = set()
    for category, value in marks:
        start = text.index(value, previous)
        previous = start + len(value)
        expected.add((category, start, previous))
    return expected


def score(engine, language, text, marks):
    start = perf_counter()
    result = engine.dispatch({"action": "detect", "language": language, "text": text, "entities": ENTITIES})
    elapsed = round((perf_counter() - start) * 1000)
    expected = annotations(text, marks)
    found = {(row["entity_type"], row["start"], row["end"]) for row in result["detections"]}
    return {"ms": elapsed, "true_positive": len(found & expected),
            "false_positive": len(found - expected), "false_negative": len(expected - found),
            "engine_rss": memory_bytes(), "tracer_peak_rss": windows_peak_rss(engine.tracer.process),
            "complete": engine.last_run["complete"]}


def windows_peak_rss(worker):
    if sys.platform != "win32" or worker is None:
        return None
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (field, ctypes.c_size_t) for field in ("peak", "working", "paged_peak", "paged",
                                                 "nonpaged_peak", "nonpaged", "pagefile", "pagefile_peak")
        ]

    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x0410, False, worker.pid)
    if not handle:
        return None
    try:
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        read = ctypes.windll.psapi.GetProcessMemoryInfo
        read.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        return counters.peak if read(handle, ctypes.byref(counters), counters.cb) else None
    finally:
        kernel.CloseHandle(handle)


def installed_bytes(directory):
    return sum(path.stat().st_size for path in directory.rglob("*") if path.is_file())


def tracer_profile(engine):
    draft = engine.dispatch({"action": "status"})["profile_template"]
    draft["name"] = "Fictional Advanced release test"
    draft["languages"] = list(LANGUAGES)
    draft["steps"] = [{"component": component, "capability": capability} for component, capability in (
        (KEY, "span_detection"), ("contextual-regions", "candidate_generation"),
        ("contextual-linear", "contextual_classification"), ("taxonomy-aware", "detection_fusion"),
        ("veil-ranking", "entity_ranking"),
    )]
    return engine.profiles.save(draft)["id"]


def long_scan(engine):
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(engine.store.root / KEY / "tokenizer.json"))
    tail = "Contact Maya Chen at longfixture@example.com."
    body = ("The review shows a routine entry and no changes. " * 500) + tail
    count = len(tokenizer.encode(body).ids)
    assert count > 4096
    result = score(engine, "en", body, [("PERSON", "Maya Chen"), ("EMAIL_ADDRESS", "longfixture@example.com")])
    print(json.dumps({"mode": "advanced", "tokens": count, "long_document": result}), flush=True)
    assert result["complete"]
    assert result["false_negative"] == 0, "At least one annotated span after the first window was missed."
    return body


def cancel_worker(engine, text):
    signal = threading.Event()
    timer = threading.Timer(0.1, signal.set)
    process = engine.tracer.process

    def checkpoint():
        if signal.is_set():
            raise EngineError("Fictional scan cancelled.", "cancelled")

    timer.start()
    try:
        engine.tracer(text, checkpoint)
    except EngineError as error:
        assert error.code == "cancelled"
        assert engine.tracer.process is None and process.poll() is not None
        print("PASS cancelled Advanced scan and reaped its worker.", flush=True)
    else:
        raise AssertionError("The long test scan completed before cancellation.")
    finally:
        timer.cancel()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disposable-catalog", type=Path, required=True,
                        help="A disposable Veil catalog with the pinned Standard test models")
    parser.add_argument("--standard-only", action="store_true")
    args = parser.parse_args()
    offline()
    with Store(args.disposable_catalog.resolve()) as store:
        engine = Engine(store)
        with engine.sessions:
            try:
                standard = engine.dispatch({"action": "profile_activate_recommended"})
                for language, (text, marks) in DOCUMENTS.items():
                    print(json.dumps({"mode": "standard", "language": language,
                                      **score(engine, language, text, marks)}), flush=True)
                if args.standard_only:
                    return
                start = perf_counter()
                advanced = tracer_profile(engine)
                engine.dispatch({"action": "profile_activate", "id": advanced})
                print(json.dumps({"mode": "advanced", "activation_ms": round((perf_counter() - start) * 1000),
                                  "runtime_bytes": installed_bytes(runtime_folder(store.root)),
                                  "model_bytes": installed_bytes(store.root / KEY),
                                  "arabic": "unsupported by this recipe"}), flush=True)
                for language in LANGUAGES:
                    text, marks = DOCUMENTS[language]
                    print(json.dumps({"mode": "advanced", "language": language,
                                      **score(engine, language, text, marks)}), flush=True)
                cancel_worker(engine, long_scan(engine))
                engine.dispatch({"action": "profile_activate", "id": advanced})
                engine.dispatch({"action": "profile_activate", "id": standard})
                assert engine.tracer.process is None
                print("PASS restarted Advanced after cancellation and switched back to Standard.", flush=True)
            finally:
                engine.tracer.close()


if __name__ == "__main__":
    main()
