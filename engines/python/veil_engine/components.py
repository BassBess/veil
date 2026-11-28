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


@dataclass(frozen=True)
class Request:
    text: str
    language: str
    entities: frozenset[str]
    rules: list[dict]
    checkpoint: Callable[[], None] = field(repr=False)
    infer: Callable = field(repr=False)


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
    Capability.CLASSIFY: "classify", Capability.FUSE: "fuse",
    Capability.RANK: "rank", Capability.MAP: "map_entity",
    Capability.ROUTE: "route", Capability.VERIFY: "verify",
}


class EngineError(ValueError):
    """A controlled message suitable for display without document content."""


@dataclass(frozen=True)
class Step:
    component: str
    capability: Capability


@dataclass(frozen=True)
class Component:
    id: str
    name: str
    handlers: dict[Capability, Callable]
    mandatory: bool = False
    languages: frozenset[str] | None = None

    def describe(self):
        return {"id": self.id, "name": self.name, "capabilities": list(self.handlers),
                "mandatory": self.mandatory, "languages": sorted(self.languages) if self.languages else None}


class Registry:
    def __init__(self):
        self.components: dict[str, Component] = {}

    def copy(self):
        registry = Registry()
        registry.components.update(self.components)
        return registry

    def register(self, component_id: str, name: str, implementation: object,
                 *capabilities: Capability, mandatory=False, languages=None):
        if component_id in self.components or not capabilities:
            raise EngineError("Duplicate component or missing capabilities.")
        handlers = {capability: getattr(implementation, METHODS[capability], None)
                    for capability in capabilities}
        if not all(map(callable, handlers.values())):
            raise EngineError("Component does not implement its declared capabilities.")
        self.components[component_id] = Component(component_id, name, handlers, mandatory,
                                                  frozenset(languages) if languages else None)

    def resolve(self, step: Step):
        component = self.components.get(step.component)
        if component is None or step.capability not in component.handlers:
            raise EngineError("A profile component is missing or cannot perform the selected task.")
        return component.handlers[step.capability]


class ExactFusion:
    def fuse(self, spans):
        unique = {}
        for item in spans:
            key = (item["entity_type"], item["start"], item["end"])
            previous = unique.get(key)
            if previous is None:
                unique[key] = item
                continue
            support = sorted(set(previous.get("provenance", ())) | set(item.get("provenance", ())))
            strongest = max((previous, item), key=signal_priority)
            if support:
                labels = sorted(set(previous.get("native_labels", ())) | set(item.get("native_labels", ())))
                strongest = {**strongest, "provenance": support}
                if labels:
                    strongest["native_labels"] = labels
            unique[key] = strongest
        return list(unique.values())


EVIDENCE_PRIORITY = {"field": 3, "validated": 2, "combined name": 1, "structured boundary": 1}


def signal_priority(item):
    # Neural scores have already been thresholded by their adapter. Compare
    # independent support across models, leaving raw softmax for inspection.
    models = item.get("provenance", ())
    return (EVIDENCE_PRIORITY.get(item.get("evidence"), 0), len(models),
            item["confidence"] if not models else 0)


class VeilRanking:
    def rank(self, spans):
        return sorted(spans, key=lambda item: (
            signal_priority(item)[:2],
            item["entity_type"] in {"STREET_ADDRESS", "POSTAL_CODE", "INDIRECT_IDENTIFIER"},
            signal_priority(item)[2], item["end"] - item["start"],
        ), reverse=True)


class ConfidenceRanking:
    def rank(self, spans):
        return sorted(spans, key=lambda item: (
            signal_priority(item), item["end"] - item["start"],
        ), reverse=True)



def select_nonoverlapping(ranked, reserved=()):
    # Resolve model overlaps separately to keep the existing core suggestions intact.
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
    registry = Registry()
    registry.register("exact-span", "Exact span fusion", ExactFusion(), Capability.FUSE)
    registry.register("veil-ranking", "Veil category priority", VeilRanking(), Capability.RANK)
    registry.register("confidence-ranking", "Evidence and recognizer scores", ConfidenceRanking(), Capability.RANK)
    registry.register("capitalized-phrases", "Capitalized phrases", CapitalizedPhrases(), Capability.GENERATE,
                      languages=("en", "fr", "es"))
    registry.register("static", "Static routing", StaticRouter(), Capability.ROUTE, mandatory=True)
    registry.register("source-offsets", "Source offset verification", OffsetVerifier(),
                      Capability.VERIFY, mandatory=True)
    return registry
