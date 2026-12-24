"""Versioned detection recipes. The shared core always runs outside user steps."""
import json
from contextlib import contextmanager, nullcontext
from dataclasses import asdict
from uuid import uuid4

from veil_engine.catalog import LANGUAGES
from veil_engine.components import Capability, EngineError, Step
from veil_engine.controller import Budget
from veil_engine.default_recipe import ADVANCED_RECIPE, advanced_profile, recommended_profile
from veil_engine.labels import group_label, is_custom
from veil_engine.model_specs import bounded_string
from veil_engine.model_library import library_entries
from veil_engine.model_store import canonical
from veil_engine.token_decoding import TokenDecoding, native_tag
from veil_engine.traditional_ner import TRADITIONAL_NER

ORDER = (Capability.DETECT, Capability.GENERATE, Capability.CLASSIFY, Capability.ADJUDICATE,
         Capability.FUSE, Capability.RANK)
DEFAULT_STEPS = (Step("exact-span", Capability.FUSE), Step("veil-ranking", Capability.RANK))


def steps_from(document):
    return [Step(item["component"], Capability(item["capability"]), item.get("max_candidates"))
            for item in document["steps"]]


def model_refs(profile):
    return {step.component.removeprefix("model:") for step in steps_from(profile)
            if step.component.startswith("model:")}


def custom_categories(profile, store):
    categories = set()
    if profile:
        for step in steps_from(profile):
            if not step.component.startswith("model:"):
                continue
            model = store.model(step.component.removeprefix("model:"))
            for adapter in model["adapters"]:
                if adapter["capability"] == step.capability:
                    for label in adapter["labels"]:
                        _, group = group_label(label, step.capability == Capability.DETECT)
                        if is_custom(group):
                            categories.add(group)
    return categories


def validate_profile(document, store, registry):
    fields = {"name", "schema", "policy", "budget", "legacy_nlp", "languages", "steps"}
    if (not isinstance(document, dict) or set(document) - {"recipe"} != fields or type(document["schema"]) is not int
            or document["schema"] != 1 or document["policy"] != "static"):
        raise EngineError("Use a schema 1 Veil profile with the static execution policy.")
    name = bounded_string(document["name"], "profile name", 80)
    languages = document["languages"]
    if (not isinstance(languages, list) or not 1 <= len(languages) <= len(LANGUAGES)
            or not all(isinstance(lang, str) and lang in LANGUAGES for lang in languages)
            or len(set(languages)) != len(languages)):
        raise EngineError("Choose the profile's supported document languages.")
    if type(document["legacy_nlp"]) is not bool:
        raise EngineError("Choose whether to use the legacy language models.")
    if not isinstance(document["steps"], list) or not 2 <= len(document["steps"]) <= 32:
        raise EngineError("A profile needs 2–32 steps.")
    steps, stages, normalized = set(), [], []
    by_language = {lang: set() for lang in languages}
    for raw in document["steps"]:
        if (not isinstance(raw, dict) or not {"component", "capability"} <= set(raw)
                or set(raw) - {"component", "capability", "max_candidates", "decoder"}
                or not isinstance(raw["component"], str) or not isinstance(raw["capability"], str)
                or raw["capability"] not in ORDER):
            raise EngineError("The profile has an invalid step or unsupported task.")
        step = Step(raw["component"], Capability(raw["capability"]))
        if step in steps:
            raise EngineError("A profile cannot repeat a component for the same capability.")
        steps.add(step)
        if "max_candidates" in raw:
            limit = raw["max_candidates"]
            if (step.component != "contextual-regions" or step.capability != Capability.GENERATE
                    or type(limit) is not int or not 16 <= limit <= 4096):
                raise EngineError("The context candidate limit must be between 16 and 4096.")
        stages.append(step.capability)
        if step.component.startswith("model:"):
            model = store.model(step.component.removeprefix("model:"))
            specs = [spec for spec in model["adapters"] if spec["capability"] == step.capability]
            if not specs:
                raise EngineError("A selected model has no supported adapter for the requested task.")
            supported = specs[0]["languages"]
            if "decoder" in raw:
                spec = specs[0]
                native = next((candidate["labels"] for candidate in model.get("adapter_candidates", ())
                               if candidate.get("adapter") == spec["adapter"]), spec["labels"])
                if (spec["adapter"] != "onnx-token-v1"
                        or not any(native_tag(label)[0] == "O" for label in native)):
                    raise EngineError("The selected model does not support token decoding options.")
                raw = {**raw, "decoder": asdict(TokenDecoding.parse(raw["decoder"]))}
        else:
            if "decoder" in raw:
                raise EngineError("Token decoding options require a local token model.")
            if step.component == TRADITIONAL_NER and document["legacy_nlp"]:
                raise EngineError("Choose either traditional entity recognition or the full legacy pipeline.")
            registry.resolve(step)
            supported = registry.components[step.component].languages
        eligible = set(languages).intersection(supported) if supported else set(languages)
        if not eligible:
            raise EngineError("A selected component supports none of the profile languages.")
        if step.capability in (Capability.FUSE, Capability.RANK) and len(eligible) != len(languages):
            raise EngineError("Fusion and ranking must support every profile language.")
        for lang in eligible:
            by_language[lang].add(step.capability)
        normalized.append(raw)
    if (stages != sorted(stages, key=ORDER.index) or stages.count(Capability.FUSE) != 1
            or stages.count(Capability.RANK) != 1):
        raise EngineError("Order steps as detection, candidate generation, classification, fusion, and ranking.")
    if stages.count(Capability.ADJUDICATE) > 1:
        raise EngineError("Choose at most one contextual verifier.")
    if any((Capability.CLASSIFY in tasks) != (Capability.GENERATE in tasks)
           for tasks in by_language.values()):
        raise EngineError("Contextual classification requires both a candidate generator and a classifier for each language it runs in.")
    if (Step("contextual-linear", Capability.CLASSIFY) in steps
            and Step("contextual-regions", Capability.GENERATE) not in steps):
        raise EngineError("The contextual classifier requires Context and boundary candidates.")
    validated = {**document, "name": name, "budget": vars(Budget.parse(document["budget"])), "steps": normalized}
    if "recipe" in validated:
        catalog = list(library_entries(store.installed()))
        expected = (advanced_profile(catalog, DEFAULT_STEPS) if validated["recipe"] == ADVANCED_RECIPE
                    else recommended_profile(catalog, DEFAULT_STEPS)[0])
        if validated != expected:
            raise EngineError("Install the matching verified models to use this recommended recipe. "
                              "Save changes as a custom profile.")
    return validated


