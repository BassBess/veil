"""Run an entire, verified detection request or return an error with no spans."""
from dataclasses import replace
import gc

from veil_engine.catalog import LANGUAGES, SUPPORTED_ENTITIES, canonical_entity
from veil_engine.components import (Capability, EngineError, Request, Step, algorithms, select_nonoverlapping)
from veil_engine.controller import Budget, Controller
from veil_engine.detection_options import filter_candidates, validate_options
from veil_engine.labels import group_label, is_custom
from veil_engine.profiles import DEFAULT_STEPS, custom_categories, steps_from
from veil_engine.reconciliation import reconcile, respect_anchors
from veil_engine.research_trace import ACTIVE, component as trace_component, spans as trace_spans
from veil_engine.token_decoding import TokenDecoding

CORE = Step("shared-core", Capability.DETECT)
CORE_NAME = "Shared detection"
ROUTER = Step("static", Capability.ROUTE)
VERIFY = Step("source-offsets", Capability.VERIFY)
RECONCILE = Step("span-reconciliation", Capability.FUSE)


class SharedCore:
    def __init__(self, legacy_nlp=True):
        self.legacy_nlp = legacy_nlp
        self.guard = [[], []]

    def detect(self, request):
        from veil_engine.detector import VeilDetector
        from veil_engine.languages import ModelUnavailable

        self.guard = [[], []]
        try:
            return VeilDetector(request.language, legacy_nlp=self.legacy_nlp).detect(
                request.text, list(request.entities), request.rules, guard=self.guard,
                extensions=request.entities - SUPPORTED_ENTITIES, checkpoint=request.checkpoint)
        except ModelUnavailable as error:
            raise EngineError(str(error), "model_unavailable") from None
        finally:
            if self.legacy_nlp:
                # Per-request spaCy/Stanza objects can retain native allocations
                # in cycles until the next automatic collection.
                gc.collect()


class ModelComponent:
    def __init__(self, store, sessions, model):
        self.store, self.sessions, self.model_id = store, sessions, model["id"]
        self.outputs = {
            spec["capability"]: (set(spec["languages"]), {
                group_label(label, spec["capability"] == Capability.DETECT)[1] for label in spec["labels"]
            })
            for spec in model["adapters"] if spec["capability"]
        }

    def applicable(self, request, capability):
        languages, categories = self.outputs[capability]
        return request.language in languages and bool(request.entities & categories)

    def detect(self, request, decoding=None):
        model = self.sessions.load(self.store, self.model_id)
        return self.attribute(model.detect(request) if decoding is None else model.detect(request, decoding))

    def classify(self, request, regions):
        return self.attribute(self.sessions.load(self.store, self.model_id).classify(request, regions))

    def attribute(self, spans):
        return [{**item, "provenance": [f"model:{self.model_id}"]} for item in spans]


