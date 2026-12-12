"""Contracts for trusted components. Offsets are Python Unicode character indices."""
from bisect import bisect_left
from dataclasses import dataclass, field
from enum import StrEnum
from math import isfinite
import re
from typing import Callable, NotRequired, Protocol, TypedDict


class Capability(StrEnum):
    DETECT = "span_detection"
    GENERATE = "candidate_generation"
    CLASSIFY = "contextual_classification"
    ADJUDICATE = "candidate_adjudication"
    FUSE = "detection_fusion"
    RANK = "entity_ranking"
    MAP = "entity_mapping"
    ROUTE = "adaptive_routing"
    VERIFY = "privacy_verification"


class Region(TypedDict):
    start: int
    end: int


class Span(Region):
    entity_type: str
    text: str
    confidence: float
    source: NotRequired[str]
    reason: NotRequired[str]
    evidence: NotRequired[str]
    provenance: NotRequired[list[str]]
    native_labels: NotRequired[list[str]]
    fusion_score: NotRequired[float]
    requires_review: NotRequired[bool]
    suggested_entity_type: NotRequired[str]


@dataclass(frozen=True)
class Request:
    text: str
    language: str
    entities: frozenset[str]
    rules: list[dict]
    checkpoint: Callable[[], None] = field(repr=False)
    infer: Callable = field(repr=False)
    observations: tuple[Span, ...] = field(default=(), repr=False)
    candidate_limit: int = 1024
    check_worker_memory: Callable[[int], None] | None = field(default=None, repr=False)
    structure: dict | None = field(default=None, repr=False)


class SpanDetector(Protocol):
    def detect(self, request: Request) -> list[Span]: ...


class CandidateGenerator(Protocol):
    def generate(self, request: Request) -> list[Region]: ...


class ContextualClassifier(Protocol):
    def classify(self, request: Request, regions: list[Region]) -> list[Span]: ...


class DetectionFusion(Protocol):
    def fuse(self, spans: list[Span]) -> list[Span]: ...


class EntityRanker(Protocol):
    def rank(self, spans: list[Span]) -> list[Span]: ...


class EntityMapper(Protocol):
    def map_entity(self, entity: Span, source: str) -> str: ...


class InferenceRouter(Protocol):
    def route(self, step: "Step") -> bool: ...


class PrivacyVerifier(Protocol):
    def verify(self, request: Request, spans: list[Span]) -> None: ...


METHODS = {
    Capability.DETECT: "detect", Capability.GENERATE: "generate",
    Capability.CLASSIFY: "classify", Capability.ADJUDICATE: "adjudicate", Capability.FUSE: "fuse",
    Capability.RANK: "rank", Capability.MAP: "map_entity",
    Capability.ROUTE: "route", Capability.VERIFY: "verify",
}


