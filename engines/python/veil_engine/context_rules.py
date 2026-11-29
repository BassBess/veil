"""Local, conservative suggestions for structured and indirect identifiers."""
import re
from veil_engine.detection_options import literal_matches

PATTERNS = {
    "POSTAL_CODE": [
        r"(?:zip(?:[ \t]+code)?|postal(?:[ \t]+code)?|postcode|code[ \t]+postal)[ \t]*[:=-]?[ \t]*([A-Z0-9][A-Z0-9 -]{2,9})(?=$|[.,;\n])",
        r"\b([A-Z]{1,2}\d[A-Z\d]?[ \t]+\d[A-Z]{2})\b",
    ],
    "STREET_ADDRESS": [
        r"(?:address|adresse|direcci[oó]n|عنوان)[ \t]*[:=][ \t]*([^\n;]{4,120})",
    ],
    "ID_NUMBER": [
        r"(?:passport|national[ \t]+id|patient[ \t]+id|employee[ \t]+id|medical[ \t]+record)[ \t]*(?:no\.?|number)?[ \t]*[:=#-]?[ \t]*([A-Z0-9][A-Z0-9-]{3,29})\b",
    ],
}


LABELS = {
    "en": {"POSTAL_CODE": r"zip(?:[ \t]+code)?|postal(?:[ \t]+code)?|postcode", "STREET_ADDRESS": "address", "ID_NUMBER": r"passport|national[ \t]+id|patient[ \t]+id|employee[ \t]+id|medical[ \t]+record"},
    "fr": {"POSTAL_CODE": r"code[ \t]+postal", "STREET_ADDRESS": "adresse", "ID_NUMBER": r"passeport|numéro[ \t]+de[ \t]+patient|identifiant[ \t]+patient|carte[ \t]+d'identité"},
    "es": {"POSTAL_CODE": r"código[ \t]+postal|codigo[ \t]+postal", "STREET_ADDRESS": "dirección|direccion", "ID_NUMBER": r"pasaporte|identificación|identificacion|id[ \t]+de[ \t]+paciente|dni|nie"},
    "ar": {"POSTAL_CODE": r"الرمز[ \t]+البريدي|رمز[ \t]+بريدي", "STREET_ADDRESS": "العنوان|عنوان", "ID_NUMBER": r"رقم[ \t]+جواز[ \t]+السفر|جواز[ \t]+السفر|رقم[ \t]+الهوية|رقم[ \t]+المريض"},
}
MONTHS = {
    "en": "january|february|march|april|may|june|july|august|september|october|november|december",
    "fr": "janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre",
    "es": "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre",
    "ar": "يناير|فبراير|مارس|أبريل|ابريل|مايو|يونيو|يوليو|أغسطس|سبتمبر|أكتوبر|نوفمبر|ديسمبر|كانون الثاني|شباط|آذار|نيسان|أيار|حزيران|تموز|آب|أيلول|تشرين الأول|تشرين الثاني|كانون الأول",
}
MONTH_WORD = {language: re.compile(pattern, re.I) for language, pattern in MONTHS.items()}
MONTH_CUE = {
    "en": re.compile(r"(?<!\w)month of[ \t]+$", re.I),
    "fr": re.compile(r"(?<!\w)mois[ \t]+(?:de[ \t]+|d['’])$", re.I),
    "es": re.compile(r"(?<!\w)mes de[ \t]+$", re.I),
    "ar": re.compile(r"(?<!\w)[وفب]?شهر[ \t]+$"),
}


def calendar_label(text, start, end, language):
    return (MONTH_WORD[language].fullmatch(text[start:end])
            and MONTH_CUE[language].search(text[max(0, start - 24):start]))


STREET_WORD = r"[^\W\d_]+(?:[-'’][^\W\d_]+)*"
STREETS = {
    "en": rf"\d{{1,6}}[ \t]+(?:{STREET_WORD}[ \t]+){{1,5}}(?:street|st|road|rd|avenue|ave|lane|ln|boulevard|blvd|drive|dr|court|ct)",
    "fr": rf"\d{{1,6}}(?:[ \t]+(?:bis|ter))?[ \t]+(?:rue|avenue|boulevard|allée|chemin|impasse)[ \t]+(?:{STREET_WORD}[ \t]+){{0,4}}{STREET_WORD}",
    "es": rf"(?:calle|avenida|paseo|plaza|camino)[ \t]+(?:{STREET_WORD}[ \t]+){{1,6}}\d{{1,6}}[a-z]?",
    "ar": r"(?:شارع|طريق|جادة)[ \t]+[\u0621-\u064a\u064b-\u065f]+(?:[ \t]+[\u0621-\u064a\u064b-\u065f]+){0,4}",
}
UNIT_NUMBER = r"(?:\d{1,5}[A-Z]?|[A-Z]\d{1,5}|[A-Z](?=[ \t]*[,;؛،\n.]|$))"
UNITS = {
    "en": rf"(?:apartment|apt\.?|unit|suite|flat|floor)[ \t]+[#]?[ \t]*{UNIT_NUMBER}",
    "fr": rf"(?:appartement|app\.?|étage|bâtiment)[ \t]+{UNIT_NUMBER}",
    "es": rf"(?:piso|apartamento|apto\.?|puerta|bloque)[ \t]+{UNIT_NUMBER}",
    "ar": rf"(?:(?:شقة|طابق)[ \t]+{UNIT_NUMBER}|(?:بناية|مبنى)[ \t]+[\u0621-\u065f]+(?:[ \t]+[\u0621-\u065f]+){{0,2}}(?=[ \t]*[,،؛;\n.]|$))",
}
STREET_PATTERNS = {
    language: re.compile(rf"(?<!\w)(?P<street>{street})(?!\w)(?P<units>"
                         rf"(?:[ \t]*[,،][ \t]*(?:{UNITS[language]})(?!\w)){{0,2}})", re.I)
    for language, street in STREETS.items()
}

