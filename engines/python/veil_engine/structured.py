"""Bounded, local structured recognizers with original code-point offsets."""
from bisect import bisect_left
from datetime import date, datetime, time
from ipaddress import ip_address
from urllib.parse import urlsplit
import re
import unicodedata

from veil_engine.catalog import PARENTS

OBFUSCATED_EMAIL_SOURCE = "obfuscated email"

PUNCTUATION = str.maketrans({
    "＠": "@", "．": ".", "。": ".", "：": ":", "＝": "=", "／": "/", "＋": "+",
    "（": "(", "）": ")", "－": "-", "‐": "-", "‑": "-", "–": "-", "−": "-",
    "［": "[", "］": "]",
    " ": " ", " ": " ", " ": " ",
})


def normalize(text):
    if text.isascii():
        return text
    return "".join(str(unicodedata.decimal(char)) if char.isdecimal()
                   else char.translate(PUNCTUATION) for char in text)


CARD = re.compile(r"(?<![\w+(-])[0-9](?:[ -]?[0-9]){12,18}(?![\w-]| [0-9])")
DOTTED = re.compile(r"(?<![\w:.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![\w:]|\.[0-9])")
IPV6 = re.compile(r"(?<![\w:.])[0-9a-f:.]{2,45}(?:%[a-z0-9_-]{1,32})?(?![\w:]|\.[0-9a-f])", re.I)
MAC = re.compile(
    r"(?<![\w:.\-])(?:[0-9a-f]{2}([:-])(?:[0-9a-f]{2}\1){4}[0-9a-f]{2}"
    r"|[0-9a-f]{4}(?:\.[0-9a-f]{4}){2})(?![\w:\-]|\.[0-9a-f])", re.I)
ISO_DATE = re.compile(
    r"(?<![\w.-])[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"(?:T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,9})?)?(?:Z|[+-][0-9]{2}:[0-9]{2})?)?"
    r"(?![\w-]|\.[0-9])", re.I)
LOCAL_DATE = re.compile(r"([0-9]{1,4})([./-])([0-9]{1,2})\2([0-9]{1,4})")
CLOCK = re.compile(r"[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?")
TECHNICAL_VALUES = re.compile(
    r"(?<!\w)(?:(?:v(?:ersion)?|versión|إصدار)(?:[ \t]+(?:du logiciel|del programa|البرنامج))?"
    r"[ \t]*(?:(?:is|est|es|هو)[ \t]+|[:=][ \t]*)?(v?[0-9]+(?:\.[0-9]+){1,4})(?!\w|\.[0-9])"
    r"|(?:colou?r|couleur|color|اللون)[ \t]*(?:(?:is|est|es|هو)[ \t]+|[:=][ \t]*)?"
    r"(#[0-9a-f]{3,8})(?!\w))", re.I,
)
ARITHMETIC = re.compile(
    r"(?<![\w.])[0-9]{1,16}(?:\.[0-9]{1,8})?"
    r"(?:[ \t]*(?:[+=×÷*/]|[ \t]-)[ \t]*[0-9]{1,16}(?:\.[0-9]{1,8})?){1,6}"
    r"(?!\w|\.[0-9])",
)
MEMORY_VALUE = re.compile(
    r"(?<![\w.])[0-9]{1,12}(?:[.,][0-9]{1,6})?[ \t]{0,4}"
    r"(?:[KMGT]iB|كيبيبايت|ميبيبايت|جيبيبايت|تيبيبايت)(?!\w)", re.I,
)
EMAIL = re.compile(
    r"(?<![\w.!#\x24%&'*+/=?^_\x60{|}~@-])[\w!#\x24%&'*+/=?^_\x60{|}~.-]{1,64}"
    r"@[^\W_](?:[^\W_]|[.-]){1,251}[^\W_](?![\w@-]|\.[\w.-])")
