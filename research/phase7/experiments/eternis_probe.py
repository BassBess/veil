"""Evaluate bounded Eternis tool proposals on the frozen fictional challenge."""
import argparse
from collections import Counter
from hashlib import file_digest
import json
from pathlib import Path
from resource import getrusage, RUSAGE_SELF
from time import perf_counter
import re

from evaluation.phase7 import write_report
from evaluation.semantic_bench import measure, summarize
from evaluation.semantic_cohorts import load
from prepare import ROOT
from study import detector
from veil_engine.local_only import offline

TOOL = {
    "type": "function",
    "function": {
        "name": "replace_entities",
        "description": "Propose replacements of literal source substrings",
        "parameters": {
            "type": "object",
            "properties": {"replacements": {
                "type": "array",
                "items": {"type": "object", "properties": {
                    "original": {"type": "string"}, "replacement": {"type": "string"}},
                    "required": ["original", "replacement"]}
            }},
            "required": ["replacements"]
        }
    }
}
TASKS = {
    "standalone": "Find private identifiers. Suggest appropriate substitutes for exact source substrings.",
    "indirect": "Find distinctive descriptions that could identify a person. Use exact source substrings.",
    "verify": "Consider only the listed literal candidates. Return only the sensitive candidates, or an empty list.",
    "replace": "Propose short substitutes only for marked source phrases. Keep the grammatical role and generalize distinctive facts.",
}


def prompt(text, role, allowed):
    source = json.dumps({"source": text, "allowed": allowed}, ensure_ascii=False)
    return ("<|im_start|>system\nYou protect personal information. " + TASKS[role] +
            " Use the replace_entities tool.\n<tools>\n" + json.dumps(TOOL) +
            "\n</tools>\n<|im_end|>\n<|im_start|>user\n" + source +
            "\n/no_think<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n")


def occurrences(source, response, allowed=None, *, allow_json=False):
    """Require complete structured calls and one exact occurrence per source value."""
    found, rejected = {}, Counter()
    calls = re.findall(r"(<\|tool_call\|>|<tool_call>)(.*?)(?:</\|tool_call\|>|</tool_call>)",
                       response, flags=re.S)
    if not calls and allow_json:
        payload = response.strip()
        fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", payload, re.S | re.I)
        if fenced:
            payload = fenced[1]
        try:
            candidate = json.loads(payload)
            if isinstance(candidate, dict) and set(candidate) == {"replacements"}:
                calls = [("bounded-json", json.dumps({"name": "replace_entities", "arguments": candidate}))]
                rejected["json_fallback_calls"] += 1
        except ValueError:
            pass
    if not calls:
        return {}, Counter({"missing_complete_call": 1})
    for _, payload in calls:
        try:
            body = json.loads(payload)
            items = body["arguments"]["replacements"]
            if body["name"] != "replace_entities" or not isinstance(items, list) or len(items) > 40:
                raise ValueError
        except (ValueError, TypeError, KeyError):
            rejected["invalid_call"] += 1
            continue
        for item in items:
            if (not isinstance(item, dict) or set(item) != {"original", "replacement"}
                    or not all(isinstance(v, str) and 0 < len(v) <= 1100 for v in item.values())):
                rejected["invalid_item"] += 1
                continue
            original, replacement = item["original"], item["replacement"]
            start = source.find(original)
            if start < 0 or (allowed is not None and original not in allowed):
                rejected["invented_or_unapproved_span"] += 1
            elif source.find(original, start + 1) >= 0:
                rejected["ambiguous_occurrence"] += 1
            elif (start, start + len(original)) in found:
                rejected["duplicate_occurrence"] += 1
            else:
                found[start, start + len(original)] = replacement
    return found, rejected


def safe_replacement(value):
    if (not value.strip() or len(value) > 128 or any(ord(c) < 32 for c in value)
            or ("@" in value and not value.casefold().endswith(".invalid"))):
        return False
    # This small experiment uses textual roles and inert identifiers only.
    return not any(ch.isdigit() for ch in value) and "://" not in value


