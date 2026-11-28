"""Bounded phone matching with international dialing and document-language defaults."""
import re
from sys import maxsize

from phonenumbers import Leniency, PhoneNumberMatcher, is_valid_number

REGIONS = {
    "en": ("US", "GB", "AU", "IE", "NZ"),
    "fr": ("FR", "BE", "CH", "CA"),
    "es": ("ES", "MX", "AR", "CO", "CL", "PE"),
    "ar": ("LB", "EG", "SA", "AE", "MA", "JO"),
}
PHONE_CUE = re.compile(
    r"(?<!\w)(?:phone|tel(?:ephone)?|mobile|tél(?:éphone)?|portable|teléfono|móvil|celular|"
    r"هاتف(?:ي|ك)?|الهاتف|جوال(?:ي)?|الجوال|المحمول)[ \t.:=#-]*"
    r"(?:(?:number|numéro|número|is|est|es|هو|ما زال|still|toujours|le|sigue siendo)[ \t.:=#-]*){0,4}$",
    re.I,
)
PHONE_SHAPE = re.compile(
    r"[+0-9(][0-9() .\-]{4,38}[0-9)](?:[ \t]*(?:x|ext\.?|extension|#)[ \t]*[0-9]{1,8})?",
    re.I,
)


def has_phone_boundary(text, start, end):
    # Do not find a number inside a version or an alphanumeric identifier.
    left = text[start - 1] if start else ""
    right = text[end] if end < len(text) else ""
    return not (left.isalnum() or left in {"_", "+"} or right.isalnum() or right == "_"
                or start >= 2 and left in "-." and text[start - 2].isalnum()
                or end + 1 < len(text) and right in "-." and text[end + 1].isalnum())


def phone_shape(value):
    return (bool(PHONE_SHAPE.fullmatch(value)) and sum(char.isdecimal() for char in value) >= 7
            and not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){2,}", value))


def phone_spans(text, normalized, language, checkpoint):
    matches = {}
    for region in REGIONS[language]:
        checkpoint()
        # The document byte limit and cancellation budget bound this scan.
        # The library's rejection cap can otherwise end a dense scan early.
        for index, match in enumerate(PhoneNumberMatcher(normalized, region, Leniency.POSSIBLE, max_tries=maxsize)):
            if index % 128 == 0:
                checkpoint()
            start, end = match.start, match.end
            if (start, end) in matches or not has_phone_boundary(normalized, start, end):
                continue
            value = normalized[start:end]
            if not phone_shape(value):
                continue
            explicit = value.startswith(("+", "00"))
            contextual = bool(PHONE_CUE.search(normalized[max(0, start - 64):start]))
            valid = is_valid_number(match.number)
            if not (valid or explicit or contextual):
                continue
            evidence = "validated" if explicit and valid else "context" if explicit or contextual else None
            matches[start, end] = {"start": start, "end": end, "text": text[start:end],
                                   "entity_type": "PHONE_NUMBER", "source": "phone recognizer",
                                   "confidence": .95 if valid else .75, **({"evidence": evidence} if evidence else {})}
    return list(matches.values())