EMAIL_SPACE = r"[ \t]{0,8}"
EMAIL_AT = rf"(?:\[{EMAIL_SPACE}at{EMAIL_SPACE}\]|\({EMAIL_SPACE}at{EMAIL_SPACE}\))"
EMAIL_DOT = rf"{EMAIL_SPACE}(?:\[{EMAIL_SPACE}dot{EMAIL_SPACE}\]|\({EMAIL_SPACE}dot{EMAIL_SPACE}\)){EMAIL_SPACE}"
DOMAIN_LABEL = r"[^\W_](?:(?:[^\W_]|-){0,61}[^\W_])?"
OBFUSCATED_EMAIL = re.compile(
    rf"(?<![\w.!#\x24%&'*+/=?^_\x60{{|}}~@-])(?P<local>[\w!#\x24%&'*+/=?^_\x60{{|}}~.-]{{1,64}})"
    rf"(?:(?P<explicit_at>{EMAIL_SPACE}{EMAIL_AT}{EMAIL_SPACE})|@)"
    rf"(?P<host>{DOMAIN_LABEL}(?:(?:\.|{EMAIL_DOT}){DOMAIN_LABEL}){{1,6}})"
    rf"(?![\w@-]|{EMAIL_DOT}|[./][\w./])", re.I,
)
OBFUSCATED_DOT = re.compile(EMAIL_DOT, re.I)
URL = re.compile(r'(?<![\w@])(?:https?://|www\.)[^\s<>"“”]{1,2048}(?![^\s<>"“”])', re.I)
FIELD_LABELS = {
    "DATE_OF_BIRTH": r"dob|date[ \t]+of[ \t]+birth|date[ \t]+de[ \t]+naissance|fecha[ \t]+de[ \t]+nacimiento|تاريخ[ \t]+الميلاد",
    "TIME": r"time|heure|hora|الوقت",
    "PASSPORT": r"passport|passeport|pasaporte|(?:رقم[ \t]+)?جواز[ \t]+(?:السفر|سفر[يكه]?)",
    "DRIVER_LICENSE": r"driv(?:er'?s?|ing)[ \t]+licen[cs]e|permis[ \t]+de[ \t]+conduire|licencia[ \t]+de[ \t]+conducir|رخصة[ \t]+القيادة",
    "NATIONAL_ID": r"national[ \t]+(?:id|identification)|carte[ \t]+d['’]identité|dni|nie|رقم[ \t]+(?:الهوية|وطني)",
    "MEDICAL_ID": (r"patient[ \t]+id|numéro[ \t]+de[ \t]+(?:patient|dossier[ \t]+médical)|identifiant[ \t]+patient|"
                   r"id[ \t]+de[ \t]+paciente|número[ \t]+de[ \t]+historia[ \t]+clínica|"
                   r"[وف]?رقم[ \t]+(?:المريض|الملف[ \t]+الطبي)"),
    "MEDICAL_RECORD_NUMBER": r"medical[ \t]+record|mrn",
    "EMPLOYEE_ID": (r"employee[ \t]+(?:id|number)|staff[ \t]+(?:id|number)|matricule|"
                    r"(?:número|identificador)[ \t]+de[ \t]+emplead[oa]|(?:الرقم|رقم[يكه]?)[ \t]+الوظيفي"),
    "LICENSE_PLATE": r"licen[cs]e[ \t]+plate|number[ \t]+plate|matrícula|رقم[ \t]+اللوحة",
    "SSN": r"ssn|social[ \t]+security(?:[ \t]+number)?",
    "TAX_ID": r"tax[ \t]+id|nif|numéro[ \t]+fiscal|الرقم[ \t]+الضريبي",
    "PASSWORD": r"password|passwd|passphrase|mot[ \t]+de[ \t]+passe|contraseña|كلمة[ \t]+(?:المرور|السر)",
    "USERNAME": r"user[ _-]?name|nom[ \t]+d['’]utilisateur|nombre[ \t]+de[ \t]+usuario|اسم[ \t]+المستخدم",
    "PIN": (r"pin(?:[ \t]+code)?|c[oó]digo[ \t]+pin|code[ \t]+pin|"
            r"[وف]?(?:الرقم[ \t]+السري|رمز[ \t]+(?:الدخول[ \t]+)?السري|رقم[ \t]+التعريف[ \t]+الشخصي)"),
    "CREDIT_CARD_CVV": (r"cvv2?|cvc2?|card[ \t]+security[ \t]+code|cryptogramme(?:[ \t]+visuel)?|"
                        r"رمز[ \t]+التحقق[ \t]+من[ \t]+البطاقة"),
    "API_KEY": r"api[ _-]?key|clé[ \t]+api|clave[ \t]+api|مفتاح[ \t]+واجهة[ \t]+البرمجة",
    "SECRET": r"client[ _-]secret",
    "BANK_ACCOUNT": (r"bank[ \t]+account|(?:numéro[ \t]+de[ \t]+)?compte[ \t]+bancaire|"
                     r"(?:número[ \t]+de[ \t]+)?cuenta[ \t]+bancaria|"
                     r"[وف]?رقم[ \t]+(?:الحساب|حساب[يكه]?)[ \t]+(?:المصرفي|البنكي)"),
    "SWIFT_BIC": r"swift(?:[ /-]bic)?|bic",
    "ROUTING_NUMBER": r"(?:aba[ \t]+)?routing[ \t]+number|aba",
    "POSTAL_CODE": (r"zip(?:[ \t]+code)?|postal(?:[ \t]+code)?|postcode|code[ \t]+postal|"
                    r"c[oó]digo[ \t]+postal|[وف]?(?:الرمز[ \t]+البريدي|رمز[ \t]+بريدي)"),
}
FIELD_SUFFIX = (
    r"(?:[ \t]+(?:no\.?|number|n[°º]|de[ \t]+(?:démo(?:nstration)?|demostración|prueba)|"
    r"(?:ال)?تجريبي|الخاص(?:ة)?[ \t]+(?:بي|بنا|به|بها))){0,2}"
)
FIELD = re.compile(
    r"(?<!\w)(?:" + "|".join(f"(?P<{code}>{label})" for code, label in FIELD_LABELS.items())
    + r")(?!\w)" + FIELD_SUFFIX
    + r"(?:(?P<separator>[ \t]*[:=#][ \t]*)|(?P<copula>[ \t]+(?:is|est|es|هو|هي)[ \t]+)|[ \t]+)",
    re.IGNORECASE,
)
POSTAL = re.compile(
    r"(?:[A-Z]{1,2}[0-9][A-Z0-9]?[ \t]+[0-9][A-Z]{2}|[A-Z][0-9][A-Z][ \t]?[0-9][A-Z][0-9]|"
    r"(?:[A-Z]{1,2}-)?[0-9]{3,8}(?:-[0-9]{3,4})?)(?![\w-])", re.I,
)
GROUPED_ACCOUNT = re.compile(r"[0-9]{2,20}(?:[ -][0-9]{2,12}){1,5}(?![\w-]|[ \t]+[0-9])")
QUOTED_VALUE = (
    r"""“(?P<curly>[^”\r\n]{1,256})”|"(?P<double>[^"\r\n]{1,256})"|'(?P<single>[^'\r\n]{1,256})'"""
    + r"""|«(?P<guillemet>[^»\r\n]{1,256})»"""
)
BARE_VALUE_CHAR = r"""[^\s,;؛،"“”«»]"""
VALUE = re.compile(
    rf"""(?:{QUOTED_VALUE}|(?P<bare>(?:{BARE_VALUE_CHAR}|[,;؛،](?!\s|$|[\w -]{{1,32}}[:=])){{1,256}})(?=$|[\s,;؛،]))"""
)
NARRATIVE_VALUE = re.compile(
    rf"""(?:{QUOTED_VALUE}|(?P<bare>{BARE_VALUE_CHAR}{{1,256}})(?=$|[\s,;؛،]))"""
)
ARABIC_MARKS = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670]")
CREDENTIAL_LABELS = {
    "PASSWORD": r"password|passwd|passphrase|mot[ \t]+de[ \t]+passe|contraseña|[وف]?كلمة[ \t]+(?:المرور|السر)",
    "USERNAME": r"user[ _-]?name|nom[ \t]+d['’]utilisateur|nombre[ \t]+de[ \t]+usuario|mi[ \t]+usuario|[وف]?اسم[ \t]+المستخدم",
    "PIN": FIELD_LABELS["PIN"] + r"|[وف]?(?:رقم[ \t]+التعريف[ \t]+الشخصي|الرقم[ \t]+السري)",
    "API_KEY": r"api[ _-]?key|clé[ \t]+api|clave[ \t]+api|[وف]?مفتاح[ \t]+واجهة[ \t]+البرمجة",
}
CREDENTIAL_DECLARATION = re.compile(
    r"(?<!\w)(?:" + "|".join(f"(?P<{code}>{label})" for code, label in CREDENTIAL_LABELS.items())
    + r")(?!\w)(?:[ \t]+الخاص(?:ة)?[ \t]+(?:بي|بنا))?"
    + r"(?:[ \t]+(?P<copula>is|est|es|هي|هو|كانت|كان)[ \t]+(?:[:=][ \t]*)?|[ \t]*[:=#][ \t]*)",
    re.IGNORECASE,
)


