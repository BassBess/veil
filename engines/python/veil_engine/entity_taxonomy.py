"""Shared offline names for Veil entity categories."""
import hashlib
import re
import unicodedata

from veil_engine.catalog import ENTITIES, SUPPORTED_ENTITIES

CUSTOM = re.compile(r"CUSTOM_[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*")

TAXONOMY = {item["code"]: (*item["aliases"], "CUSTOM_" + item["code"]) for item in ENTITIES}
CATEGORIES = SUPPORTED_ENTITIES
OPAQUE = re.compile(r"(?:(?:LABEL|CLASS|ENTITY|TAG|CATEGORY|PII)_?)?\d+|UNKNOWN|OTHER|UNDEFINED|MISC|UNSPECIFIED")


def label_key(value):
    value = unicodedata.normalize("NFKC", value).strip()
    value = re.sub(r"([A-Z])([A-Z][a-z])", r"\1_\2", value)
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    return re.sub(r"[\W_]+", "_", value.upper()).strip("_")


def _aliases():
    exact, compact = {}, {}
    for target, aliases in TAXONOMY.items():
        for alias in (target, *aliases):
            key = label_key(alias)
            if key in exact and exact[key] != target:
                raise RuntimeError(f"Conflicting taxonomy entry for {alias}")
            exact[key] = target
            squashed = key.replace("_", "")
            compact[squashed] = target if squashed not in compact or compact[squashed] == target else None
    return exact, compact


_EXACT, _COMPACT = _aliases()


def known_category(key):
    return _EXACT.get(key) or _COMPACT.get(key.replace("_", ""))


def suggested_custom(key, *, scope=""):
    stem = re.sub(r"[^A-Z0-9_]+", "_", key).strip("_")
    stem = re.sub(r"_+", "_", stem)
    if not stem or not stem[0].isalpha():
        stem = f"LABEL_{stem}".rstrip("_")
    code = f"CUSTOM_{stem}"
    if not scope and stem == key and len(code) <= 39 and code not in CATEGORIES:
        return code
    # Keep long, non-ASCII, or opaque labels distinct without order-dependent suffixes.
    digest = hashlib.sha256(f"{scope}\0{key}".encode()).hexdigest()[:14].upper()
    return f"CUSTOM_{stem[:17].rstrip('_')}_{digest}"