def run_detection(text, entities, language, rules=None, options=None, *, profile=None, store=None,
                  sessions=None, metrics=None, cancelled=lambda: False, registry=None, core=None):
    if not isinstance(text, str) or len(text.encode("utf-8")) > 500_000:
        raise EngineError("Text exceeds the 500,000-byte limit or is invalid.", "unsupported_input")
    if not isinstance(language, str) or language not in LANGUAGES:
        raise EngineError("Choose English, French, Spanish, or Arabic.", "unsupported_input")
    if profile and language not in profile["languages"]:
        raise EngineError("The active profile does not support this document language.", "unsupported_input")
    model_categories = custom_categories(profile, store)
    if entities is not None:
        entities = [canonical_entity(value) for value in entities]
    if entities is not None and any(is_custom(value) and value not in model_categories for value in entities):
        raise EngineError("A selected custom category is unavailable in the active profile.")
    available = SUPPORTED_ENTITIES | model_categories
    enabled = available if entities is None else available.intersection(entities)
    try:
        options = {**validate_options(options, available), "language": language}
    except ValueError as error:
        raise EngineError(str(error)) from None

    registry = registry.copy() if registry is not None else algorithms()
    steps = steps_from(profile) if profile else ()
    decoders = {step.component: TokenDecoding.parse(raw["decoder"])
                for step, raw in zip(steps, profile["steps"], strict=True) if "decoder" in raw} if profile else {}
    models = {}
    for step in steps if enabled else ():
        if step.component.startswith("model:") and step.component not in registry.components:
            model_id = step.component.removeprefix("model:")
            model = store.model(model_id)
            models[step.component] = ModelComponent(store, sessions, model)
            registry.register(step.component, model["name"], models[step.component],
                              *(Capability(spec["capability"]) for spec in model["adapters"] if spec["capability"]))
    shared = core if core is not None else SharedCore(profile is None or profile["legacy_nlp"])
    registry.register(CORE.component, CORE_NAME, shared,
                      Capability.DETECT, mandatory=True)
    controller = Controller(Budget.parse(profile["budget"]) if profile else Budget(),
                            registry.resolve(ROUTER), cancelled)

    def invoke(step, *args):
        handler = registry.resolve(step)
        mandatory = registry.components[step.component].mandatory
        if ACTIVE.get() is None:
            return controller.invoke(step, handler, *args, mandatory=mandatory)
        with trace_component(step.component):
            result = controller.invoke(step, handler, *args, mandatory=mandatory)
            if step.capability in {Capability.DETECT, Capability.GENERATE, Capability.CLASSIFY,
                                   Capability.FUSE, Capability.RANK}:
                trace_spans(str(step.capability), result)
            return result

    saved = [{**rule, "entity_type": canonical_entity(rule.get("entity_type"))} for rule in rules or []]
    request = Request(text, language, frozenset(enabled), saved + options.get("session_rules", []),
                      controller.checkpoint, controller.infer)
    try:
        if not enabled:
            controller.checkpoint()
            return {"detections": [], "suppressed": []}
        baseline = invoke(CORE, request)
        invoke(VERIFY, request, baseline)
        baseline, suppressed = filter_candidates(text, baseline, options)
        trace_spans("core_after_policy", baseline)
        regions = {}
        additions = []
        candidates = baseline
        for step in steps or DEFAULT_STEPS:
            model = models.get(step.component)
            if model is not None and not model.applicable(request, step.capability):
                continue
            match step.capability:
                case Capability.DETECT:
                    arguments = (request, decoders[step.component]) if step.component in decoders else (request,)
                    additions.extend(invoke(step, *arguments))
                case Capability.GENERATE:
                    invoke(VERIFY, request, additions)
                    generation_request = replace(request, observations=tuple(additions),
                                                 candidate_limit=step.max_candidates or request.candidate_limit)
                    for region in invoke(step, generation_request):
                        start, end = region["start"], region["end"]
                        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
                            raise EngineError("A component returned an invalid contextual region.")
                        if region.get("kind") or (start, end) not in regions:
                            regions[start, end] = region
                case Capability.CLASSIFY:
                    additions.extend(invoke(step, request, list(regions.values())))
                case Capability.FUSE:
                    invoke(VERIFY, request, additions)
                    if isinstance(shared, SharedCore):
                        additions = respect_anchors(additions, *shared.guard)
                    trace_spans("after_anchors", additions)
                    additions, rejected = filter_candidates(text, additions, options)
                    trace_spans("before_fusion", [*baseline, *additions] if ACTIVE.get() is not None else ())
                    suppressed = merge_suppressions(suppressed, rejected, baseline)
                    candidates = invoke(step, [*baseline, *additions])
                    invoke(VERIFY, request, candidates)
                case Capability.RANK:
                    if additions:
                        candidates = controller.invoke(RECONCILE, reconcile, text, candidates, enabled,
                                                       mandatory=True)
                        trace_spans("reconciled", candidates)
                    candidates, rejected = filter_candidates(text, candidates, options)
                    suppressed = merge_suppressions(suppressed, rejected, [])
                    candidates = invoke(step, candidates)
        result = select_nonoverlapping(candidates)
        invoke(VERIFY, request, result)
        trace_spans("selected", result)
        return {"detections": [{key: value for key, value in span.items() if key != "fusion_score"}
                               if "fusion_score" in span else span for span in result],
                "suppressed": suppressed}
    except EngineError:
        raise
    except MemoryError:
        raise EngineError("The local engine ran out of memory. Detection did not complete.", "out_of_memory") from None
    except Exception:
        raise EngineError("A local component failed. Detection did not complete.") from None
    finally:
        if metrics is not None:
            metrics.extend(controller.report())


def merge_suppressions(baseline, added, accepted):
    def key(item):
        return item["entity_type"], item["start"], item["end"]

    by_range = {key(item): item for item in baseline}
    accepted_ranges = {key(item) for item in accepted}
    for item in added:
        if key(item) not in accepted_ranges:
            by_range.setdefault(key(item), item)
    return list(by_range.values())
