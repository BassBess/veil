"""Research-only suggestions. Nothing in this module runs during desktop inference."""
from collections import defaultdict
from itertools import combinations
import re
import unicodedata

from evaluation.realworld_metrics import intersect, union
from veil_engine.contextual import WORD
from veil_engine.token_decoding import arabic_source_view

HEADERS = {
    "en": {"employee id", "staff id"},
    "fr": {"matricule employé", "matricule salarié"},
    "es": {"id de empleado", "número de empleado"},
    "ar": {"رقم الموظف", "معرف الموظف"},
}
CODE = re.compile(r"[A-Z]{2}-[0-9]{5}", re.ASCII)
CELL = re.compile(r" *\| *")
VERBS = {
    "en": r"\s+(?:requested|then|later|explained|submitted|wrote)\b",
    "fr": r"\s+(?:a|avait|recevra|explique)\b",
    "es": r"\s+(?:dejó|habló|señaló|indicó)\b",
    "ar": r"\s+(?:إن|قال|ذكر|أوضح)\b",
}
LABEL = "INDIRECT_IDENTIFIER"
LOOSE_ROLES = {
    "en": r"the (?:sole|only) ",
    "fr": r"(?:la seule|le seul) ",
    "es": r"(?:la única|el único) ",
    "ar": r"ال\S+ الوحيد(?:ة)? ",
}


def span(text, start, end, category):
    return {"start": start, "end": end, "text": text[start:end], "entity_type": category,
            "requires_review": True}


def loose_roles(text, language):
    for match in re.finditer(r"(?<!\w)" + LOOSE_ROLES[language] + r"[^\n,.;،؛]{3,90}", text, re.I):
        end = match.start() + len(match.group().rstrip())
        yield span(text, match.start(), end, LABEL)


def cells(line):
    start = 0
    for sep in CELL.finditer(line):
        yield start, sep.start()
        start = sep.end()
    yield start, len(line)


def column_ids(text, language, *, imported):
    if not imported:
        return
    header = None
    offset = 0
    for line in text.split("\n"):
        positions = list(cells(line))
        known = [i for i, (left, right) in enumerate(positions)
                 if line[left:right].strip().casefold() in HEADERS[language]]
        if len(known) == 1 and len(positions) >= 2 and all(line[left:right].strip() for left, right in positions):
            header = (len(positions), known[0])
        elif header:
            count, column = header
            if len(positions) != count:
                header = None
            else:
                left, right = positions[column]
                if CODE.fullmatch(line[left:right]):
                    yield {"start": offset + left, "end": offset + right, "text": line[left:right],
                           "entity_type": "EMPLOYEE_ID", "requires_review": True}
                else:
                    header = None
        offset += len(line) + 1


def normalized(value):
    return arabic_source_view(unicodedata.normalize("NFKC", value).casefold())[0]


def memory(text, language, accepted, *, surnames=False):
    """Find exact mentions or a uniquely seeded surname beside a small verb set."""
    keys = defaultdict(list)
    for item in accepted:
        if item["entity_type"] != "PERSON" or item.get("requires_review"):
            continue
        words = WORD.findall(text[item["start"]:item["end"]])
        if 2 <= len(words) <= 4 and all(any(c.isalpha() for c in word) for word in words):
            key = tuple(map(normalized, words))
            keys[key].append(item["end"])
    if not keys:
        return
    families = defaultdict(list)
    for key in keys:
        families[key[-1]].append(key)
    tokens = list(WORD.finditer(text))
    values = [normalized(token.group()) for token in tokens]
    suffix = re.compile(VERBS[language], re.IGNORECASE)
    for i, token in enumerate(tokens):
        for size in range(2, 5):
            key = tuple(values[i:i + size])
            if len(key) != size or key not in keys:
                continue
            end = tokens[i + size - 1].end()
            if all(text[a.end():b.start()].isspace() and "\n" not in text[a.end():b.start()]
                   for a, b in zip(tokens[i:i + size], tokens[i + 1:i + size])):
                yield span(text, token.start(), end, "PERSON")
        family = families.get(values[i], ())
        if (surnames and len(family) == 1 and len(keys[family[0]]) == 1
                and token.start() >= keys[family[0]][0] and suffix.match(text, token.end())):
            yield span(text, token.start(), token.end(), "PERSON")


def alternatives(text, events, *, minimum, margin, joint=False):
    """Align by original scalar offsets, separately for each mapped category and model."""
    by_category = defaultdict(lambda: defaultdict(list))
    for component, stage, start, end, _, _, strongest, reason, *_, score, category, _source in events:
        if (stage != "token" or not component.startswith("model:") or reason != "native_O"
                or category is None or score is None or not 0 <= start < end <= len(text)
                or score < minimum or strongest - score > margin):
            continue
        if text[start:end].strip():
            by_category[category][component].append((start, end))
    for category, models in sorted(by_category.items()):
        aligned = list(map(union, models.values()))
        if joint:
            aligned = [list(intersect(left, right)) for left, right in combinations(aligned, 2)]
        for start, end in union([pair for group in aligned for pair in group]):
            while start < end and text[start].isspace():
                start += 1
            while start < end and text[end - 1].isspace():
                end -= 1
            if start < end and (not start or not (text[start].isalnum() and text[start - 1].isalnum())) and (
                    end == len(text) or not (text[end].isalnum() and text[end - 1].isalnum())):
                yield span(text, start, end, category)


def minimal_review(groups, costs):
    """Exact bounded hitting set for hypothetical, externally supplied risk groups."""
    if not groups or any(not group for group in groups):
        raise ValueError("Supply nonempty risk groups")
    nodes = sorted(set().union(*groups))
    if len(nodes) > 16 or any(costs[node] <= 0 for node in nodes):
        raise ValueError("Risk optimization requires positive costs and at most 16 attributes")
    candidates = (selected for size in range(1, len(nodes) + 1) for selected in combinations(nodes, size))
    return min((selected for selected in candidates if all(group.intersection(selected) for group in groups)),
               key=lambda selected: (sum(costs[node] for node in selected), len(selected), selected))
