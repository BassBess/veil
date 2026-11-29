"""Occurrence-specific adjudication of original, independently generated spans."""
from collections import Counter, defaultdict
from bisect import bisect_right
from dataclasses import dataclass
from enum import StrEnum
from math import isfinite
import re

from veil_engine.components import EngineError, ExactFusion, Request, Span
from veil_engine.reconciliation import HORIZONTAL, NAME_PARTS, NAME_TOKEN, evidence
from veil_engine.token_decoding import arabic_source_view

PEOPLE = NAME_PARTS | {"PERSON"}
PLACES = frozenset({"LOCATION", "CITY", "COUNTRY"})
SEMANTIC = PEOPLE | PLACES | {"ORGANIZATION"}
METHOD = "contextual-evidence/v1"
CONTEXT = 160

DIRECTION = {
    "en": r"\b(?:travel(?:led|ed|ling|ing)?|flew|depart(?:ed|ing)?|arrived|relocat(?:ed|ing))\s+(?:to|from|for|in)\s*$",
    "fr": r"\b(?:voyag(?:e|é|era)|part(?:i|ira)|arriv(?:é|era)|rend(?:u|ra))\s+(?:à|de|en|au)\s*$",
    "es": r"\b(?:viaj(?:ó|ará|ar)|part(?:ió|irá)|lleg(?:ó|ará))\s+(?:a|de|hacia|en)\s*$",
    "ar": r"(?:^|\s)(?:سافر|سافرت|انتقل|انتقلت|سينتقل|ستنتقل|وصل|وصلت)\s+(?:إلى|الى|من|في)\s*$",
}
TITLE = {
    "en": r"\b(?:dr|mr|mrs|ms|prof)\.?[ \t]+$",
    "fr": r"\b(?:m|mme|mlle|dr|pr)\.?[ \t]+$",
    "es": r"\b(?:sr|sra|dr|dra|prof)\.?[ \t]+$",
    "ar": r"(?:^|\s)(?:الدكتور|الدكتورة|السيد|السيدة|الأستاذ|الأستاذة)[ \t]+$",
}
ORG_FORM = re.compile(r"[ \t]+(?:LLC|LLP|Ltd\.|Inc\.|S\.A\.|S\.L\.|SARL)(?!\w)")
REASON_CODE = re.compile(r"[a-z][a-z_]{0,63}")
ROLE = re.compile(r"(?:^|\s)(?:شركة|جامعة|مؤسسة)[ \t]+")
AR_VERB = re.compile(r"(?:[وف])?(?:أوضح|أوضحت|أعلن|أعلنت|أكد|أكدت|قال|قالت)[ \t]+")
AR_COMPLEMENT = re.compile(r"[ \t]+(?:أن|إن)(?=\s)")
AR_LOCATIVE = re.compile(r"(?:^|\s)(?:عُقد|عقد|أقام|أقامت|مقيم|يقيم|العمل|وقع|التقى)\s*$")
BARE_AR_ORG = frozenset({"المؤسسة", "الشركة", "الجامعة"})
UNIT = re.compile(r"[0-9٠-٩۰-۹]+[ \t]+(?:[KMGTP]i?B|MHz|GHz|kWh)")
NAME_JOINERS = frozenset({"and", "et", "y", "e", "or", "ou", "o", "و", "أو"})