def credential_bounds(normalized):
    """Recognize bounded declarations. Fold Arabic cue marks without touching values."""
    removed = []
    if ARABIC_MARKS.search(normalized):
        removed = [match.start() - index for index, match in enumerate(ARABIC_MARKS.finditer(normalized))]
    cues = ARABIC_MARKS.sub("", normalized) if removed else normalized
    previous_end = 0
    for match in CREDENTIAL_DECLARATION.finditer(cues):
        start = match.end() + bisect_left(removed, match.end())
        if start < previous_end:
            continue
        narrative = match["copula"] is not None
        value = (NARRATIVE_VALUE if narrative else VALUE).match(normalized, start)
        if value is None:
            continue
        code = next(code for code in CREDENTIAL_LABELS if match[code] is not None)
        start, end = value.span(value.lastgroup)
        if value.lastgroup == "bare":
            token = normalized[start:end]
            if token.startswith("'"):
                continue
            if narrative or code == "PIN":
                end -= len(token) - len(token.rstrip("."))
            token = normalized[start:end]
            if narrative and code != "PIN" and not plausible_bare_credential(token, code):
                continue
        if valid_field(code, normalized[start:end]):
            previous_end = value.end()
            yield code, start, end


def plausible_bare_credential(token, code):
    # Plain words after a verb may describe a password, rather than give its value.
    letters = any(char.isalpha() for char in token)
    digits = any(char.isdecimal() for char in token)
    symbols = any(unicodedata.category(char).startswith(("P", "S")) and char not in "-'’—"
                  for char in token.rstrip(".!?؟"))
    if code == "USERNAME":
        return len(token) >= 3 and letters and (digits or symbols)
    return (len(token) >= 5 and letters and (digits or symbols)
            or len(token) >= 8 and (token.isdecimal() or any(c.islower() for c in token)
                                    and any(c.isupper() for c in token[1:])))


