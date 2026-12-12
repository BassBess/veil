"""Matched replacement, subject-linking and bounded privacy-utility experiments."""
import argparse
from collections import Counter
from dataclasses import replace
from itertools import combinations
from pathlib import Path
import random
import re
from statistics import median
from time import perf_counter

from evaluation.phase7 import run_one, setup_profiles, write_report
from evaluation.realworld_metrics import prf
from evaluation.semantic_cohorts import choose, digest
from identity import Mention, apply, associate, normal, restore, synthesis
from prepare import ROOT
from veil_engine.components import algorithms
from veil_engine.local_only import offline
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions

FIXTURES = {
    "en": ("Kit Vale", "Kit", "Vale", "Mica Vale", "Vale", "K.V.", "Beacon Lab", "BL",
           "{full} checked in with {other} at {org}. {given} wrote to {email}, then signed {initials}. "
           "{family} submitted a second copy from {url}. {other_family} reviewed the copy for {short}. "
           "From {date1} to {date2}, the case officer was described as {role}. "
           "On a different team, {education} was listed. The stock code ZX-45232 stayed on the shelf.",
           "the lead archivist preserving rare cylinder recordings", "the only graduate from the weekend programme"),
    "fr": ("Lou Roche", "Lou", "Roche", "Noa Roche", "Roche", "L.R.", "Lab. Rivage", "LR",
           "{full} et {other} sont arrivé·es à {org}. {given} a écrit à {email} et signé {initials}. "
           "{family} a consulté {url}. {other_family} a répondu pour {short}. Du {date1} au {date2}, "
           "la personne était {role}. Dans une autre équipe, on a décrit {education}. Le code produit reste ZX-45232.",
           "la responsable des archives de rouleaux sonores", "la seule personne diplômée de la formation du samedi"),
    "es": ("Sol Roca", "Sol", "Roca", "Luz Roca", "Roca", "S.R.", "Centro Prado", "CP",
           "{full} se reunió con {other} en {org}. {given} escribió a {email} y firmó {initials}. "
           "{family} consultó {url}. {other_family} respondió en nombre de {short}. De {date1} a {date2} "
           "fue {role}. Se mencionó {education} en otro equipo. El código de inventario ZX-45232 quedó igual.",
           "la persona responsable del archivo de rodillos de audio", "la única graduada del curso sabatino"),
    "ar": ("ندى سالم", "ندى", "سالم", "ريم سالم", "سالم", "ن.س.", "مركز الأفق", "م أ",
           "اجتمعت {full} مع {other} في {org}. كتبت {given} إلى {email} ووقعت باسم {initials}. "
           "راجعت {family} صفحة {url}. وردت {other_family} باسم {short}. من {date1} إلى {date2} "
           "كان الوصف {role}. وورد {education} في فريق آخر. بقي رمز المخزون ZX-45232 كما هو.",
           "المسؤولة عن أرشيف التسجيلات النادرة", "الخريجة الوحيدة من دورة يوم السبت"),
}

FIELDS = {
    "full": ("PERSON", "full", "p"), "given": ("PERSON", "given", "p"),
    "family": ("PERSON", "family", "p"), "other": ("PERSON", "full", "q"),
    "other_family": ("PERSON", "family", "q"), "initials": ("PERSON", "initials", "p"),
    "org": ("ORGANIZATION", "full", "org"), "short": ("ORGANIZATION", "short", "org"),
    "email": ("EMAIL_ADDRESS", "", "p"), "url": ("URL", "domain", "org"),
    "date1": ("DATE_TIME", "", "p"), "date2": ("DATE_TIME", "", "p"),
    "role": ("INDIRECT_IDENTIFIER", "occupation", "p"), "education": ("INDIRECT_IDENTIFIER", "education", "q"),
}
MODES = {"typed": "strong", "v1-scope-proxy": "strong", "faker": "balanced", "graph": "balanced",
         "graph-constrained": "balanced", "context": "preserve"}
SEED = 7302026


