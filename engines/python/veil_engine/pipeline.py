"""Run an entire, verified detection request or return an error with no spans."""
from dataclasses import replace
import gc

from veil_engine.adjudication import apply_decisions, candidates as prepare_adjudication, key as span_key, locked
from veil_engine.catalog import LANGUAGES, SUPPORTED_ENTITIES, canonical_entity
from veil_engine.components import (Capability, EngineError, Request, Step, algorithms, select_nonoverlapping)
from veil_engine.controller import Budget, Controller
from veil_engine.default_recipe import ADVANCED_RECIPE, RECIPE
from veil_engine.detection_options import filter_candidates, validate_options
from veil_engine.labels import group_label, is_custom
from veil_engine.profiles import DEFAULT_STEPS, custom_categories, steps_from
from veil_engine.reconciliation import (NAME_PARTS, compatible_parent, corroborated_full_names,
                                        reconcile, recover_arabic_names, respect_anchors)
from veil_engine.research_trace import ACTIVE, component as trace_component, spans as trace_spans
from veil_engine.token_decoding import TokenDecoding
from veil_engine.structured import Exclusions
from veil_engine.spreadsheet_ids import COMPONENT as SPREADSHEET_IDS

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

    def skip_reason(self, request, capability):
        languages, categories = self.outputs[capability]
        if request.language not in languages:
            return "skipped_language"
        if not request.entities & categories:
            return "skipped_categories"

    def detect(self, request, decoding=None):
        model = self.sessions.load(self.store, self.model_id, request.checkpoint)
        return self.attribute(model.detect(request) if decoding is None else model.detect(request, decoding))

    def classify(self, request, regions):
        return self.attribute(self.sessions.load(self.store, self.model_id, request.checkpoint).classify(request, regions))

    def attribute(self, spans):
        return [{**item, "provenance": [f"model:{self.model_id}"]} for item in spans]