def luhn(value):
    digits = [int(char) for char in value if char.isascii() and char.isdigit()]
    return 13 <= len(digits) <= 19 and len(set(digits)) > 1 and sum(
        digit if index % 2 == 0 else 2 * digit - (9 if digit > 4 else 0)
        for index, digit in enumerate(reversed(digits))
    ) % 10 == 0


def valid_field(code, value):
    if code == "DATE_OF_BIRTH":
        return bool((ISO_DATE.fullmatch(value) or LOCAL_DATE.fullmatch(value)) and not impossible_date(value))
    if code == "TIME":
        if not CLOCK.fullmatch(value):
            return False
        try:
            time(*map(int, value.split(":")))
            return True
        except ValueError:
            return False
    if code == "PIN":
        return re.fullmatch(r"[0-9]{4,8}", value) is not None
    if code == "CREDIT_CARD_CVV":
        return re.fullmatch(r"[0-9]{3,4}", value) is not None
    if code == "POSTAL_CODE":
        return POSTAL.fullmatch(value) is not None
    if code == "SWIFT_BIC":
        return re.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?", value, re.I | re.ASCII) is not None
    if code == "ROUTING_NUMBER":
        return (re.fullmatch(r"[0-9]{9}", value) is not None and value != "000000000"
                and sum(int(digit) * weight for digit, weight in zip(value, (3, 7, 1) * 3)) % 10 == 0)
    if code == "SSN":
        match = re.fullmatch(r"([0-9]{3})-?([0-9]{2})-?([0-9]{4})", value)
        return bool(match and 0 < int(match[1]) < 900 and int(match[1]) != 666
                    and int(match[2]) and int(match[3]))
    if code in PARENTS or code == "BANK_ACCOUNT":
        return (4 <= len(value) <= 48 and value[0].isalnum() and any(c.isdecimal() for c in value)
                and all(c.isalnum() or unicodedata.category(c).startswith("M") or c in " /.-" for c in value))
    if code in {"API_KEY", "SECRET"}:
        return len(value) >= 8 and any(char.isalnum() for char in value)
    return bool(value) and any(char.isalnum() for char in value)


