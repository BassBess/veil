"""Validated, document-scoped detection controls. All offsets reference the source."""
import re
from bisect import bisect_left, bisect_right
import unicodedata

from veil_engine.catalog import canonical_entity
from veil_engine.structured import FIELD, FIELD_LABELS, normalize


def literal_matches(text, phrase):
    def word(char):
        return char.isalnum() or char == "_" or unicodedata.category(char).startswith("M")

    for match in re.finditer(re.escape(phrase.strip()), text, re.IGNORECASE):
        if (match.start() and word(text[match.start() - 1])
                or match.end() < len(text) and word(text[match.end()])):
            continue
        yield match


def validate_options(options, categories):
    options = dict(options or {})
    for name in ("session_rules", "ignored_phrases", "required_context"):
        rules = options.get(name, [])
        if not isinstance(rules, list) or len(rules) > 200:
            raise ValueError("Use at most 200 rules of each type.")
        cleaned = []
        for rule in rules:
            if (not isinstance(rule, dict) or canonical_entity(rule.get("entity_type")) not in categories
                    or not isinstance(rule.get("phrase"), str) or not rule["phrase"].strip()
                    or len(rule["phrase"].encode("utf-8")) > 500):
                raise ValueError("Rules need a valid category and a phrase of 1–500 UTF-8 bytes.")
            cleaned.append({**rule, "entity_type": canonical_entity(rule["entity_type"])})
        if name in options:
            options[name] = cleaned
    return options


def filter_candidates(text, candidates, options):
    from veil_engine.context_rules import calendar_label

    language = options.get("language", "en")
    labels = {
        "en": {"email", "mail", "phone", "telephone", "address", "passport", "date"},
        "fr": {"courriel", "email", "téléphone", "adresse", "passeport", "date"},
        "es": {"correo", "email", "teléfono", "dirección", "pasaporte", "fecha"},
        "ar": {"بريد", "البريد الإلكتروني", "الهاتف", "هاتف", "العنوان", "عنوان", "تاريخ"},
    }[language]
    exclusions = {}
    for rule in options.get("ignored_phrases", []):
        exclusions.setdefault(rule["entity_type"], set()).add(rule["phrase"].strip().casefold())
    contexts = {}
    for code, phrase in {(r["entity_type"], r["phrase"].strip()) for r in options.get("required_context", [])}:
        contexts.setdefault(code, []).extend((m.start(), m.end()) for m in literal_matches(text, phrase))
    for offsets in contexts.values():
        offsets.sort()

    def nearby(item):
        offsets = contexts.get(item["entity_type"], [])
        # Validated context phrases are at most 500 UTF-8 bytes long.
        lo = bisect_left(offsets, (item["start"] - 80 - 500,))
        hi = bisect_right(offsets, (item["end"] + 80, len(text)))
        for pos in range(lo, hi):
            start, end = offsets[pos]
            if end >= item["start"] - 80 and not re.search(
                    r"[\n.!?؟؛]", text[min(end, item["end"]):max(start, item["start"])]):
                return True
        return False

    required_categories = {rule["entity_type"] for rule in options.get("required_context", [])}
    label_offsets = {match.span(code) for match in FIELD.finditer(normalize(text))
                     if match["separator"] for code in FIELD_LABELS if match[code] is not None}
    accepted, suppressed = [], []
    for item in candidates:
        reason = None
        if (item.get("source") != "custom phrase"
                and item["entity_type"] in {"PERSON", "LOCATION", "ORGANIZATION"}
                and ((item["start"], item["end"]) in label_offsets or (
                    item["text"].strip().casefold() in labels
                    and re.match(r"[ \t]*[:：]", text[item["end"]:item["end"] + 32])))):
            reason = "Field label, not an identity"
        elif (item.get("source") != "custom phrase"
              and item["entity_type"] in {"PERSON", "GIVEN_NAME", "FAMILY_NAME", "LOCATION", "CITY", "COUNTRY"}
              and calendar_label(text, item["start"], item["end"], language)):
            reason = "Month named in calendar context"
        elif item["text"].strip().casefold() in exclusions.get(item["entity_type"], set()):
            reason = "Ignored phrase"
        elif item["entity_type"] in required_categories and not nearby(item):
            reason = "Required context not found nearby"
        if reason:
            suppressed.append({**item, "reason": reason})
        else:
            accepted.append(item)
    return accepted, suppressed
