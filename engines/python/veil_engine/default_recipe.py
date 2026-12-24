"""The explicitly selectable Veil Default recipe and its verified dependencies."""
from dataclasses import asdict

from veil_engine.controller import Budget
from veil_engine.language_pack import KEY as TRACER_KEY

RECIPE = {"id": "veil.default", "version": 1}
ADVANCED_RECIPE = {"id": "veil.advanced", "version": 1}
NAME = "Veil Default"
MODELS = ("horizon-small", "nym-small")


def profile_template(default_steps):
    return {"name": "", "schema": 1, "policy": "static", "legacy_nlp": False,
            "languages": ["en"], "budget": asdict(Budget()),
            "steps": [{"component": step.component, "capability": str(step.capability)} for step in default_steps]}


def recommended_profile(catalog, default_steps):
    entries = {m["id"]: m for m in catalog}
    required = [entries[key] for key in MODELS]
    models = [m["installed_id"] for m in required]
    if any(model is None for model in models):
        return None, required
    profile = profile_template(default_steps)
    profile.update(name=NAME, languages=["en", "fr", "es", "ar"], recipe=RECIPE)
    profile["steps"][:0] = [
        *({"component": "model:" + model, "capability": "span_detection"} for model in models),
        {"component": "contextual-regions", "capability": "candidate_generation"},
        {"component": "contextual-linear", "capability": "contextual_classification"},
    ]
    profile["steps"][-2]["component"] = "taxonomy-aware"
    return profile, required


def advanced_profile(catalog, default_steps):
    profile, _ = recommended_profile(catalog, default_steps)
    if profile is not None:
        profile.update(name="Advanced detection", recipe=ADVANCED_RECIPE)
        profile["steps"].insert(0, {"component": TRACER_KEY, "capability": "span_detection"})
    return profile
