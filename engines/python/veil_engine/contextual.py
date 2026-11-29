"""Candidate generation and compact, optional contextual classification."""
from itertools import chain
from pathlib import Path
import re
from unicodedata import category as unicode_category

from veil_engine.components import EngineError, OffsetVerifier
from veil_engine.linear import load_linear
from veil_engine.reconciliation import NAME_PARTS

CUE_LABELS = {
    "en": {"PERSON": r"(?:full |customer |patient |employee )?name",
           "ORGANIZATION": r"organi[sz]ation|employer|company",
           "LOCATION": r"location|place",
           "STREET_ADDRESS": r"(?:street |mailing )?address"},
    "fr": {"PERSON": r"nom(?: complet)?|(?:je m['’]appelle)",
           "ORGANIZATION": r"organisation|employeur|entreprise",
           "LOCATION": r"lieu|localité",
           "STREET_ADDRESS": r"adresse(?: postale)?"},
    "es": {"PERSON": r"nombre(?: completo)?|me llamo",
           "ORGANIZATION": r"organizaci[oó]n|empleador|empresa",
           "LOCATION": r"lugar|ubicaci[oó]n",
           "STREET_ADDRESS": r"direcci[oó]n(?: postal)?"},
    "ar": {"PERSON": r"الاسم(?: الكامل)?|اسم (?:المريض|الموظف)|اسمي",
           "ORGANIZATION": r"المؤسسة|الشركة|جهة العمل",
           "LOCATION": r"الموقع|المكان",
           "STREET_ADDRESS": r"العنوان(?: البريدي)?"},
}
CUES = {
    language: re.compile(r"(?<!\w)(?:" + "|".join(f"(?P<{code}>{pattern})" for code, pattern in labels.items())
                         + r")(?!\w)\)?(?:[ \t]*[:=][ \t]*|[ \t]+(?:is|was|est|était|es|era|هو|هي)[ \t]+"
                         + r")", re.I)
    for language, labels in CUE_LABELS.items()
}
NAME_DECLARATIONS = {
    "fr": re.compile(r"(?<!\w)je m['’]appelle[ \t]+", re.I),
    "es": re.compile(r"(?<!\w)me llamo[ \t]+", re.I),
    "ar": re.compile(r"(?<!\w)اسمي[ \t]+(?:هو[ \t]+)?"),
}
FIELD_END = re.compile(r"[,،;؛.!?؟\n\r⟦]|[ \t]+(?:and|et|y|but|pero)[ \t]+", re.I)
WORD = re.compile(r"[^\W_](?:[^\W_]|[\u0300-\u036f\u064b-\u065f\u0670]|[-'’](?=[^\W_]))*")
COMPLETABLE = NAME_PARTS | {"PERSON", "ORGANIZATION", "LOCATION", "CITY", "COUNTRY", "ID_NUMBER",
                           "PASSPORT", "NATIONAL_ID", "DRIVER_LICENSE", "EMPLOYEE_ID", "MEDICAL_ID"}
FEATURES = ("field", "token_repair", "length", "words", "letter_share", "digit_share", "arabic_share",
            "title_share", "punctuation_share", "identifier", "name_or_place", "organization",
            "street_address", "extends_left", "extends_right", "boundary")
ARTIFACT = Path(__file__).with_name("contextual-v1.json")
DIGEST = "6af574508d870afcebec006aa3060f678000d7a9951e9a01de0c15d48e16cbbb"


def word_char(char):
    return char.isalnum() or unicode_category(char).startswith("M")


def connected(text, index):
    char = text[index]
    return (word_char(char) or char in "-'’" and 0 < index < len(text) - 1
            and word_char(text[index - 1]) and word_char(text[index + 1]))


def expand_token(text, start, end):
    left, right = start, end
    while left and start - left < 24 and connected(text, left - 1):
        left -= 1
    while right < len(text) and right - end < 24 and connected(text, right):
        right += 1
    if left and connected(text, left - 1) or right < len(text) and connected(text, right):
        return start, end
    return left, right