def scan(text, normalized, email_valid):
    """Return positively identified spans and numeric shapes to exclude from phones."""
    spans, phone_exclusions = [], []

    def add(code, start, end, evidence="validated", source="structured rule"):
        spans.append({"entity_type": code, "start": start, "end": end, "text": text[start:end],
                      "source": source, "confidence": .99, "evidence": evidence})

    last_value_end = 0
    for match in FIELD.finditer(normalized):
        if match.start() < last_value_end:
            continue
        code = next(code for code in FIELD_LABELS if match[code] is not None)
        explicit = match["separator"] or match["copula"]
        if code in CREDENTIAL_LABELS and code != "PIN" and not match["separator"]:
            # Credential declarations apply their own narrative plausibility checks.
            continue
        if not explicit and code not in PARENTS and code not in {"PIN", "CREDIT_CARD_CVV"}:
            continue
        if code == "POSTAL_CODE":
            value = POSTAL.match(normalized, match.end())
            if value:
                add(code, *value.span(), "field")
                last_value_end = value.end()
            continue
        if code == "BANK_ACCOUNT":
            account = GROUPED_ACCOUNT.match(normalized, match.end())
            if account and valid_field(code, account[0]):
                add(code, *account.span(), "field")
                last_value_end = account.end()
                continue
        value = (VALUE if match["separator"] else NARRATIVE_VALUE).match(normalized, match.end())
        if value is None:
            continue
        group = value.lastgroup
        start, end = value.span(group)
        if group == "bare" and code not in {"PASSWORD", "API_KEY", "SECRET", "USERNAME"}:
            end -= len(normalized[start:end]) - len(normalized[start:end].rstrip("."))
        if valid_field(code, normalized[start:end]):
            add(code, start, end, "field")
            last_value_end = value.end()
    # Existing field assignments own their ranges. Extra declarations can add
    # a value but cannot reinterpret text within an already quoted field.
    fields = Exclusions((item["start"], item["end"]) for item in spans) if spans else None
    for code, start, end in credential_bounds(normalized):
        if fields is None or not fields.overlaps({"start": start, "end": end}):
            add(code, start, end, "field")
    for match in CARD.finditer(normalized):
        start, end = match.span()
        if start >= 2 and normalized[start - 1] == " " and normalized[start - 2].isdigit():
            continue
        value = match[0]
        if luhn(value):
            add("CREDIT_CARD", start, end)
        if " " not in value or "-" in value or len(value.split()) >= 4:
            phone_exclusions.append((start, end))
    for match in MAC.finditer(normalized):
        add("MAC_ADDRESS", *match.span())
    for match in DOTTED.finditer(normalized):
        phone_exclusions.append(match.span())
        try:
            ip_address(match[0])
        except ValueError:
            continue
        add("IP_ADDRESS", *match.span())
    for match in IPV6.finditer(normalized):
        if match[0].count(":") < 2:
            continue
        value = match[0].rstrip(".")
        try:
            ip_address(value)
        except ValueError:
            continue
        add("IP_ADDRESS", match.start(), match.start() + len(value))
    for match in ISO_DATE.finditer(normalized):
        if not impossible_date(match[0]):
            add("DATE_TIME", *match.span())
    obfuscated = []
    if "[" in normalized or "(" in normalized:
        for match in OBFUSCATED_EMAIL.finditer(normalized):
            local, raw_host = match["local"], match["host"]
            host = OBFUSCATED_DOT.sub(".", raw_host)
            if (not match["explicit_at"] and host == raw_host
                    or local.startswith(".") or local.endswith(".") or ".." in local
                    or len(host) > 253):
                continue
            start, end = match.span()
            if fields is not None and fields.overlaps({"start": start, "end": end}):
                continue
            if host.lower().endswith(".invalid") or email_valid(local + "@" + host):
                obfuscated.append((start, end))
                add("EMAIL_ADDRESS", start, end, source=OBFUSCATED_EMAIL_SOURCE)
    obfuscated_ranges = Exclusions(obfuscated)
    for match in EMAIL.finditer(normalized):
        if obfuscated and obfuscated_ranges.overlaps({"start": match.start(), "end": match.end()}):
            continue
        local, host = match[0].rsplit("@", 1)
        if (local.startswith(".") or local.endswith(".") or ".." in local
                or any(not part or part.startswith("-") or part.endswith("-") for part in host.split("."))):
            continue
        if email_valid(match[0]):
            add("EMAIL_ADDRESS", *match.span())
    for match in URL.finditer(normalized):
        value = match[0].rstrip(".,;!?؛،")
        for left, right in (("(", ")"), ("[", "]"), ("{", "}")):
            while value.endswith(right) and value.count(right) > value.count(left):
                value = value[:-1]
        try:
            parsed = urlsplit(value if "://" in value else "https://" + value)
            host = parsed.hostname
            if not host or parsed.port == 0:
                continue
            try:
                ip_address(host)
            except ValueError:
                if not email_valid(host):
                    continue
        except (ValueError, UnicodeError):
            continue
        add("URL", match.start(), match.start() + len(value))
    return spans, phone_exclusions