def fixture_rows():
    for locale, values in FIXTURES.items():
        full, given, family, other, other_family, initials, org, short, template, role, edu = values
        for number in range(4):
            data = dict(full=full, given=given, family=family, other=other, other_family=other_family,
                        initials=initials, org=org, short=short, role=role, education=edu,
                        date1=f"{2020 + 4 * number}-02-29", date2=f"{2020 + 4 * number}-03-12",
                        url=f"https://unit-{number}.invalid", email=f"member{number}@unit-{number}.invalid")
            templates = (template, "🧪 PERSON_001. " + template,
                         template.replace("{other}", "{full}"),
                         template + " " + ("{short} • {initials}."))
            cursor = total = 0
            mentions = []
            parts = []
            for match in re.finditer(r"\{(\w+)\}", templates[number]):
                field = match[1]
                value = data[field]
                category, role, subject = FIELDS[field]
                if number == 2 and field == "full" and any(m.role == "full" and m.subject == "p" for m in mentions):
                    subject = "q"  # Two people recorded with the same spelling
                prefix = templates[number][cursor:match.start()]
                total += len(prefix)
                parts.extend((prefix, value))
                mentions.append(Mention(total, total + len(value), category, role, subject,
                                        "org" if field in {"org", "short", "email", "url"} else None))
                total += len(value)
                cursor = match.end()
            yield locale, "".join([*parts, templates[number][cursor:]]), mentions


def pair_metrics(gold, guessed):
    def pairs(groups):
        result = set()
        for group in set(groups.values()):
            result.update(combinations(sorted(i for i in groups if groups[i] == group), 2))
        return result
    a, b = pairs(gold), pairs(guessed)
    return len(a & b), len(b - a), len(a - b)


def append_counts(previous, added):
    return tuple(a + b for a, b in zip(previous, added, strict=True))


def tab_association(assets):
    import json
    source = assets / "tab-pinned/echr_test.json"
    all_rows = json.loads(source.read_bytes())
    selected = choose([(row["doc_id"], row) for row in all_rows], "tab-test", 64)
    totals = {name: (0, 0, 0) for name in ("singletons", "exact", "aliases", "conservative")}
    count = 0
    for row in selected:
        for annotator in row["annotations"].values():
            tagged = {(m["start_offset"], m["end_offset"]): str(m["entity_id"])
                      for m in annotator["entity_mentions"]
                      if m["entity_type"] == "PERSON" and m.get("entity_id") is not None}
            mentions = [Mention(a, b, "PERSON") for a, b in sorted(tagged)]
            gold = {i: tagged[(m.start, m.end)] for i, m in enumerate(mentions)}
            count += 1
            for name in totals:
                totals[name] = append_counts(totals[name],
                                             pair_metrics(gold, associate(row["text"], mentions, name)))
    return {"documents": len(selected), "annotated_views": count, "data_sha256": digest(source),
            "pairwise": {name: prf(values) for name, values in totals.items()}}