def run_detection(text, entities, language, rules=None, options=None, *, profile=None, store=None,
                  sessions=None, metrics=None, cancelled=lambda: False, registry=None, core=None,
                  structure=None, enforce_latency=True):
    try:
        size = len(text.encode("utf-8")) if isinstance(text, str) else -1
    except UnicodeError:
        size = -1
    if not 0 <= size <= 500_000:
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
                            registry.resolve(ROUTER), cancelled, enforce_latency=enforce_latency)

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
                      controller.checkpoint, controller.infer,
                      check_worker_memory=controller.check_memory if controller.budget.max_memory_mb else None,
                      structure=structure)
    default_names = bool(profile and profile.get("recipe") in (RECIPE, ADVANCED_RECIPE) and "PERSON" in enabled)
    internal_parts = NAME_PARTS - enabled if default_names else frozenset()
    model_request = replace(request, entities=request.entities | internal_parts)
    arabic_request = replace(request, language="ar", entities=frozenset({"PERSON"}), structure=None)
    arabic_step = next((step for step in steps if default_names and step.component in models
                        and step.capability == Capability.DETECT
                        and not models[step.component].skip_reason(arabic_request, Capability.DETECT)), None)

    def detect_arabic(passage):
        # Adapter traces use coordinates local to the request. Publish only the
        # remapped spans for this supplementary pass in the outer trace.
        token = ACTIVE.set(None)
        try:
            return invoke(arabic_step, replace(arabic_request, text=passage))
        finally:
            ACTIVE.reset(token)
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
        name_support = []
        review_hints = []
        additive_steps = []
        candidates = baseline
        adjudicated = False
        adjudication = {}
        blocked = set()
        eligible_before_fusion = set()

        def collect():
            invoke(VERIFY, request, additions)
            guarded = respect_anchors(additions, *shared.guard) if isinstance(shared, SharedCore) else additions
            trace_spans("after_anchors", guarded)
            return filter_candidates(text, guarded, options)

        for step in steps or DEFAULT_STEPS:
            model = models.get(step.component)
            component = registry.components[step.component]
            detect_request = model_request if model is not None and step.capability == Capability.DETECT else request
            reason = model.skip_reason(detect_request, step.capability) if model is not None else (
                "skipped_language" if component.languages and language not in component.languages else
                "skipped_categories" if component.categories and not enabled & component.categories else None)
            if reason:
                controller.skip(step, reason)
                continue
            match step.capability:
                case Capability.DETECT:
                    if component.append_only:
                        additive_steps.append(step)
                        continue
                    arguments = ((detect_request, decoders[step.component])
                                 if step.component in decoders else (detect_request,))
                    spans = invoke(step, *arguments)
                    if detect_request is not request and internal_parts:
                        name_support.extend(item for item in spans if item["entity_type"] in internal_parts)
                        spans = [item for item in spans if item["entity_type"] in enabled]
                    if step.component in {"affiliated-roles-v1", SPREADSHEET_IDS}:
                        review_hints.extend(spans)
                    else:
                        additions.extend(spans)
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
                case Capability.ADJUDICATE:
                    accepted, rejected = collect()
                    suppressed = merge_suppressions(suppressed, rejected, baseline)
                    prepared = prepare_adjudication([*baseline, *accepted], text, language)
                    anchors = Exclusions((item.span["start"], item.span["end"])
                                         for item in prepared if item.protected)

                    def valid_proposal(item):
                        invoke(VERIFY, request, [item])
                        return (not anchors.overlaps(item)
                                and (not isinstance(shared, SharedCore) or respect_anchors([item], *shared.guard))
                                and bool(filter_candidates(text, [item], options)[0]))

                    trace_spans("before_adjudication", (item.span for item in prepared))
                    decisions = invoke(step, request, prepared)
                    candidates, rejected, blocked, adjudication = apply_decisions(
                        request, prepared, decisions, valid_proposal)
                    suppressed = merge_suppressions(suppressed, rejected, candidates)
                    eligible_before_fusion = {span_key(item) for item in candidates}
                    reviewed_bounds = Exclusions((item["start"], item["end"])
                                                 for item in candidates if item.get("requires_review"))
                    blocked_bounds = Exclusions((start, end) for start, end, _ in blocked)
                    invoke(VERIFY, request, candidates)
                    trace_spans("after_adjudication", candidates)
                    adjudicated = True
                case Capability.FUSE:
                    if not adjudicated:
                        additions, rejected = collect()
                        suppressed = merge_suppressions(suppressed, rejected, baseline)
                        candidates = [*baseline, *additions]
                    trace_spans("before_fusion", candidates)
                    candidates = invoke(step, candidates)
                    invoke(VERIFY, request, candidates)
                case Capability.RANK:
                    support = []
                    if name_support:
                        invoke(VERIFY, model_request, name_support)
                        support = (respect_anchors(name_support, *shared.guard)
                                   if isinstance(shared, SharedCore) else name_support)
                        support, _ = filter_candidates(text, support, options)
                        candidates = [*candidates, *corroborated_full_names(text, candidates, support)]
                    if arabic_step is not None:
                        parts = [*support, *(hit for hit in candidates if hit["entity_type"] in NAME_PARTS)]
                        recovered = recover_arabic_names(text, candidates, parts, detect_arabic)
                        if recovered:
                            invoke(VERIFY, request, recovered)
                            trace_spans("arabic_context_corroborated", recovered)
                            candidates = [*candidates, *recovered]
                    if additions:
                        candidates = controller.invoke(RECONCILE, reconcile, text, candidates, enabled,
                                                       mandatory=True)
                        trace_spans("reconciled", candidates)
                    if adjudicated:
                        candidates = [item for item in candidates if locked(item) or (
                            span_key(item) not in blocked and (span_key(item) in eligible_before_fusion or (
                                not blocked_bounds.overlaps(item) and not reviewed_bounds.overlaps(item))))]
                    candidates, rejected = filter_candidates(text, candidates, options)
                    suppressed = merge_suppressions(suppressed, rejected, [])
                    candidates = invoke(step, candidates)
        def indirect(item):
            return item["entity_type"] == "INDIRECT_IDENTIFIER" and not locked(item)

        # A review-only description cannot displace a directly protected span.
        result = select_nonoverlapping([item for item in candidates if not indirect(item)]
                                       + [{**item, "requires_review": True}
                                          for item in candidates if indirect(item)])
        for step in additive_steps:
            proposed = invoke(step, replace(request, observations=tuple(result)))
            invoke(VERIFY, request, proposed)
            if isinstance(shared, SharedCore):
                proposed = respect_anchors(proposed, *shared.guard)
            proposed, rejected = filter_candidates(text, proposed, options)
            result = select_nonoverlapping([item for item in proposed if not item.get("requires_review")]
                                           + [item for item in proposed if item.get("requires_review")],
                                           reserved=result)
            suppressed = merge_suppressions(suppressed, rejected, result)
        if review_hints:
            # Apply review suggestions after the regular detection and selection stages.
            invoke(VERIFY, request, review_hints)
            if isinstance(shared, SharedCore):
                review_hints = respect_anchors(review_hints, *shared.guard)
            hints, rejected = filter_candidates(text, review_hints, options)
            # Retain an existing ID's geometry and quick-processing eligibility.
            sheet_ranges = {(h["start"], h["end"]) for h in hints if h.get("source") == SPREADSHEET_IDS}
            for item in result:
                code = item["entity_type"]
                if ((item["start"], item["end"]) in sheet_ranges and item.get("source") != "custom phrase"
                        and code != "EMPLOYEE_ID" and (code == "ID_NUMBER" or compatible_parent(code) == "ID_NUMBER")):
                    item["suggested_entity_type"] = "EMPLOYEE_ID"
            result = select_nonoverlapping([{**item, "requires_review": True} for item in hints], reserved=result)
            suppressed = merge_suppressions(suppressed, rejected, result)
        if profile and profile.get("recipe") in (RECIPE, ADVANCED_RECIPE):
            from veil_engine.review_safety import refine
            result = refine(request, result, options, suppressed)
        invoke(VERIFY, request, result)
        trace_spans("selected", result)
        return {"detections": [{key: value for key, value in span.items() if key != "fusion_score"}
                               if "fusion_score" in span else span for span in result],
                "suppressed": suppressed, **({"adjudication": dict(adjudication)} if adjudicated else {})}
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