def non_identifier_ranges(normalized):
    """Identify numbers inside technical values, with punctuation left in the source."""
    other = Exclusions([
        *(match.span(match.lastindex) for match in TECHNICAL_VALUES.finditer(normalized)),
        # A lone slash can be a date. A lone plus can precede an international phone.
        *(match.span() for match in ARITHMETIC.finditer(normalized)
          if "=" in match[0] or "×" in match[0] or "÷" in match[0]),
    ])
    return other, Exclusions(match.span() for match in MEMORY_VALUE.finditer(normalized))


class Exclusions:
    """Query coverage of any overlapping half-open interval in logarithmic time."""
    def __init__(self, ranges):
        self.starts = []
        self.ends = []
        for start, end in sorted(ranges):
            self.starts.append(start)
            self.ends.append(max(end, self.ends[-1] if self.ends else end))

    def overlaps(self, item):
        index = bisect_left(self.starts, item["end"]) - 1
        return index >= 0 and self.ends[index] > item["start"]

    def contains(self, item):
        index = bisect_left(self.starts, item["start"] + 1) - 1
        return index >= 0 and self.ends[index] >= item["end"]


def impossible_date(value):
    if ISO_DATE.fullmatch(value):
        try:
            datetime.fromisoformat(value.upper())
            return False
        except ValueError:
            return True
    match = LOCAL_DATE.fullmatch(value)
    if not match:
        return False
    first, middle, last = match[1], int(match[3]), match[4]
    if len(first) == 4:
        interpretations = [(int(first), middle, int(last))]
    elif len(last) in (2, 4):
        year = int(last) if len(last) == 4 else 2000 + int(last)
        interpretations = [(year, middle, int(first)), (year, int(first), middle)]
    else:
        return True
    for fields in interpretations:
        try:
            date(*fields)
            return False
        except ValueError:
            continue
    return True


AGE_VALUE = re.compile(r"(?P<years>[0-9]{1,3})(?:[ 	]*[- ]?[ 	]*(?:years?[- ]old|yrs?\.?|ans|años|سنوات|سنة|عامًا|عاما))?", re.I)
AGE_BEFORE = re.compile(
    r"(?<!\w)(?:age[dt]?|[âa]g[ée]e?|edad|(?:tiene|cumplió)|(?:ال)?عمر[هها]*|بلغ)"
    r"[ 	]*(?:(?:is|of|de|est|es|هو|هي)[ 	]+)?[:=]?[ 	]*$", re.I,
)
AGE_AFTER = re.compile(r"^[ 	-]*(?:years?[- ]old|yrs?\b|ans\b|años\b|سنوات\b|سنة\b|عامًا\b|عاما\b)", re.I)
ACCOUNT_CUE = re.compile(r"(?<!\w)(?:account(?:[ 	]+(?:no\.?|number|id))?|(?:numéro[ 	]+de[ 	]+)?compte|"
                         r"(?:número[ 	]+de[ 	]+)?cuenta|رقم[ 	]+الحساب)[ 	]*[:=#]?[ 	]*$", re.I)
PLATE_CUE = re.compile(r"(?<!\w)(?:" + FIELD_LABELS["LICENSE_PLATE"] + r")[ 	]*[:=#]?[ 	]*$", re.I)
CLOCK_VALUE = re.compile(r"(?P<hour>[0-9]{1,2})(?:[:h][ 	]*(?P<minute>[0-9]{2})(?::(?P<second>[0-9]{2}))?)?"
                         r"(?:[ 	]*(?P<period>[ap]\.?m\.?|ص|م))?", re.I)
TABLE_NUMBER_RUN = re.compile(r"[0-9]{1,2}(?:[ 	]+[0-9]{1,2}){4,}")
PASSWORD_CUE = re.compile(r"(?<!\w)(?:" + FIELD_LABELS["PASSWORD"] + r")[ 	]*[:=][ 	]*$", re.I)


