"""Shared taxonomy data consumed by Python, the desktop UI, and the Vault."""
import json
from pathlib import Path

ENTITIES = json.loads(Path(__file__).with_name("entities.json").read_text(encoding="utf-8"))
SUPPORTED_ENTITIES = frozenset(item["code"] for item in ENTITIES)
PARENTS = {item["code"]: item["parent"] for item in ENTITIES if item["parent"] is not None}


def canonical_entity(code):
    if not isinstance(code, str) or not code.startswith("CUSTOM_"):
        return code
    promoted = code.removeprefix("CUSTOM_")
    # Phase 1 used CUSTOM_ for the additional model taxonomy, not language recognizer codes.
    return promoted if promoted in SUPPORTED_ENTITIES else code


LANGUAGES = {"en": "English", "fr": "French", "es": "Spanish", "ar": "Arabic"}
