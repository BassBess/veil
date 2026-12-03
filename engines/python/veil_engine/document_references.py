"""Recognize bounded document references in a length-preserving source view."""
import re

from veil_engine.structured import Exclusions

REFERENCE_SOURCE = "document reference"
# A cue and value may wrap once at each boundary, never across a paragraph.
GAP = r"[ \t]{0,8}(?:\r?\n[ \t]{0,8})?"
BIDI = r"[\u061c\u200e\u200f\u2066-\u2069]"
MARKER = r"(?:nos?\.?|n\.?[°º]\.?|numbers?|numéros?|números?|#)"
ADMIN_CUES = {
    "en": rf"(?:documents?{GAP}(?:registered{GAP}under{GAP})?reference|"
          rf"contracts?{GAP}(?:reference|ref\.?|numbers?|nos?\.?)|administrative{GAP}reference)",
    "fr": rf"(?:documents?{GAP}(?:enregistrés?{GAP}sous{GAP})?(?:la{GAP})?référence|"
          rf"(?:référence|numéro){GAP}(?:du{GAP}|de{GAP})contrat|"
          rf"contrats?{GAP}(?:référence|réf\.?|numéros?|n\.?[°º])|référence{GAP}administrative)",
    "es": rf"(?:documentos?{GAP}(?:registrados?{GAP}con{GAP})?referencia|"
          rf"(?:referencia|número){GAP}(?:del{GAP}|de{GAP})contrato|"
          rf"contratos?{GAP}(?:referencia|números?|n\.?[°º]\.?)|referencia{GAP}administrativa)",
    "ar": rf"(?:المستند{GAP}المسجل{GAP}(?:تحت|برقم){GAP}(?:المرجع|مرجع)|"
          rf"(?:رقم|مرجع){GAP}(?:العقد|الوثيقة|المستند)|المرجع{GAP}الإداري)",
}
CUES = {
    "en": (r"(?:case|application|docket|file|claim|petition|appeal)(?:s)?"
           r"(?:[ \t]+(?:reference|ref\.?))?"),
    "fr": r"(?:affaires?|requêtes?|dossiers?|recours|demandes?)(?:[ \t]+réf(?:érence|\.)?)?",
    "es": r"(?:expedientes?|casos?|solicitudes?|recursos?|demandas?)(?:[ \t]+referencia)?",
    "ar": (r"(?:[وف]?(?:رقم|أرقام)[ \t]+(?:القضية|القضايا|الدعوى|الدعاوى|الطلب|الطلبات|الملف|الملفات|الطعن)"
           r"|(?:القضية|قضية|القضايا|الدعوى|الدعاوى|الطلب|الطلبات|الملف|الملفات|الطعن)"
           r"(?:[ \t]+(?:رقم|أرقام))?)"),
}
# At least three serial digits and a two- or four-digit suffix. Optional short
# series letters are part of the serial. Slash dates, versions and short
# fractions fall outside this shape even after an introduction.
SERIAL = r"(?:[A-Za-z]{1,4}-?)?[0-9]{3,9}"
SLASH = rf"{BIDI}{{0,2}}{GAP}{BIDI}{{0,2}}/{BIDI}{{0,2}}{GAP}{BIDI}{{0,2}}"
HYPHENATED = r"(?!(?:ISO|IEC|RFC|DIN|ANSI|IEEE)-)(?:[A-Z]{2,5}|[ء-ي]{2,5})-(?:19|20)[0-9]{2}-[0-9]{3,8}"
VALUE = re.compile(
    rf"(?:(?P<hyphen>{HYPHENATED})|{SERIAL}{SLASH}(?:[0-9]{{4}}|[0-9]{{2}}))"
    rf"(?![\w/@-]|[.:][\w./]|{SLASH}[0-9]|[ \t]{{0,8}}[+×÷*=]|[ \t]{{1,8}}-[ \t]{{0,8}}[0-9])"
)
# Arabic coordinates may attach و directly to the following number.
LIST_LINK = {lang: re.compile(
    rf"{GAP}(?:(?:[,،]{GAP})(?:(?:{word}){gap})?|(?:{word}){gap}){BIDI}{{0,2}}\Z",
    re.I,
) for lang, (word, gap) in {
    "en": ("and", r"[ \t\r\n]" + GAP),
    "fr": ("et", r"[ \t\r\n]" + GAP),
    "es": ("y", r"[ \t\r\n]" + GAP),
    "ar": ("و", GAP),
}.items()}
MAX_LIST_ITEMS = 16
INTRO = {
    lang: re.compile(rf"(?<!\w)(?:{cue}|{ADMIN_CUES[lang]})(?!\w|\Z)"
                     rf"{GAP}(?:\({GAP})?(?:{MARKER}{GAP})?(?:[:#]{GAP})?{BIDI}{{0,2}}\Z",
                     re.IGNORECASE)
    for lang, cue in CUES.items()
}
# A repeat in a separately labelled public citation or calculation stays out.
OTHER_CUE = re.compile(
    rf"(?<!\w)(?:articles?|art\.|artículos?|المادة|statutes?|lois?|ley(?:es)?|قانون"
    rf"|sections?|pages?|secciones?|sección|páginas?|chapters?|chapitres?|capítulos?|"
    rf"القسم|قسم|الصفحة|صفحة|الفصل|dates?|fechas?|تاريخ|standards?|normes?|normas?|iso|iec"
    rf"|ratios?|fractions?|fracciones?|proportion|نسبة|كسر"
    rf"|versi[oó]n(?:es|s)?|إصدار|coordinates?|coordonnées?|coordenadas?|إحداثيات"
    rf"|measurements?|mesures?|mediciones?|قياس|rfc|din|ansi|ieee)"
    rf"{GAP}(?:(?:of|de|del)[ \t]+)?(?:\({GAP})?(?:{MARKER}{GAP})?(?:[:=]{GAP})?{BIDI}{{0,2}}\Z",
    re.IGNORECASE,
)
KEY_SEPARATORS = re.compile(rf"{BIDI}|[ \t\r\n]")
MONTH = re.compile(r"(?:19|20)[0-9]{2}/(?:0[1-9]|1[0-2])")
TOKEN_PREFIX = re.compile(r"[\w./@\\-]\Z")
CALCULATION_PREFIX = re.compile(r"[0-9][ \t]{0,8}[+=×÷*][ \t]{0,8}\Z")


