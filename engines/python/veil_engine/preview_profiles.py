"""Explicit opt-in for English Fast and Accurate engines with an injected local predictor.

This module registers nothing on import. The host owns the predictor lifetime.
"""
from bisect import bisect_right
import re

from veil_engine.components import Capability, EngineError
from veil_engine.default_recipe import profile_template
from veil_engine.document_parser import MAX_STRUCTURED_CELLS
from veil_engine.structured import luhn, normalize

FAST = {
    "PERSON": "PERSON", "DATE_OF_BIRTH": "DATE_OF_BIRTH",
    "EMAIL": "EMAIL_ADDRESS", "PHONE": "PHONE_NUMBER", "ADDRESS": "STREET_ADDRESS",
    "BANK_ACCOUNT": "BANK_ACCOUNT", "PAYMENT_CARD": "CREDIT_CARD",
    "CUSTOMER_ID": "CUSTOMER_ID", "NATIONAL_ID": "NATIONAL_ID", "PASSPORT": "PASSPORT",
    "TAX_ID": "TAX_ID", "DRIVERS_LICENSE": "DRIVER_LICENSE", "USERNAME": "USERNAME",
    "URL": "URL", "IP_ADDRESS": "IP_ADDRESS", "SECRET": "SECRET",
    "EMPLOYEE_ID": "EMPLOYEE_ID", "PATIENT_ID": "MEDICAL_ID",
}
ACCURATE = {
    "private_person": "PERSON", "private_email": "EMAIL_ADDRESS",
    "private_phone": "PHONE_NUMBER", "private_address": "STREET_ADDRESS",
    "private_url": "URL", "private_date": "DATE_TIME", "account_number": "ACCOUNT_NUMBER",
    "secret": "SECRET", "other_pii": "INDIRECT_IDENTIFIER",
}
MAPPINGS = {"fast": FAST, "accurate": ACCURATE}
_WRAP = re.compile(r"(?<![\w+(-])[0-9]{4}[ -][0-9]{4}\r?\n[ ]{0,4}[0-9]{4}[ -][0-9]{4}(?![\w-]| [0-9])")
_CUE = re.compile(
    r"""(?ix)(?<!\w)(?:(?:payment|credit|debit)[ _-]*)?card(?:[ _-]*(?:number|num|no\.?|pan))?"""
    r"""["']?[ \t]*(?:is\b|:|=|\#)?[ \t]*["']?\Z"""
)


class CellBounds:
    def __init__(self, layout, size):
        self.starts, self.ends, self.positions = [], [], []
        self.structured = layout is not None
        if not self.structured:
            return
        error = EngineError("Complete spreadsheet cell offsets are required for this preview.", "unsupported_input")
        if not isinstance(layout, dict) or layout.get("complete") is not True:
            raise error
        cells = layout.get("cells")
        if not isinstance(cells, list) or len(cells) > MAX_STRUCTURED_CELLS:
            raise error
        last = 0
        previous = (-1, -1, -1)
        for cell in cells:
            if not isinstance(cell, dict):
                raise error
            a, b = cell.get("start"), cell.get("end")
            if type(a) is not int or type(b) is not int or not last <= a < b <= size:
                raise error
            pos = tuple(cell.get(k) for k in ("table", "row", "column"))
            if any(type(v) is not int or v < 0 for v in pos) or pos <= previous:
                raise error
            previous = pos
            self.positions.append(pos)
            self.starts.append(a)
            self.ends.append(b)
            last = b

    def contains(self, a, b):
        if not self.structured:
            return True
        pos = bisect_right(self.starts, a) - 1
        return pos >= 0 and b <= self.ends[pos]