def whole_word_span(text, start, end):
    def word(char):
        return char.isalnum() or char == "_" or unicodedata.category(char).startswith("M")

    return not (start and word(text[start - 1]) and word(text[start])
                or end < len(text) and word(text[end - 1]) and word(text[end]))


def whole_person(text, item):
    return (item["entity_type"] != "PERSON" or item.get("source") in {None, "custom phrase"}
            or item.get("evidence") in {"validated", "field"}
            or whole_word_span(text, item["start"], item["end"]))


def plausible_clock(value):
    match = CLOCK_VALUE.fullmatch(value)
    if not match or not (match["minute"] or match["period"]):
        return False
    hour = int(match["hour"])
    return (0 <= hour < 24 and (not match["period"] or 1 <= hour <= 12)
            and int(match["minute"] or 0) < 60 and int(match["second"] or 0) < 60)


def agrees_with_structure(item, normalized=""):
    code = item["entity_type"]
    if item.get("source") == "custom phrase":
        return True
    value = normalize(item["text"]).strip()
    start, end = item["start"], item["end"]
    before = normalized[max(0, start - 64):start]
    after = normalized[end:end + 32]
    if code in {"AGE", "TIME", "DATE_OF_BIRTH", "POSTAL_CODE", "ACCOUNT_NUMBER",
                "LICENSE_PLATE", "PHONE_NUMBER", "PASSWORD", "SECRET", "URL"}:
        if normalized and not whole_word_span(normalized, start, end):
            return False
    if code == "AGE" and (match := AGE_VALUE.fullmatch(value)):
        return (int(match["years"]) <= 130 and
                (value != match["years"] or bool(AGE_BEFORE.search(before) or AGE_AFTER.match(after))))
    if code == "AGE" and any(char.isdecimal() for char in value):
        # Models may include the cue with the number.
        return any(int(match["years"]) <= 130 and AGE_BEFORE.search(value[:match.start()])
                   for match in AGE_VALUE.finditer(value))
    if code == "TIME":
        return plausible_clock(value)
    if code == "DATE_OF_BIRTH" and not any(char.isalpha() for char in value) and not (ISO_DATE.fullmatch(value) or LOCAL_DATE.fullmatch(value)):
        return False  # A bare year remains eligible as a date, when requested.
    if code == "POSTAL_CODE":
        return bool(POSTAL.fullmatch(value))
    if code == "ACCOUNT_NUMBER":
        return bool(ACCOUNT_CUE.search(before) and any(c.isdecimal() for c in value)
                    or value.isdecimal() and len(value) >= 3 or valid_field("BANK_ACCOUNT", value))
    if code == "LICENSE_PLATE":
        compact = re.sub(r"[ -]", "", value)
        return (compact.isalnum() and any(c.isdecimal() for c in compact) and
                (bool(PLATE_CUE.search(before)) or 4 <= len(compact) <= 12 and any(c.isalpha() for c in compact)))
    if code == "PHONE_NUMBER" and TABLE_NUMBER_RUN.fullmatch(value) and any(len(group) == 1 for group in value.split()):
        from veil_engine.phones import PHONE_CUE
        return bool(PHONE_CUE.search(before))
    if code == "PASSWORD" and len(value) < 4 and not any(char.isalpha() for char in value):
        return bool(PASSWORD_CUE.search(before))
    if code == "SECRET":
        return valid_field(code, value)
    if code == "EMAIL_ADDRESS":
        return bool(EMAIL.fullmatch(normalize(item["text"])))
    if code == "IP_ADDRESS":
        try:
            ip_address(normalize(item["text"]))
            return True
        except ValueError:
            return False
    if code == "MAC_ADDRESS":
        return bool(MAC.fullmatch(normalize(item["text"])))
    if code == "CREDIT_CARD":
        value = normalize(item["text"])
        return bool(CARD.fullmatch(value) and luhn(value))
    if code in {"PIN", "CREDIT_CARD_CVV", "ROUTING_NUMBER", "SWIFT_BIC"}:
        return valid_field(code, normalize(item["text"]))
    if code == "DATE_TIME":
        value = normalize(item["text"])
        return not impossible_date(value) and not (CARD.fullmatch(value) and "-" in value)
    return True