def reference_bounds(normalized, language, anchors, checkpoint):
    intro = INTRO[language]
    occupied = Exclusions((item["start"], item["end"]) for item in anchors)
    introductions, repeats = set(), []
    previous_end, members = 0, 0
    for index, match in enumerate(VALUE.finditer(normalized)):
        if index % 128 == 0:
            checkpoint()
        start, end = match.span()
        if occupied.overlaps({"start": start, "end": end}):
            continue
        before = normalized[max(0, start - 128):start]
        direct = intro.search(before)
        linked = (0 < members < MAX_LIST_ITEMS and start - previous_end <= 64
                  and LIST_LINK[language].fullmatch(normalized[previous_end:start]))
        if TOKEN_PREFIX.search(before) and (match["hyphen"] or not (direct or linked)):
            continue
        if OTHER_CUE.search(before) or CALCULATION_PREFIX.search(before):
            members = 0
            continue
        key = KEY_SEPARATORS.sub("", match[0])
        if direct or (linked and not MONTH.fullmatch(key)):
            previous_end, members = end, 1 if direct else members + 1
            if not MONTH.fullmatch(key):
                introductions.add(key)
            yield start, end
        else:
            members = 0
            repeats.append((key, start, end))
    for index, (key, start, end) in enumerate(repeats):
        if index % 128 == 0:
            checkpoint()
        if key in introductions:
            yield start, end
