"""Document-scoped subject association and exact, occurrence-based synthesis."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from hashlib import sha256
import re
import secrets
import unicodedata

from veil_engine.token_decoding import arabic_source_view

SYNTHETIC_NAMES = {
    "en": (("Rowan", "Drew", "Finley", "Ellis", "Avery", "Briar"),
           ("Wrenford", "Northwell", "Ashmere", "Westcote", "Sundale", "Falloway")),
    "fr": (("Camille", "Claude", "Dominique", "Sacha", "Malo", "Loïs"),
           ("Bellerive", "Desaulnes", "Montelac", "Valdor", "Lacroze", "Marival")),
    "es": (("Ariel", "Cruz", "Álex", "Reyes", "Paz", "Eli"),
           ("Ribalta", "Campomiel", "Valdebrisa", "Delmonte", "Vidaluz", "Albor")),
    "ar": (("نور", "هديل", "سلام", "سناء", "شفق", "جود"),
           ("اليماني", "السناني", "البيلسان", "النعماني", "الرواحي", "الوائلي")),
}
ORGANIZATIONS = {"en": ("Hazel Research", "River Observatory"), "fr": ("Atelier Azur", "Institut Boréal"),
                 "es": ("Instituto Alba", "Taller Viento"), "ar": ("معهد الندى", "مركز الربيع")}
GENERAL = {"en": {"occupation": "a specialist", "education": "a training programme"},
           "fr": {"occupation": "une personne spécialiste", "education": "une formation"},
           "es": {"occupation": "una persona especialista", "education": "una formación"},
           "ar": {"occupation": "أحد المختصين", "education": "برنامج تدريبي"}}
WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


@dataclass(frozen=True)
class Mention:
    start: int
    end: int
    category: str
    role: str = ""
    subject: str | None = None
    organization: str | None = None


@dataclass(frozen=True)
class LedgerEntry:
    start: int
    end: int
    original: str
    replacement: str


@dataclass(frozen=True)
class Identity:
    given: str
    family: str
    handle: str

    @property
    def full(self):
        return f"{self.given} {self.family}"

    @property
    def initials(self):
        return f"{self.given[0]}.{self.family[0]}."


def normal(value):
    value = unicodedata.normalize("NFKC", value).casefold()
    value, _ = arabic_source_view(value)
    return tuple(WORD.findall(value))


def compatible(left, right):
    if len(left) == 1:
        return left[0] in {right[0], right[-1]}
    return len(left) == 2 and all(len(part) == 1 for part in left) and left == (
        right[0][0], right[-1][0])


def associate(text, mentions, variant, cannot_link=()):
    """Link repeated names and uniquely supported aliases to a full-name anchor."""
    names = {i: normal(text[m.start:m.end]) for i, m in enumerate(mentions) if m.category == "PERSON"}
    forbidden = {frozenset(pair) for pair in cannot_link}
    groups = {i: {i} for i in names}
    exact = defaultdict(list)
    for i, name in names.items():
        if name:
            exact[name].append(i)
    for name, indices in exact.items():
        if variant == "singletons" or (variant == "conservative" and len(name) < 2):
            continue
        if any(frozenset({i, j}) in forbidden for i in indices for j in indices if i < j):
            continue
        for i in indices:
            groups[i] = set(indices)
    if variant in {"aliases", "conservative"}:
        anchors = {name: list({min(groups[i]) for i in indices})[0] for name, indices in exact.items()
                   if len(name) >= 2 and len({min(groups[i]) for i in indices}) == 1
                   and not all(len(word) == 1 for word in name)}
        for i, name in names.items():
            if not name or name in anchors:
                continue
            possible = [j for root, j in anchors.items() if compatible(name, root)
                        and all(frozenset({i, k}) not in forbidden for k in groups[j])]
            if len(possible) == 1 and (variant == "aliases" or abs(mentions[i].start - mentions[possible[0]].start) <= 450):
                j = possible[0]
                union = groups[j] | groups[i]
                if all(frozenset({a, b}) not in forbidden for a in union for b in union if a < b):
                    for k in union:
                        groups[k] = union
    return {i: str(min(groups[i])) for i in groups}


ARABIC_ASCII = str.maketrans({
    "ا": "a", "أ": "a", "إ": "i", "آ": "a", "ب": "b", "ت": "t", "ث": "th", "ج": "j",
    "ح": "h", "خ": "kh", "د": "d", "ذ": "dh", "ر": "r", "ز": "z", "س": "s", "ش": "sh",
    "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "a", "غ": "gh", "ف": "f", "ق": "q",
    "ك": "k", "ل": "l", "م": "m", "ن": "n", "ه": "h", "ة": "a", "و": "w", "ي": "y", "ى": "a",
})


def safe_slug(text):
    value = unicodedata.normalize("NFKD", text.translate(ARABIC_ASCII)).encode("ascii", errors="ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", value).strip("-")


def preserve_case(source, replacement):
    if source.isupper():
        return replacement.upper()
    if source.islower() and "@" not in replacement:
        return replacement.lower()
    return replacement


def shifted_date(value, delta):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value, re.ASCII):
        return None
    try:
        return (date.fromisoformat(value) + timedelta(days=delta)).isoformat()
    except (ValueError, OverflowError):
        return None


def apply(text, mentions, replacements):
    """Apply exact source occurrences and write an output-offset ledger."""
    cursor = length = 0
    result, ledger = [], []
    for m, replacement in sorted(zip(mentions, replacements, strict=True), key=lambda entry: entry[0].start):
        if (not cursor <= m.start < m.end <= len(text) or not replacement
                or any(unicodedata.category(c) == "Cc" for c in replacement)):
            raise ValueError("Invalid replacement plan")
        prefix = text[cursor:m.start]
        length += len(prefix)
        result.extend((prefix, replacement))
        ledger.append(LedgerEntry(length, length + len(replacement), text[m.start:m.end], replacement))
        length += len(replacement)
        cursor = m.end
    return "".join([*result, text[cursor:]]), ledger


def restore(output, ledger):
    cursor = 0
    pieces = []
    for entry in ledger:
        if (not cursor <= entry.start < entry.end <= len(output)
                or output[entry.start:entry.end] != entry.replacement):
            raise ValueError("Ledger and protected text disagree")
        pieces.extend((output[cursor:entry.start], entry.original))
        cursor = entry.end
    return "".join([*pieces, output[cursor:]])


def synthesis(source, mentions, mode, locale, rng=None, policy="balanced"):
    """Generate reversible proposals using confirmed or simulated subject links."""
    rng = secrets.SystemRandom() if rng is None else rng
    if locale not in SYNTHETIC_NAMES or policy not in {"preserve", "balanced", "strong"}:
        raise ValueError("Unknown synthesis locale or policy")
    draws = 1 if mode == "graph" else 24
    occupied = set()
    orig_fold = source.casefold()
    source_name_parts = set().union(*(set(normal(source[m.start:m.end])) for m in mentions
                                      if m.category == "PERSON"))
    identities = {}
    shared = {}
    orgs = {}
    used_dates = defaultdict(set)

    def usable(value):
        return bool(value) and value.casefold() not in occupied and value.casefold() not in orig_fold

    def marker(category, number):
        while True:
            value = f"{category}_{number:03}"
            if usable(value):
                return value
            number += 1

    def root_for(subject):
        if subject not in identities:
            first, last = SYNTHETIC_NAMES[locale]
            root = None
            for _ in range(draws):
                g, s = rng.choice(first), rng.choice(last)
                suffix = f"{rng.getrandbits(40):010x}"
                handle = f"{safe_slug(g)}.{safe_slug(s)}".strip(".") or "p"
                candidate = Identity(g, s, f"{handle}.{suffix}")
                aliases = [candidate.full, candidate.given, candidate.family, candidate.initials, candidate.handle]
                if all(map(usable, aliases)) and not source_name_parts.intersection(normal(candidate.full)):
                    root = candidate
                    occupied.update(x.casefold() for x in aliases)
                    break
            identities[subject] = root
        return identities[subject]

    def organization_for(key):
        if key not in orgs:
            label = rng.choice(ORGANIZATIONS[locale])
            label = f"{label} {rng.randrange(100, 1000)}"
            acronym = "".join(w[0].upper() for w in WORD.findall(label)) + label.split()[-1]
            domain = f"{safe_slug(label) or 'org'}-{rng.getrandbits(40):010x}.invalid"
            orgs[key] = label, acronym, domain
        return orgs[key]

    if mode == "faker":
        from faker import Faker
        fake = Faker({"en": "en_US", "fr": "fr_FR", "es": "es_ES", "ar": "ar_AA"}[locale])
        fake.seed_instance(rng.getrandbits(32))
    offsets = {}
    replacements = []
    for index, m in enumerate(mentions, 1):
        original = source[m.start:m.end]
        subject = m.subject if m.subject is not None else f"occurrence:{index}"
        key = (m.category, original.strip().casefold()) if mode == "v1-scope-proxy" else (
            m.category, subject, m.role, m.organization, original if m.category == "DATE_TIME" else "")
        if mode in {"v1-scope-proxy", "graph", "graph-constrained", "context"} and key in shared:
            replacements.append(shared[key])
            continue
        value = None
        if mode in {"graph", "graph-constrained", "context"} and policy != "strong":
            if m.category in {"ORGANIZATION", "URL"}:
                name, short, domain = organization_for(m.organization or subject)
                value = {"short": short, "domain": domain}.get(m.role, name)
                if m.category == "URL":
                    value = f"https://{domain}"
            elif m.category in {"PERSON", "EMAIL_ADDRESS", "USERNAME"}:
                identity = root_for(subject)
                if identity:
                    parts = {"given": identity.given, "family": identity.family, "initials": identity.initials,
                             "possessive": identity.full + "’s"}
                    value = parts.get(m.role, identity.full)
                    if m.category == "USERNAME":
                        value = identity.handle
                    if m.category == "EMAIL_ADDRESS":
                        domain = organization_for(m.organization)[2] if m.organization else "person.invalid"
                        value = f"{identity.handle}@{domain}"
            elif m.category == "DATE_TIME" and policy == "preserve":
                if subject not in offsets:
                    shifts = [days for days in range(-91, 92) if abs(days) >= 14]
                    originals = [source[item.start:item.end] for item in mentions
                                 if item.category == "DATE_TIME" and item.subject == m.subject]
                    valid = [d for d in shifts if all((new := shifted_date(o, d)) and usable(new)
                                                     for o in originals)]
                    offsets[subject] = rng.choice(valid) if valid else None
                if offsets[subject] is not None:
                    value = shifted_date(original, offsets[subject])
                    if value in used_dates[subject]:
                        value = None
                    if value:
                        used_dates[subject].add(value)
            elif mode == "context":
                value = GENERAL[locale].get(m.role)
        elif mode == "faker":
            if m.category == "PERSON":
                value = fake.name() if m.role not in {"given", "family"} else (
                    fake.first_name() if m.role == "given" else fake.last_name())
            elif m.category == "EMAIL_ADDRESS":
                value = f"{safe_slug(fake.user_name())}@person.invalid"
            elif m.category == "DATE_TIME":
                value = fake.date()
            elif m.category == "ORGANIZATION":
                value = fake.company()
        if value and mode == "context" and m.category == "PERSON":
            value = preserve_case(original, value)
        if value and (value.casefold() in orig_fold or len(value) > 256 or not value.strip()):
            value = None
        if value and (mode == "faker" or m.category not in {"PERSON", "INDIRECT_IDENTIFIER", "ORGANIZATION", "USERNAME"}):
            if value.casefold() in occupied:
                value = None
        if value is None:
            value = marker(m.category, index)
        occupied.add(value.casefold())
        shared[key] = value
        replacements.append(value)
    return replacements


def text_digest(text):
    return sha256(text.encode()).hexdigest()
