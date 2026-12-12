"""Attach post-freeze audit and independent test evidence to the public aggregate."""
from pathlib import Path
import json
import re
import shutil

from baseline import STATE
from fits import fingerprint, save_json
from inputs import cache, digest

HERE = Path("research/phase75")


def run():
    manifest = json.loads((HERE / "frozen-manifest.json").read_bytes())
    upstream = STATE / "campaigns" / fingerprint(manifest["config"]) / "aggregate.json"
    result = json.loads(upstream.read_bytes())
    for key, name in (("expanded_family_audit", "independence-after-freeze.json"),
                      ("co_reference_diagnostic", "coreference-errors.json")):
        path = STATE / name
        if path.exists():
            result[key] = json.loads(path.read_bytes())
    result["workspace_free_bytes_after_run"] = shutil.disk_usage(cache).free
    logs = STATE / "test-logs"
    independent = {}
    for name in ("phase75-13", "publisher-fixture", "rust-rendering", "rust-ipc", "engine-python-local-arabic",
                 "opt-in-cli", "resume"):
        log = logs / f"{name}.log"
        if not log.is_file():
            continue
        text = log.read_text()
        tests = re.search(r"Ran (\d+) tests?", text)
        errors = re.search(r"FAILED \(errors=(\d+)\)", text)
        passed = re.search(r"test result: ok\. (\d+) passed", text)
        match_errors = re.findall(r"^ERROR: ([^\n]+)", text, re.M)
        independent[name] = {"log": str(log), "sha256": digest(log)}
        if tests:
            independent[name].update(tests=int(tests[1]), errors=int(errors[1]) if errors else 0,
                                     failed_cases=match_errors)
        if passed:
            independent[name]["passed"] = int(passed[1])
        if name == "opt-in-cli":
            independent[name]["success"] = isinstance(json.loads(text).get("detections"), list)
        if name == "resume":
            independent[name]["success"] = "Verified frozen completed run" in text
    result["supplemental_tests"] = independent
    for cohort in ("meddocan", "sitr", "redactionbench"):
        external = result["evaluation"][cohort]
        external["typed_metric_status"] = "Unavailable in inherited untyped label projection"
        for engine in ("v1", "candidate"):
            metrics = external[engine]
            metrics["typed_exact_span_f1"] = None
            raw = metrics["counts"]
            metrics["counts"] = {k: v for k, v in raw.items() if not k.startswith(("typed_", "type_confusion/"))}
    result["published_reference_comparability"] = {
        "TAB_T8": {"source": "https://aclanthology.org/2022.cl-4.19.pdf#page=29",
                   "status": "inconclusive", "mismatch": "spaCy medium and BERT weighting unavailable"},
        "TAB_T6": {"source": "https://aclanthology.org/2022.cl-4.19.pdf#page=27",
                   "status": "reference only", "mismatch": "same unavailable official protocol dependencies"},
        "SPIA": {"source": "https://aclanthology.org/2026.acl-long.778.pdf#page=7",
                 "status": "reference only", "mismatch": "pinned 24-document family split and span projection"},
        "MEDDOCAN": {"source": "https://ceur-ws.org/Vol-2421/MEDDOCAN_overview.pdf",
                     "status": "reference only", "mismatch": "24 of 250 rows and untyped character scoring"},
        "RedactionBench": {"source": "https://arxiv.org/html/2606.18782v1",
                           "status": "reference only", "mismatch": "32 of 200 rows and character F1 rather than R-Score"},
        "Sitr": {"source": "https://huggingface.co/ahmedsamirtarjama/arabic-english-pii-gliner",
                 "status": "reference only", "mismatch": "48 selected rows and different entity policy"},
    }
    save_json(HERE / "aggregate.json", result)


if __name__ == "__main__":
    run()