def main(args):
    offline()
    from llama_cpp import Llama, __version__

    model_path = args.assets / "eternis/model.gguf"
    metadata = json.loads((ROOT / "manifests/eternis.json").read_text())
    with model_path.open("rb") as stream:
        model_digest = file_digest(stream, "sha256").hexdigest()
    if model_digest != metadata["sha256"]:
        raise ValueError("Eternis GGUF hash mismatch")
    started = perf_counter()
    model = Llama(model_path=str(model_path), n_threads=args.threads, n_threads_batch=args.threads,
                  n_ctx=2048, n_batch=192, n_gpu_layers=0, seed=7302026, verbose=False)
    cold = (perf_counter() - started) * 1000
    rows, revision = load(args.assets, "challenge")
    report = {"revision": metadata["revision"], "model_sha256": model_digest, "data_sha256": revision,
              "model_bytes": model_path.stat().st_size, "threads": args.threads, "llama_cpp_python": __version__,
              "cold_ms": cold, "seed": 7302026, "status": "executing", "roles": {}}
    report["allow_bounded_json_fallback"] = args.allow_json
    for role in args.roles:
        observations, errors, counts = [], Counter(), Counter()
        for row in rows[:args.count]:
            text = row["text"]
            base, _, _, have_v1 = detector(args.cache, "v1", row)
            original_types = {(c.start, c.end, c.category) for c in base}
            if role == "verify":
                allowed = [text[c.start:c.end] for c in base if c.category in
                           {"PERSON", "ORGANIZATION", "LOCATION", "INDIRECT_IDENTIFIER"}][:6]
            elif role == "replace":
                allowed = [text[a:b] for a, b, _, policy in sorted(row["gold"]) if policy == "INDIRECT"][:3]
                if not allowed:
                    continue
            else:
                allowed = None
            started = perf_counter()
            reply = model.create_completion(prompt(text, role, allowed), temperature=0.,
                                            max_tokens=args.max_tokens, stop=["<|im_end|>"])
            payload = reply["choices"][0]["text"]
            spans, rejected = occurrences(text, payload, allowed, allow_json=args.allow_json)
            errors.update(rejected)
            untyped = {(a, b, "UNKNOWN") for a, b in spans}
            if role == "verify":
                untyped = {s for s in original_types if s[:2] in spans}
            if role == "replace":
                counts["approved_replacement_slots"] += len(allowed)
                counts["accepted_syntax_and_safety"] += sum(safe_replacement(v) and v.casefold() not in text.casefold()
                                                          for v in spans.values())
            metrics = measure(row, untyped, set(), "challenge")
            hybrid = measure(row, original_types | {s for s in untyped if not any(
                a < s[1] and b > s[0] for a, b, _ in original_types)}, original_types, "challenge")
            timing = {"ms": (perf_counter() - started) * 1000, "error": None, "cpu": 0,
                      "memory": getrusage(RUSAGE_SELF).ru_maxrss * 1024}
            observations.append(({**metrics, **timing}, {**hybrid, **timing, "error": None if have_v1 else "missing_v1"}))
        if observations:
            report["roles"][role] = {"standalone_metrics": summarize([a for a, _ in observations]),
                                     "v1_combined_metrics": summarize([b for _, b in observations]),
                                     "validation": errors, "replacement_proxy": counts}
        write_report(args.output, report)
        print(role, len(observations), dict(errors), flush=True)
    report["status"] = "evaluated"
    write_report(args.output, report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, default=ROOT / "assets")
    parser.add_argument("--cache", type=Path, default=ROOT / "private-cache")
    parser.add_argument("--output", type=Path, default=ROOT / "results/eternis.json")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--count", type=int, default=16)
    parser.add_argument("--max-tokens", type=int, default=192)
    parser.add_argument("--allow-json", action="store_true")
    parser.add_argument("--roles", nargs="+", choices=list(TASKS), default=list(TASKS))
    main(parser.parse_args())