class Action(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"
    RECLASSIFY = "reclassify"
    REPAIR = "repair"
    ABSTAIN = "abstain"


# An ID binds an occurrence and hypothesis for the lifetime of one source request.
CandidateID = tuple[int, int, str]


def key(item: Span) -> CandidateID:
    return item["start"], item["end"], item["entity_type"]


def locked(item: Span) -> bool:
    return evidence(item) >= 4 or item.get("source") == "custom phrase"


@dataclass(frozen=True)
class Candidate:
    id: CandidateID
    span: Span
    alternatives: tuple[Span, ...]
    protected: bool


@dataclass(frozen=True)
class Decision:
    candidate_id: CandidateID
    action: Action
    reason: str
    category: str | None = None
    bounds: tuple[int, int] | None = None
    requires_review: bool = False
    method: str = METHOD
    raw_score: float | None = None


def context(request: Request, start: int, end: int) -> tuple[str, str]:
    # The split marks this precise occurrence. Keep a title's terminal period.
    before = request.text[max(0, start - CONTEXT):start]
    after = request.text[end:end + CONTEXT]
    return re.split(r"[\n!?؟؛;]", before)[-1], re.split(r"[\n!?؟؛;]", after)[0]


def candidates(spans: list[Span], text: str, language: str = "en") -> list[Candidate]:
    deduplicated = ExactFusion().fuse(spans)
    by_start, by_end = defaultdict(list), defaultdict(list)
    for item in deduplicated:
        by_start[item["start"]].append(item)
        by_end[item["end"]].append(item)
    starts = sorted(by_start)
    prepared = []
    for item in deduplicated:
        start, end, _ = identity = key(item)
        alternatives = by_start[start][:16] + by_end[end][:16]
        if item["entity_type"] == "GIVEN_NAME" or (language == "ar" and item["entity_type"] in PEOPLE):
            position = bisect_right(starts, end)
            alternatives.extend(next((by_start[other][:16] for other in starts[position:position + 4]
                                      if other - end <= 4 and not text[end:other].strip(HORIZONTAL)), []))
        nearby = {key(other): other for other in alternatives if key(other) != identity}
        prepared.append(Candidate(identity, item, tuple(nearby[k] for k in sorted(nearby)), locked(item)))
    return prepared


class EvidenceVerifier:
    def adjudicate(self, request: Request, candidates: list[Candidate]) -> list[Decision]:
        result = []
        for index, candidate in enumerate(candidates):
            if index % 64 == 0:
                request.checkpoint()
            result.append(self.decide(request, candidate))
        return result

    @staticmethod
    def decide(request: Request, candidate: Candidate) -> Decision:
        start, end, category = candidate.id
        value = candidate.span["text"]
        before, after = context(request, start, end)
        signals = set(candidate.span.get("provenance", ()))
        if candidate.protected:
            return Decision(candidate.id, Action.ACCEPT, "protected_anchor")
        if category not in SEMANTIC:
            return Decision(candidate.id, Action.ABSTAIN, "out_of_scope")
        if UNIT.fullmatch(value):
            return Decision(candidate.id, Action.REJECT, "technical_measurement")
        if re.search(DIRECTION[request.language], before, re.I) and NAME_TOKEN.fullmatch(value):
            if category in PLACES:
                return Decision(candidate.id, Action.ACCEPT, "directional_place")
            # A directional construction can describe a person or an institution.
            return Decision(candidate.id, Action.RECLASSIFY, "directional_place", category="LOCATION",
                            requires_review=True)
        if re.search(TITLE[request.language], before, re.I) and category in PEOPLE:
            return Decision(candidate.id, Action.ACCEPT, "person_title")
        if ORG_FORM.match(after) and category != "ORGANIZATION" and NAME_TOKEN.fullmatch(value):
            return Decision(candidate.id, Action.RECLASSIFY, "legal_form", category="ORGANIZATION",
                            requires_review=True)
        if category == "GIVEN_NAME" and "PERSON" in request.entities:
            complete = next((other for other in candidate.alternatives
                             if other["entity_type"] == "PERSON" and other["start"] == start
                             and other["end"] > end and other.get("provenance")
                             and set(other["provenance"]) - signals
                             and len(other["text"].split()) == 2
                             and all(NAME_TOKEN.fullmatch(word) and word.casefold() not in NAME_JOINERS
                                     and not re.search(TITLE[request.language], word + " ", re.I)
                                     for word in other["text"].split())), None)
            if complete is not None and any(other["entity_type"] == "GIVEN_NAME"
                                            and end < other["start"] <= end + 4
                                            and complete["end"] == other["end"]
                                            for other in candidate.alternatives):
                return Decision(candidate.id, Action.REPAIR, "independent_full_name", category="PERSON",
                                bounds=(start, complete["end"]))
        if request.language == "ar":
            if category == "ORGANIZATION" and value in BARE_AR_ORG:
                return Decision(candidate.id, Action.ABSTAIN, "generic_organization", requires_review=True)
            if (category == "ORGANIZATION" and value.endswith(".") and ROLE.match(value) and not value[-2].isspace()
                    and (end == len(request.text) or request.text[end].isspace())):
                final_word = value[:-1].split()[-1]
                if len(final_word) >= 3 and NAME_TOKEN.fullmatch(final_word):
                    return Decision(candidate.id, Action.REPAIR, "sentence_punctuation", bounds=(start, end - 1))
            if category in PEOPLE and len(value) < 24:
                unvocalized, _ = arabic_source_view(value)
                if AR_VERB.fullmatch(unvocalized + " ") and any(
                        other["entity_type"] == "PERSON" and end < other["start"] <= end + 4
                        and AR_COMPLEMENT.match(request.text[other["end"]:other["end"] + 24])
                        for other in candidate.alternatives):
                    return Decision(candidate.id, Action.REJECT, "reporting_verb")
            verb = AR_VERB.match(value) if category == "PERSON" else None
            if verb:
                trimmed = start + verb.end()
                # Require an independent boundary observation before dropping a prefix.
                if any(other["start"] == trimmed and other["end"] == end and other["entity_type"] in PEOPLE
                       for other in candidate.alternatives):
                    return Decision(candidate.id, Action.REPAIR, "reporting_verb", bounds=(trimmed, end))
            if category in PLACES and value.startswith(("ب", "ل")) and AR_LOCATIVE.search(before):
                if any(other["start"] == start + 1 and other["end"] == end and other["entity_type"] in PLACES
                       for other in candidate.alternatives):
                    return Decision(candidate.id, Action.REPAIR, "attached_locative", bounds=(start + 1, end))
            if category == "ORGANIZATION" and ROLE.match(value) and len(signals) >= 2:
                return Decision(candidate.id, Action.ACCEPT, "organization_form")
        if len(signals) >= 2 and not any(
                other["start"] == start and other["end"] == end and other["entity_type"] != category
                for other in candidate.alternatives):
            return Decision(candidate.id, Action.ACCEPT, "independent_agreement")
        return Decision(candidate.id, Action.ABSTAIN, "insufficient_evidence")


def apply_decisions(request, prepared, decisions, verify_policy):
    by_id = {decision.candidate_id: decision for decision in decisions}
    if len(by_id) != len(decisions) or by_id.keys() != {candidate.id for candidate in prepared}:
        raise EngineError("The contextual verifier returned incomplete or duplicate decisions.", "incomplete")
    effective, excluded, blocked, diagnostic = [], [], set(), Counter()
    for candidate in prepared:
        decision = by_id[candidate.id]
        item = candidate.span
        if (not isinstance(decision.action, Action) or not REASON_CODE.fullmatch(decision.reason) or
                (decision.raw_score is not None and not isfinite(decision.raw_score))):
            raise EngineError("The contextual verifier returned an invalid decision.")
        action = decision.action
        if candidate.protected and action not in {Action.ACCEPT, Action.ABSTAIN}:
            action = Action.ABSTAIN
        review = decision.requires_review and not candidate.protected
        if action in {Action.REPAIR, Action.RECLASSIFY}:
            start, end = decision.bounds if action == Action.REPAIR and decision.bounds is not None else (
                item["start"], item["end"])
            category = decision.category if action == Action.RECLASSIFY else decision.category or item["entity_type"]
            if category not in request.entities:
                action, review = Action.ABSTAIN, True
            elif (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(request.text)
                  or abs(start - item["start"]) > 48 or abs(end - item["end"]) > 48):
                raise EngineError("The contextual verifier returned an invalid repair.")
            else:
                replacement = {**item, "start": start, "end": end, "entity_type": category,
                               "text": request.text[start:end]}
                if verify_policy(replacement):
                    if key(replacement) != candidate.id:
                        blocked.add(candidate.id)
                    item = replacement
                else:
                    action, review = Action.ABSTAIN, True
        if action == Action.REJECT:
            blocked.add(candidate.id)
            excluded.append({**item, "reason": "Contextual evidence indicates ordinary text"})
        else:
            effective.append({**item, "requires_review": True} if review else item)
        diagnostic[action.value] += 1
    # A corrected hypothesis can also be independently observed. The correction
    # still needs the same confirmation if it is selected by fusion.
    review_ranges = {key(item) for item in effective if item.get("requires_review")}
    effective = [{**item, "requires_review": True} if key(item) in review_ranges and not locked(item)
                 else item for item in effective if key(item) not in blocked or locked(item)]
    return effective, excluded, blocked, diagnostic