# Explicit role and affiliation. The cue establishes a reviewable identifying
# description in the document, while actual uniqueness remains a human judgment.
SOLE_ROLE = re.compile(
    r"(?<!\w)(the (?:sole|only) (?:[a-z'-]+ ){0,3}"
    r"(?:surgeon|physician|nurse|engineer|director|resident|witness|officer|operator|employee)"
    r" (?:in|on|at|of|from) (?:the )?[a-z'-]+(?: [a-z'-]+){0,2})(?=[ \t]*[,.;!?\n]|$)",
    re.I | re.ASCII,
)


def street_spans(text, language):
    for match in STREET_PATTERNS[language].finditer(text):
        if match["units"] or language != "ar":
            yield match.start(), match.end(), "context" if match["units"] else None


def suggestions(text, enabled, rules, doc=None, language="en"):

    result = []

    def add(category, start, end, confidence, source="context rule", evidence=None):
        if category in enabled and start < end:
            result.append({"entity_type": category, "text": text[start:end],
                           "start": start, "end": end, "confidence": confidence, "source": source,
                           **({"evidence": evidence} if evidence else {})})

    patterns_by_category = {category: list(patterns) if language == "en" else [] for category, patterns in PATTERNS.items()}
    for category, label in LABELS[language].items():
        value = {"POSTAL_CODE": r"([\w][\w -]{1,11})", "STREET_ADDRESS": r"([^\n;؛]{4,120})", "ID_NUMBER": r"([\w][\w-]{3,29})"}[category]
        patterns_by_category[category].append(r"(?:" + label + r")[ \t]*[:=#-][ \t]*" + value + r"(?=$|[\s.,;؛])")
    if language in MONTHS:
        patterns_by_category["DATE_TIME"] = [r"(?<!\w)(\d{1,2}[ \t]+(?:de[ \t]+)?(?:" + MONTHS[language] + r")(?:[ \t]+(?:de[ \t]+)?\d{4})?)(?!\w)"]
    for category, patterns in patterns_by_category.items():
        if category in enabled:
            for pattern in patterns:
                for match in re.finditer(pattern, text, re.IGNORECASE):
                    start, end = match.span(1)
                    while end > start and text[end - 1].isspace():
                        end -= 1
                    if category in {"ID_NUMBER", "POSTAL_CODE"} and not any(char.isdigit() for char in text[start:end]):
                        continue
                    evidence = "context" if category == "DATE_TIME" else None
                    add(category, start, end, .7, evidence=evidence)

    if "STREET_ADDRESS" in enabled:
        for start, end, evidence in street_spans(text, language):
            add("STREET_ADDRESS", start, end, .8, evidence=evidence)

    if language == "en" and "INDIRECT_IDENTIFIER" in enabled:
        for match in SOLE_ROLE.finditer(text):
            add("INDIRECT_IDENTIFIER", *match.span(1), .6, source="explicit unique role")

    if doc is not None:
        if "ORGANIZATION" in enabled:
            for entity in doc.ents:
                if entity.label_ == "ORG":
                    add("ORGANIZATION", entity.start_char, entity.end_char, .75)
        if "INDIRECT_IDENTIFIER" in enabled and language == "en" and doc.has_annotation("DEP"):
            nationalities = [entity for entity in doc.ents if entity.label_ == "NORP"]
            for chunk in doc.noun_chunks:
                unique = any(token.lower_ in {"only", "sole", "unique"} for token in chunk)
                has_nationality = any(chunk.start_char <= entity.start_char
                                      and entity.end_char <= chunk.end_char for entity in nationalities)
                if chunk.root.pos_ == "NOUN" and (unique or has_nationality):
                    end = chunk.end_char
                    for child in chunk.root.children:
                        if child.dep_ == "prep":
                            end = max(end, child.right_edge.idx + len(child.right_edge))
                    add("INDIRECT_IDENTIFIER", chunk.start_char, end, .6)

    for rule in rules or []:
        category = rule.get("entity_type")
        phrase = rule.get("phrase", "")
        if category not in enabled or not isinstance(phrase, str) or not phrase.strip():
            continue
        # Literal phrases, never user-supplied regex or executable rules.
        for match in literal_matches(text, phrase):
            add(category, match.start(), match.end(), .95, "custom phrase")
    return result