def card_ranges(text, bounds):
    """Extend the core card rule only with a card label or a card column header."""
    t = normalize(text)
    if len(t) != len(text):
        raise EngineError("Card normalization changed offsets.", "invalid_prediction")
    for match in _WRAP.finditer(t):
        a, b = match.span()
        if bounds.contains(a, b) and _CUE.search(t[max(0, a-100):a]) and luhn(match[0]):
            yield a, b
    # The existing shared core already handles straight card numbers. In cells,
    # LF and CRLF become one or two spaces. Accept those within the cell only.
    if bounds.structured:
        card_columns = set()
        for (table, row, col), a, b in zip(bounds.positions, bounds.starts, bounds.ends, strict=True):
            value = t[a:b].strip()
            if row == 0 and _CUE.fullmatch(value):
                card_columns.add((table, col))
            if row == 0 or (table, col) not in card_columns:
                continue
            if re.fullmatch(r"[0-9](?:[ -]{0,2}[0-9]){12,18}", value) and luhn(value):
                start = t.index(value, a, b)
                yield start, start + len(value)


_NAME_FIELD = re.compile(r"(?i)[ \t]*(?:employee|employee name|full name|name|patient name|customer name)[ \t]*[:：][ \t]*")
_NAME = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*(?:[ \t]+[^\W\d_]+(?:[-'’][^\W\d_]+)*){1,4}")


def repeated_people(text, rows):
    """Supply a full candidate for an exact, fragmented repeat in short preview text."""
    if len(text) > 512 or len(rows) > 512:
        return
    for anchor in rows:
        if anchor["entity_type"] != "PERSON":
            continue
        name = anchor["text"]
        a, b = anchor["start"], anchor["end"]
        if (not _NAME.fullmatch(name) or not _NAME_FIELD.fullmatch(text[text.rfind("\n", 0, a)+1:a])
                or text[b:].split("\n", 1)[0].strip()):
            continue
        for match in re.finditer(r"(?<![\w'’@-])" + re.escape(name) + r"(?![\w'’@-])", text):
            start, end = match.span()
            if (start, end) == (a, b):
                continue
            hits = [x for x in rows if x["start"] < end and start < x["end"]]
            if len(hits) < 2 or any(x["entity_type"] != "PERSON" or x.get("requires_review")
                                    or not start <= x["start"] < x["end"] <= end
                                    or x["text"] == name for x in hits):
                continue
            if (any(x["start"] == start and x["text"] == name.split()[0] for x in hits)
                    and any(x["end"] == end and len(x["text"]) >= 2 for x in hits)):
                yield {**anchor, "start": start, "end": end, "evidence": "context"}


class LocalDetector:
    """predict(text, checkpoint) returns (start, end, native label) triples."""

    def __init__(self, mode, predict):
        self.mapping = MAPPINGS[mode]
        self.source = f"veil-{mode}-preview"
        self.predict = predict

    def detect(self, request):
        text = request.text
        if not text.strip():
            return []
        bounds = CellBounds(request.structure, len(text))
        out = []
        if "CREDIT_CARD" in request.entities:
            for a, b in card_ranges(text, bounds):
                out.append(dict(start=a, end=b, text=text[a:b], entity_type="CREDIT_CARD",
                                evidence="validated", confidence=.99, source="verified card boundary"))
        def checkpoint():
            request.checkpoint()
            child = getattr(self.predict, "process", None)
            if child is not None and request.check_worker_memory is not None:
                from veil_engine.controller import memory_bytes
                import sys
                if sys.platform.startswith("linux"):
                    from veil_engine.optional_runtime import tree_rss
                    measured = tree_rss(child.pid)
                else:
                    measured = memory_bytes(child.pid)
                if not measured:
                    raise EngineError("Worker memory measurement is unavailable.", "memory_budget")
                request.check_worker_memory(measured)

        rows = request.infer(self.predict, text, checkpoint)
        error = EngineError("The preview model returned invalid predictions.", "invalid_prediction")
        if not isinstance(rows, list) or len(rows) > 50000:
            raise error
        for index, row in enumerate(rows):
            if not index % 128:
                request.checkpoint()
            if not isinstance(row, (tuple, list)) or len(row) != 3:
                raise error
            a, b, label = row
            if (type(a) is not int or type(b) is not int or not 0 <= a < b <= len(text)
                    or not isinstance(label, str) or label not in self.mapping):
                raise error
            kind = self.mapping[label]
            if kind not in request.entities:
                continue
            if not bounds.contains(a, b):
                raise EngineError("A model prediction crosses a spreadsheet boundary. Review separately.",
                                  "unsupported_input")
            # These decoders supply labels, not calibrated confidences. A fixed
            # ranking value is used only for the existing component contract.
            item = dict(start=a, end=b, text=text[a:b], entity_type=kind, confidence=.5,
                        source=self.source, provenance=[self.source], native_labels=[label])
            if label == "other_pii":
                item["requires_review"] = True
            out.append(item)
        if not bounds.structured:
            out.extend(list(repeated_people(text, out)))
        return out


def register_profile(registry, mode, predictor):
    """Register on a caller-owned registry. The caller explicitly saves and activates."""
    from veil_engine.profiles import DEFAULT_STEPS
    detector = LocalDetector(mode, predictor)
    name = f"Veil {mode.title()} (English preview)"
    registry.register(detector.source, name, detector, Capability.DETECT, languages=("en",),
                      categories=set(detector.mapping.values()) | {"CREDIT_CARD"}, experimental=True)
    document = profile_template(DEFAULT_STEPS)
    document["name"] = name
    document["steps"][0]["component"] = "taxonomy-aware"
    document["steps"].insert(0, dict(component=detector.source, capability=str(Capability.DETECT)))
    return document


_BUSINESS_LABEL = re.compile(
    r"(?i)(?<![\w-])(?P<label>stock[ \t]+code|inventory[ \t]+sku|"
    r"public[ \t]+invoice[ \t]+reference|total[ \t]+rows[ \t]+processed|"
    r"rows[ \t]+processed|record[ \t]+count)[ \t]*[:=]?[ \t]*\Z"
)


def review_business_numbers(text, spans):
    """Preserve the original offsets and labels. Only change automatic eligibility."""
    result = []
    for span in spans:
        a, b = span["start"], span["end"]
        value, kind = text[a:b], span["entity_type"]
        label = _BUSINESS_LABEL.search(text[max(0, a - 96):a])
        eligible = False
        if (label and not span.get("requires_review") and span.get("source") != "custom phrase"
                and span.get("evidence") not in ("field", "validated")
                and (b == len(text) or text[b].isspace() or text[b] in ",;.")
                and not re.match(r"[.,][0-9]|[ \t]+[0-9]", text[b:])):
            cue = label["label"].lower()
            if cue.startswith(("stock", "inventory")):
                eligible = (kind in {"EMPLOYEE_ID", "ACCOUNT_NUMBER"}
                            and re.fullmatch(r"[A-Za-z]{2,8}-[0-9]{3,10}", value))
            elif cue.startswith("public"):
                eligible = (kind == "ACCOUNT_NUMBER" and re.fullmatch(r"[0-9]{8,18}", value)
                            and not luhn(value))
            else:
                eligible = kind in {"PHONE_NUMBER", "ACCOUNT_NUMBER"} and re.fullmatch(r"[1-9][0-9]{6,11}", value)
        result.append({**span, "requires_review": True} if eligible else span)
    return result


def detect_preview(engine, request):
    """Explicit post-selection step for the two disposable English profiles."""
    if request.get("action") != "detect":
        raise EngineError("Expected a detection request.")
    result = engine.dispatch(request)
    steps = {m["component"] for m in engine.last_run["metrics"] if m["model_calls"]}
    if not steps.intersection({"veil-fast-preview", "veil-accurate-preview"}):
        raise EngineError("Preview model did not run.", "incomplete")
    return {**result, "detections": review_business_numbers(request["text"], result["detections"])}