class ContextualCandidates:
    def generate(self, request):
        text = request.text
        limit = request.candidate_limit
        regions = {}

        def add(start, end, hint, kind, **evidence):
            if hint not in request.entities or not 0 < end - start <= 128:
                return
            if (start, end) not in regions and len(regions) == limit:
                raise EngineError("Contextual candidate limit exceeded. Raise the profile limit or split the document.")
            regions.setdefault((start, end), {"start": start, "end": end, "hint": hint, "kind": kind, **evidence})

        cues = ((match.end(), match.lastgroup) for match in CUES[request.language].finditer(text))
        declaration = NAME_DECLARATIONS.get(request.language)
        if declaration:
            cues = chain(cues, ((match.end(), "PERSON") for match in declaration.finditer(text)))
        for index, (start, code) in enumerate(cues):
            if index % 64 == 0:
                request.checkpoint()
            window = text[start:start + 129]
            stop = FIELD_END.search(window)
            if not stop and len(window) > 128:
                continue
            value = window[:stop.start() if stop else len(window)].rstrip()
            words = list(WORD.finditer(value))
            if words and words[0].start() == 0 and words[-1].end() == len(value) and len(words) <= 8:
                add(start, start + len(value), code, "field")
        observations = sorted(request.observations, key=lambda span: (span["start"], span["end"], span["entity_type"]))
        for index, span in enumerate(observations):
            if index % 128 == 0:
                request.checkpoint()
            if span["entity_type"] not in COMPLETABLE or not span.get("provenance"):
                continue
            start, end = span["start"], span["end"]
            left, right = expand_token(text, start, end)
            if (left, right) != (start, end):
                add(left, right, span["entity_type"], "token", extends_left=left < start, extends_right=right > end)
        return list(regions.values())


def features(text, region):
    start, end = region["start"], region["end"]
    value = text[start:end]
    words = WORD.findall(value)
    code = region["hint"]
    return (float(region["kind"] == "field"), float(region["kind"] == "token"), min(len(value), 64) / 64,
            min(len(words), 8) / 8, sum(char.isalpha() for char in value) / len(value),
            sum(char.isdecimal() for char in value) / len(value),
            sum("\u0600" <= char <= "\u06ff" for char in value) / len(value),
            sum(word[0].isupper() for word in words) / max(1, len(words)),
            sum(unicode_category(char)[0] in "PS" for char in value) / len(value),
            float(code in COMPLETABLE and code not in NAME_PARTS | {"PERSON", "ORGANIZATION", "LOCATION", "CITY", "COUNTRY"}),
            float(code in NAME_PARTS | {"PERSON", "LOCATION", "CITY", "COUNTRY"}),
            float(code == "ORGANIZATION"), float(code == "STREET_ADDRESS"),
            float(region.get("extends_left", False)), float(region.get("extends_right", False)),
            float((start == 0 or not connected(text, start - 1)) and (end == len(text) or not connected(text, end))))


class ContextualLinear:
    def __init__(self, path=ARTIFACT, digest=None):
        self.path = path
        self.digest = DIGEST if digest is None else digest

    def ensure_available(self):
        return load_linear(self.path, self.digest, "contextual", FEATURES)

    def classify(self, request, regions):
        model = self.ensure_available()
        predictions = []
        for index, region in enumerate(regions):
            if index % 64 == 0:
                request.checkpoint()
            code = region.get("hint")
            if not region.get("kind") or code not in request.entities:
                continue
            start, end = region["start"], region["end"]
            value = request.text[start:end]
            confidence = model.score(features(request.text, region))
            if confidence >= model.threshold:
                predictions.append({"start": start, "end": end, "text": value, "entity_type": code,
                                    "source": "contextual classifier", "evidence": "context", "confidence": confidence})
        OffsetVerifier().verify(request, predictions)
        return predictions