class Profiles:
    def __init__(self, store, registry, sessions):
        self.store = store
        self.registry = registry
        self.sessions = sessions

    def listing(self):
        return [{"id": row[0], **json.loads(row[1])}
                for row in self.store.db.execute("SELECT id,data FROM profiles ORDER BY rowid")]

    def get(self, profile_id):
        if not isinstance(profile_id, str) or len(profile_id) != 32:
            raise EngineError("Choose an existing profile.")
        row = self.store.db.execute("SELECT data FROM profiles WHERE id = ?", (profile_id,)).fetchone()
        if not row:
            raise EngineError("Choose an existing profile.")
        return json.loads(row[0])

    def active_id(self):
        row = self.store.db.execute("SELECT profile_id FROM active WHERE singleton = 1").fetchone()
        return row[0] if row else None

    def validate(self, document):
        return validate_profile(document, self.store, self.registry)

    def _check_dependencies(self, document):
        for step in steps_from(document):
            component = self.registry.components.get(step.component)
            if component and component.ensure_available is not None:
                component.ensure_available()
        if document["legacy_nlp"] or any(step.component == TRADITIONAL_NER for step in steps_from(document)):
            from veil_engine.languages import ModelUnavailable, require_legacy_language
            try:
                for language in document["languages"]:
                    require_legacy_language(language)
            except ModelUnavailable as error:
                raise EngineError(str(error)) from None
        for model_id in sorted(model_refs(document)):
            self.sessions.load(self.store, model_id)

    @contextmanager
    def preload(self, document):
        previous = set(self.sessions.loaded)
        try:
            self._check_dependencies(document)
            yield
        except BaseException:
            for model_id in self.sessions.loaded.keys() - previous:
                self.sessions.unload(model_id)
            raise

    def save(self, document, profile_id=None, *, activate_if_first=False):
        document = self.validate(document)
        if profile_id is None:
            profile_id = uuid4().hex
            with self.preload(document) if activate_if_first else nullcontext():
                with self.store.write():
                    self.validate(document)
                    first = activate_if_first and not self.listing()
                    self.store.db.execute("INSERT INTO profiles VALUES (?, ?)", (profile_id, canonical(document)))
                    if first:
                        self.store.db.execute("INSERT INTO active VALUES (1, ?)", (profile_id,))
        else:
            previous = self.get(profile_id)
            was_active = self.active_id() == profile_id

            def update():
                with self.store.write():
                    if self.get(profile_id) != previous or (self.active_id() == profile_id) != was_active:
                        raise EngineError("The profile changed. Reload profiles and retry.", "model_busy")
                    self.validate(document)
                    self.store.db.execute("UPDATE profiles SET data = ? WHERE id = ?", (canonical(document), profile_id))

            if was_active:
                with self.preload(document):
                    update()
            else:
                update()
        return {"id": profile_id, **document}

    def activate(self, profile_id):
        required = set()
        if profile_id is None:
            with self.store.write():
                self.store.db.execute("DELETE FROM active")
        else:
            original = self.get(profile_id)
            profile = self.validate(original)
            with self.preload(profile):
                required = model_refs(profile)
                with self.store.write():
                    if self.get(profile_id) != original:
                        raise EngineError("The profile changed. Reload profiles and retry.", "model_busy")
                    self.validate(profile)
                    self.store.db.execute("INSERT OR REPLACE INTO active VALUES (1, ?)", (profile_id,))
        for model_id in self.sessions.loaded.keys() - required:
            self.sessions.unload(model_id)
        return profile_id

    def delete(self, profile_id):
        with self.store.write():
            self.get(profile_id)
            if self.active_id() == profile_id:
                raise EngineError("Switch to another profile or use Veil's existing detection before deleting this profile.")
            self.store.db.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
