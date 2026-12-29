"""Conservative final review for the two built-in profiles, in source coordinates."""
from bisect import bisect_left
import re

from veil_engine.adjudication import locked
from veil_engine.detection_options import filter_candidates
from veil_engine.structured import Exclusions

_CUES = {
    "AGE": r"\b(?:age|aged|years? old|âge|ans|edad|años|العمر|سنة|عامًا)\b",
    "TIME": r"\b(?:[0-2]?\d[:h][0-5]\d|am|pm|heure|hora|الساعة)\b",
    "LICENSE_PLATE": r"\b(?:plate|registration|immatriculation|matr[ií]cula|لوحة)\b",
    "PASSWORD": r"\b(?:password|passphrase|passcode|mot de passe|contraseña|كلمة المرور)\b",
    "DATE_OF_BIRTH": r"\b(?:dob|born|birth|naissance|nacimiento|ميلاد|مواليد)\b",
}
_CUES = {k: re.compile(v, re.I) for k, v in _CUES.items()}

# Restrict expansions to bounded, single-line, explicitly cued phrases.
_WORD = r"[^\W\d_][\w’'-]{0,39}"
_ADDRESS = {"STREET_ADDRESS", "LOCATION", "ADDRESS", "HOUSE_NUMBER", "STREET", "UNIT_NUMBER"}
_PATTERNS = (
    ("PERSON", re.compile(r"\b((?:[A-Z]\. ){1,3}[A-Z][^\W\d_]{2,32})\b"), {"PERSON", "GIVEN_NAME", "FAMILY_NAME"}, True),
    ("ORGANIZATION", re.compile(r"\b((?:Collectif|Association|Fondation|Groupe) (?:de la |des |du |de )?[A-ZÀ-ÖØ-Þ][\w’'-]{1,38}(?: [A-ZÀ-ÖØ-Þ][\w’'-]{1,38}){0,4})\b"), {"ORGANIZATION"}, True),
    ("USERNAME", re.compile(r"(?i)\b(?:handle|username|pseudo|usuario|المستخدم)[ \t]*[:=]?[ \t]*(@[\w.-]{1,63}\w)(?![\w-])"), {"USERNAME", "PASSWORD", "SECRET", "PERSON", "GIVEN_NAME", "FAMILY_NAME"}, False),
    ("STREET_ADDRESS", re.compile(rf"(?i)\b(\d{{1,5}}(?: {{1,8}}(?:bis|ter|quater))? {{0,8}},? {{1,8}}(?:rue|impasse|avenue|allée|boulevard|chemin) +{_WORD}(?: +{_WORD}){{0,5}})(?=[,.;\n]|$)"), _ADDRESS, True),
    ("STREET_ADDRESS", re.compile(rf"(?i)\b((?:calle|avenida|paseo) +{_WORD}(?: +{_WORD}){{0,5}} +\d{{1,5}}(?:, *\d{{1,3}}[ºª°] *[a-z]?)?)(?=[,.;\n]|$)"), _ADDRESS, True),
    ("STREET_ADDRESS", re.compile(rf"\b((?:شارع|طريق) +{_WORD}(?: +{_WORD}){{0,4}} +\d{{1,5}} *[،,] *(?:الطابق|شقة|الشقة|الدور) +[\w-]{{1,24}})"), _ADDRESS, True),
    ("PERSON", re.compile(r"\b([A-Z][a-zA-Z'-]{1,30} +[23789][a-zA-Z]{3,30})\b"), {"PERSON", "GIVEN_NAME", "FAMILY_NAME", "AGE"}, True),
    ("INDIRECT_IDENTIFIER", re.compile(r"(?i)\b((?:la seule|le seul|the only|el único|la única) +(?:(?!(?:la seule|le seul|the only|el único|la única)\b)[^\d.,;!?\n\t]){3,60}? +(?:de cet|de cette|de ce|in this|at this|de esta|de este) +[^\d.,;!?\n\t]{2,65})(?=[.,;!?\n]|$)"), {"INDIRECT_IDENTIFIER"}, False),
)


def _uncertain(text, item):
    if locked(item):
        return False
    start, end = item["start"], item["end"]
    kind = item["entity_type"]
    if kind in {"PERSON", "GIVEN_NAME", "FAMILY_NAME"} and not any(c.isalpha() for c in item["text"]):
        return True
    if kind == "URL" and re.fullmatch(r"\w+\.[a-zA-Z]{2,10}", item["text"]):
        # The recognizer can take the prefix of a dotted function as a URL.
        if end < len(text) and (text[end].isalnum() or text[end] in "_("):
            return True
    if kind in {"POSTAL_CODE", "STREET_ADDRESS", "ACCOUNT_NUMBER"} and len(item["text"].strip()) <= 2:
        return True
    if kind in _CUES:
        context = text[max(0, start - 32):start].split("\n")[-1] + item["text"]
        context += text[end:end + 16].split("\n")[0]
        return not _CUES[kind].search(context)
    if kind == "PHONE_NUMBER" and re.fullmatch(r"\d{1,2}(?: +\d{1,2}){4,}", item["text"]):
        return True
    return (kind in {"PERSON", "GIVEN_NAME", "FAMILY_NAME"} and
            ((start and text[start - 1].isalnum()) or (end < len(text) and text[end].isalnum())))


def refine(request, selected, options, suppressed=()):
    text = request.text
    result = [{**item, "requires_review": True} if _uncertain(text, item) else item for item in selected]
    # Never infer across spreadsheet cells. Existing sheet hints keep priority.
    if request.structure is not None:
        return result
    excluded = Exclusions((h["start"], h["end"]) for h in suppressed)
    for kind, pattern, compatible, needs_support in _PATTERNS:
        if kind not in request.entities:
            continue
        request.checkpoint()
        ends = [item["end"] for item in result]
        proposals = []
        for match in pattern.finditer(text):
            start, end = match.span(1)
            if excluded.overlaps({"start": start, "end": end}):
                continue
            i = bisect_left(ends, start + 1)
            j = i
            while j < len(result) and result[j]["start"] < end:
                j += 1
            hits = result[i:j]
            if needs_support and not any(h["entity_type"] == kind or
                                         (kind == "PERSON" and h["entity_type"] == "GIVEN_NAME") for h in hits):
                continue
            if any(locked(h) or h["start"] < start or h["end"] > end or h["entity_type"] not in compatible
                   for h in hits):
                continue
            if len(hits) == 1 and (hits[0]["start"], hits[0]["end"], hits[0]["entity_type"]) == (start, end, kind):
                continue
            item = dict(entity_type=kind, start=start, end=end, text=text[start:end], source="context review",
                        evidence="context", confidence=0.5, requires_review=True)
            provenance = sorted({source for h in hits for source in h.get("provenance", [])})
            if provenance:
                item["provenance"] = provenance
            proposals.append((i, j, item))
        if proposals:
            accepted, _ = filter_candidates(text, [p[2] for p in proposals], options)
            allowed = {(h["start"], h["end"]) for h in accepted}
            previous, updated = 0, []
            for i, j, item in proposals:
                if (item["start"], item["end"]) in allowed:
                    updated.extend(result[previous:i])
                    updated.append(item)
                    previous = j
            result = updated + result[previous:]
    return result