class EngineError(ValueError):
    """A controlled message suitable for display without document content."""

    def __init__(self, message, code="failed"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Step:
    component: str
    capability: Capability
    max_candidates: int | None = None


@dataclass(frozen=True)
class Component:
    id: str
    name: str
    handlers: dict[Capability, Callable]
    mandatory: bool = False
    languages: frozenset[str] | None = None
    description: str = ""
    experimental: bool = False
    ensure_available: Callable | None = field(default=None, repr=False)
    categories: frozenset[str] | None = None
    append_only: bool = False

    def describe(self):
        return {"id": self.id, "name": self.name, "capabilities": list(self.handlers),
                "mandatory": self.mandatory, "languages": sorted(self.languages) if self.languages else None,
                "description": self.description, "experimental": self.experimental}


class Registry:
    def __init__(self):
        self.components: dict[str, Component] = {}

    def copy(self):
        registry = Registry()
        registry.components.update(self.components)
        return registry

    def register(self, component_id: str, name: str, implementation: object,
                 *capabilities: Capability, mandatory=False, languages=None, description="", experimental=False,
                 categories=None, append_only=False):
        if component_id in self.components or not capabilities:
            raise EngineError("Duplicate component or missing capabilities.")
        if append_only and capabilities != (Capability.DETECT,):
            raise EngineError("An additive detector can only provide span detection.")
        handlers = {capability: getattr(implementation, METHODS[capability], None)
                    for capability in capabilities}
        if not all(map(callable, handlers.values())):
            raise EngineError("Component does not implement its declared capabilities.")
        self.components[component_id] = Component(component_id, name, handlers, mandatory,
                                                  frozenset(languages) if languages else None,
                                                  description, experimental,
                                                  getattr(implementation, "ensure_available", None),
                                                  frozenset(categories) if categories else None, append_only)

    def resolve(self, step: Step):
        component = self.components.get(step.component)
        if component is None or step.capability not in component.handlers:
            raise EngineError("A profile component is missing or cannot perform the selected task.")
        return component.handlers[step.capability]


class ExactFusion:
    def fuse(self, spans):
        groups = {}
        for item in spans:
            key = (item["entity_type"], item["start"], item["end"])
            groups.setdefault(key, []).append(item)
        result = []
        for key in sorted(groups, key=lambda key: (key[1], key[2], key[0])):
            group = groups[key]
            strongest = max(group, key=lambda item: (signal_priority(item), tuple(item.get("provenance", ()))))
            support = sorted({model for item in group for model in item.get("provenance", ())})
            if len(group) > 1 and support:
                labels = sorted({label for item in group for label in item.get("native_labels", ())})
                strongest = {**strongest, "provenance": support}
                if labels:
                    strongest["native_labels"] = labels
            result.append(strongest)
        return result


EVIDENCE_PRIORITY = {"field": 4, "validated": 5, "context": 3,
                     "combined name": 1, "structured boundary": 1}


def signal_priority(item):
    # Neural scores have already been thresholded by their adapter. Compare
    # independent support across models, leaving raw softmax for inspection.
    models = item.get("provenance", ())
    evidence = 6 if item.get("source") == "custom phrase" else EVIDENCE_PRIORITY.get(item.get("evidence"), 0)
    # A structural check or a declared field is stronger than model consensus.
    # Below those signals, exact independent support precedes weak heuristics.
    return (evidence if evidence >= 4 else 0, len(models) >= 2, min(evidence, 3), len(models),
            item["confidence"] if not models else 0)


class VeilRanking:
    def rank(self, spans):
        ranked = sorted(spans, key=lambda item: (
            signal_priority(item)[:-1],
            item["entity_type"] in {"STREET_ADDRESS", "POSTAL_CODE", "INDIRECT_IDENTIFIER"},
            signal_priority(item)[-1], item["end"] - item["start"], -item["start"], item["entity_type"],
        ), reverse=True)
        return rank_exact_conflicts(ranked)


class ConfidenceRanking:
    def rank(self, spans):
        ranked = sorted(spans, key=lambda item: (
            signal_priority(item), item["end"] - item["start"], -item["start"], item["entity_type"],
        ), reverse=True)
        return rank_exact_conflicts(ranked)


def rank_exact_conflicts(ranked):
    """Use learned evidence only within equally grounded, identical source ranges."""
    groups = {}
    for index, item in enumerate(ranked):
        if "fusion_score" not in item:
            continue
        key = item["start"], item["end"], signal_priority(item)[:-1]
        first, best = groups.get(key, (index, index))
        if item["fusion_score"] > ranked[best]["fusion_score"]:
            best = index
        groups[key] = first, best
    for first, best in groups.values():
        ranked[first], ranked[best] = ranked[best], ranked[first]
    return ranked



def select_nonoverlapping(ranked, reserved=()):
    # Callers can reserve already-selected disjoint ranges.
    if reserved:
        starts = [span["start"] for span in reserved]
        remaining = []
        for candidate in ranked:
            position = bisect_left(starts, candidate["end"])
            if not position or reserved[position - 1]["end"] <= candidate["start"]:
                remaining.append(candidate)
        return sorted([*reserved, *select_nonoverlapping(remaining)], key=lambda item: item["start"])

    # A prefix maximum of selected interval ends answers overlap queries.
    # The Fenwick tree keeps even adversarially ordered, dense spans O(n log n).
    offsets = sorted({item["start"] for item in ranked})
    maximum = [0] * (len(offsets) + 1)
    selected = []
    for candidate in ranked:
        index = bisect_left(offsets, candidate["end"])
        while index and maximum[index] <= candidate["start"]:
            index -= index & -index
        if index:
            continue
        selected.append(candidate)
        index = bisect_left(offsets, candidate["start"]) + 1
        while index < len(maximum):
            maximum[index] = max(maximum[index], candidate["end"])
            index += index & -index
    return sorted(selected, key=lambda item: item["start"])



class StaticRouter:
    def route(self, step):
        return True


class OffsetVerifier:
    def verify(self, request, spans):
        for span in spans:
            start, end = span["start"], span["end"]
            if (type(start) is not int or type(end) is not int
                    or not 0 <= start < end <= len(request.text)
                    or span["entity_type"] not in request.entities
                    or not isfinite(span["confidence"]) or not 0 <= span["confidence"] <= 1
                    or span["text"] != request.text[start:end]):
                raise EngineError("A component returned an invalid sensitivity span.")


class CapitalizedPhrases:
    _pattern = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*")

    def generate(self, request):
        regions = []
        first = last = None
        count = 0
        for match in self._pattern.finditer(request.text):
            joins = (last is not None and match.start() - last <= 3
                     and request.text[last:match.start()].strip(" \t") == "")
            if count and (not joins or count == 4 or not match[0][0].isupper()):
                if count >= 2:
                    regions.append({"start": first, "end": last})
                count = 0
            if match[0][0].isupper():
                if not count:
                    first = match.start()
                last = match.end()
                count += 1
        if count >= 2:
            regions.append({"start": first, "end": last})
        if len(regions) > 4096:
            raise EngineError("Too many contextual candidates. Split the document into smaller files.")
        return regions


def algorithms():
    from veil_engine.spreadsheet_ids import COMPONENT, SpreadsheetStaffIds
    registry = Registry()
    from veil_engine.affiliated_roles import AffiliatedRoles
    from veil_engine.contextual import ContextualCandidates, ContextualLinear
    from veil_engine.learned_fusion import LearnedFusion
    from veil_engine.reconciliation import TaxonomyFusion
    from veil_engine.traditional_ner import TRADITIONAL_NER, TraditionalNER
    from veil_engine.adjudication import EvidenceVerifier, SEMANTIC

    registry.register(TRADITIONAL_NER, "Traditional entity recognition", TraditionalNER(), Capability.DETECT,
                      languages=("en", "fr", "es", "ar"),
                      categories=("PERSON", "ORGANIZATION", "LOCATION"),
                      description="Uses installed spaCy or Stanza models for people, places, and organizations.")
    registry.register(COMPONENT, "Spreadsheet staff ID suggestions", SpreadsheetStaffIds(), Capability.DETECT,
                      description="Suggest staff IDs for review using original CSV and Excel cell boundaries.",
                      experimental=True, categories=frozenset({"EMPLOYEE_ID"}))
    registry.register("affiliated-roles-v1", "Explicit affiliated roles", AffiliatedRoles(), Capability.DETECT,
                      languages=("en", "fr", "es", "ar"), categories=("INDIRECT_IDENTIFIER",),
                      experimental=True,
                      description="Suggests explicitly unique specialist roles for individual review.")
    registry.register("exact-span", "Exact span fusion", ExactFusion(), Capability.FUSE)
    registry.register("taxonomy-aware", "Taxonomy-aware fusion", TaxonomyFusion(), Capability.FUSE,
                      description="Uses compatible categories at the same verified source range to resolve disagreements.")
    registry.register("learned-fusion", "Learned category ranking", LearnedFusion(), Capability.FUSE,
                      experimental=True,
                      description="Uses a bundled local classifier to rank categories that agree on the span boundaries.")
    registry.register("veil-ranking", "Veil category priority", VeilRanking(), Capability.RANK)
    registry.register("confidence-ranking", "Evidence and recognizer scores", ConfidenceRanking(), Capability.RANK)
    registry.register("capitalized-phrases", "Capitalized phrases", CapitalizedPhrases(), Capability.GENERATE,
                      languages=("en", "fr", "es"))
    registry.register("contextual-regions", "Context and boundary candidates", ContextualCandidates(), Capability.GENERATE,
                      languages=("en", "fr", "es", "ar"),
                      description="Finds values after recognized field labels and completes fragments within words.")
    registry.register("contextual-linear", "Contextual classifier", ContextualLinear(), Capability.CLASSIFY,
                      languages=("en", "fr", "es", "ar"), experimental=True,
                      description="Requires Context and boundary candidates. Uses a bundled local classifier.")
    registry.register("evidence-verifier-v1", "Contextual evidence verifier", EvidenceVerifier(),
                      Capability.ADJUDICATE, categories=SEMANTIC, experimental=True,
                      description="Reviews specific occurrences using contextual cues and abstains on weak evidence.")
    registry.register("static", "Static routing", StaticRouter(), Capability.ROUTE, mandatory=True)
    registry.register("source-offsets", "Source offset verification", OffsetVerifier(),
                      Capability.VERIFY, mandatory=True)
    return registry