def replacement_metrics(source, mentions, replacements):
    result = Counter()
    protected, ledger = apply(source, mentions, replacements)
    result["round_trips"] = 1
    result["exact_restorations"] = int(restore(protected, ledger) == source)
    ordinary = sum(len(source[a:b]) for a, b in zip(
        [0, *[m.end for m in mentions]], [*[m.start for m in mentions], len(source)], strict=True))
    result["ordinary_source_characters"] = ordinary
    result["replaced_occurrences"] = len(mentions)
    result["equal_originals"] = sum(source[m.start:m.end].casefold() == v.casefold()
                                     for m, v in zip(mentions, replacements, strict=True))
    roles = {(m.subject, m.category, m.role): v
             for m, v in zip(mentions, replacements, strict=True) if m.subject is not None}
    emails = [(m, value) for m, value in zip(mentions, replacements, strict=True)
              if m.category == "EMAIL_ADDRESS"]
    domain = next((v.removeprefix("https://") for m, v in zip(mentions, replacements, strict=True)
                   if m.category == "URL"), None)
    for m, value in emails:
        name = roles.get((m.subject, "PERSON", "full"))
        if name:
            from identity import safe_slug
            slug = ".".join(safe_slug(name).split("-"))
            result["email_name_checks"] += 1
            result["email_name_coherent"] += int(bool(slug) and value.startswith(slug + "."))
        if domain:
            result["email_domain_checks"] += 1
            result["email_domain_coherent"] += int(value.endswith("@" + domain))
        result["safe_mail_format"] += int(bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.invalid", value)))
    for (subject, category, role), value in roles.items():
        name = roles.get((subject, "PERSON", "full"))
        if name and category == "PERSON" and role in {"given", "family", "initials"}:
            result["alias_checks"] += 1
            words = name.split()
            expected = {"given": words[0], "family": words[-1], "initials": f"{words[0][0]}.{words[-1][0]}."}
            result["alias_coherent"] += int(value.casefold() == expected[role].casefold())
    full = [(m.subject, v) for m, v in zip(mentions, replacements, strict=True)
            if m.category == "PERSON" and m.role == "full"]
    result["different_subject_checks"] += sum(a != b for (a, _), (b, _) in combinations(full, 2))
    result["different_subject_collisions"] += sum(a != b and x == y for (a, x), (b, y) in combinations(full, 2))
    for (a, x), (b, y) in combinations(zip(mentions, replacements, strict=True), 2):
        if a.category == b.category == "DATE_TIME" and a.subject == b.subject:
            result["interval_checks"] += 1
            from datetime import date
            try:
                delta_1 = date.fromisoformat(source[b.start:b.end]) - date.fromisoformat(source[a.start:a.end])
                delta_2 = date.fromisoformat(y) - date.fromisoformat(x)
                result["interval_preserved"] += int(delta_1 == delta_2)
            except ValueError:
                pass
    result["generalized_occurrences"] = sum(m.category == "INDIRECT_IDENTIFIER" and not v.startswith("INDIRECT_IDENTIFIER_")
                                             for m, v in zip(mentions, replacements, strict=True))
    return result, full


def matched_predictions(text, actual, found):
    gold = {(m.start, m.end, m.category): m for m in actual}
    valid = [x for x in found if not x.get("requires_review")]
    mentions = [Mention(x["start"], x["end"], x["entity_type"]) for x in valid]
    links = associate(text, mentions, "conservative")
    roots = {}
    for index, mention in enumerate(mentions):
        if index in links:
            name = normal(text[mention.start:mention.end])
            group = links[index]
            if len(name) > len(roots.get(group, ())):
                roots[group] = name
    predictions = []
    for index, mention in enumerate(mentions):
        group = links.get(index)
        if group is None:
            predictions.append(mention)
            continue
        value = normal(text[mention.start:mention.end])
        root = roots[group]
        role = "full" if value == root and len(root) > 1 else (
            "given" if value and root and value[0] == root[0] else
            "family" if value and root and value[-1] == root[-1] else "initials")
        predictions.append(replace(mention, subject=group, role=role))
    return predictions, sum((m.start, m.end, m.category) in gold for m in predictions)


def hitting(costs, groups, mandatory, method):
    remaining = [group for group in groups if not group & mandatory]
    if method == "direct-only":
        return mandatory
    if method == "all":
        return set(costs)
    if method == "greedy":
        chosen = set(mandatory)
        while remaining:
            candidates = set().union(*remaining)
            pick = min(candidates, key=lambda i: (costs[i] / sum(i in group for group in remaining), i))
            chosen.add(pick)
            remaining = [group for group in remaining if pick not in group]
        return chosen
    best = set(costs)
    def visit(chosen, uncovered, cost):
        nonlocal best, best_cost
        if cost >= best_cost:
            return
        if not uncovered:
            best, best_cost = set(chosen), cost
            return
        for i in sorted(uncovered[0], key=lambda i: (costs[i], i)):
            visit(chosen | {i}, [group for group in uncovered if i not in group], cost + costs[i])
    best_cost = sum(costs.values()) + 1
    visit(set(mandatory), remaining, sum(costs[i] for i in mandatory))
    return best


def risk(mentions):
    costs = {i: m.end - m.start for i, m in enumerate(mentions)}
    mandatory = {i for i, m in enumerate(mentions) if m.category in ("PERSON", "EMAIL_ADDRESS")}
    # Hypothetical pair constraints for linked remaining descriptors, not inferred population uniqueness.
    edges = [set((a, b)) for a, b in combinations(range(len(mentions)), 2)
             if a not in mandatory and b not in mandatory and mentions[a].subject == mentions[b].subject
             and mentions[a].category != mentions[b].category]
    return {method: Counter(selected_chars=sum(costs[i] for i in mask), selected=len(mask),
                            remaining_pairs=sum(not group & mask for group in edges), pairs=len(edges),
                            remaining_direct=len(mandatory - mask))
            for method in ("direct-only", "all", "greedy", "exact")
            for mask in [hitting(costs, edges, mandatory, method)]}


def pipeline(args):
    offline()
    rows = list(fixture_rows())
    data = {role: {mode: Counter() for mode in MODES} for role in ("gold", "predicted")}
    costs, latencies, identities = {}, {}, {}
    linked = {name: (0, 0, 0) for name in ("singletons", "exact", "aliases", "conservative", "confirmed-blocks")}
    match_count, gold_count, found_count, fail = 0, 0, 0, 0
    with Store(args.assets / "v1-catalog") as store, ModelSessions() as sessions:
        registry = algorithms()
        profiles, _ = setup_profiles(store, registry)
        for number, (locale, source, gold) in enumerate(rows):
            found, _, _, _, error = run_one({"text": source, "language": locale}, profiles["v1"],
                                             store, sessions, registry)
            fail += bool(error)
            predicted, matched = matched_predictions(source, gold, found)
            match_count += matched
            found_count += len(predicted)
            gold_count += len(gold)
            person = {i: m.subject for i, m in enumerate(gold) if m.category == "PERSON"}
            block = [(a, b) for a, b in combinations(person, 2) if person[a] != person[b]]
            for name in linked:
                guesses = associate(source, gold, "conservative" if name == "confirmed-blocks" else name,
                                    block if name == "confirmed-blocks" else ())
                linked[name] = append_counts(linked[name], pair_metrics(person, guesses))
            for role, mentions in (("gold", gold), ("predicted", predicted)):
                for mode, policy in MODES.items():
                    started = perf_counter()
                    values = synthesis(source, mentions, mode, locale, random.Random(SEED + number), policy)
                    result, full = replacement_metrics(source, mentions, values)
                    data[role][mode].update(result)
                    latencies.setdefault((role, mode), []).append((perf_counter() - started) * 1000)
                    past = identities.setdefault((role, mode), set())
                    current = {v for _, v in full}
                    data[role][mode]["cross_document_full_value_reuses"] += len(past & current)
                    past.update(current)
            for name, result in risk(gold).items():
                costs.setdefault(name, Counter()).update(result)
    for (role, mode), times in latencies.items():
        data[role][mode]["median_replacement_ms"] = median(times)
    return {"status": "evaluated", "docs": len(rows), "seed": SEED, "replacement": data,
            "v1_detection": {"failures": fail, "exact_typed": prf((match_count, found_count - match_count,
                                                                 gold_count - match_count))},
            "pairwise_fiction": {name: prf(values) for name, values in linked.items()},
            "pairwise_tab": tab_association(args.assets), "privacy_utility_proxy": costs,
            "fixture_sha256": __import__("hashlib").sha256(repr(FIXTURES).encode()).hexdigest()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, default=ROOT / "assets")
    parser.add_argument("--output", type=Path, default=ROOT / "results/identity-study.json")
    args = parser.parse_args()
    write_report(args.output, pipeline(args))
