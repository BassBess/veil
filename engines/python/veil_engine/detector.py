from veil_engine.catalog import PARENTS, SUPPORTED_ENTITIES, canonical_entity
from veil_engine.components import ExactFusion, VeilRanking, select_nonoverlapping
from veil_engine.languages import load_language, arabic_entities
from veil_engine.detection_options import validate_options, filter_candidates
from veil_engine.context_rules import suggestions
from veil_engine.structured import non_identifier_ranges, normalize, scan
from veil_engine.reconciliation import respect_anchors
from veil_engine.phones import phone_spans
from tldextract import TLDExtract
from presidio_analyzer.predefined_recognizers import EmailRecognizer


class OfflineEmailRecognizer(EmailRecognizer):
    # Use the packaged public-suffix snapshot: never fetch updates or write a cache.
    _extract = TLDExtract(suffix_list_urls=(), cache_dir=None)

    @classmethod
    def has_suffix(cls, value):
        return bool(cls._extract(value).fqdn)

    def validate_result(self, pattern_text):
        return self.has_suffix(pattern_text)


class VeilDetector:
    SUPPORTED_ENTITIES = SUPPORTED_ENTITIES

    language = "en"
    arabic = None
    legacy_nlp = True

    def __init__(self, language="en", *, legacy_nlp=True):
        self.language = language
        self.legacy_nlp = legacy_nlp
        self.analyzer, self.arabic = load_language(language, OfflineEmailRecognizer, legacy_nlp=legacy_nlp)

    def detect(
        self,
        text: str,
        entities: list[str] | None = None,
        rules: list[dict] | None = None,
        *, guard=None, extensions=frozenset(), checkpoint=lambda: None,
    ) -> list[dict]:

        if not isinstance(text, str):
            raise TypeError("Text must be a string")

        if len(text.encode("utf-8")) > 500_000:
            raise ValueError("Text exceeds the 500,000-byte limit")

        available = self.SUPPORTED_ENTITIES | extensions
        enabled = available if entities is None else available.intersection(map(canonical_entity, entities))
        if not enabled:
            return []
        normalized = normalize(text)
        anchors, ambiguous_numbers = scan(text, normalized, OfflineEmailRecognizer.has_suffix)
        technical = non_identifier_ranges(normalized)
        detected = []
        # Scan validated structures in the entire source. Legacy NLP and Presidio
        # stay in overlapping windows to bound memory and maintain Unicode offsets.
        step = 20_000 - 1_024
        for start in range(0, len(text), step):
            checkpoint()
            end = min(start + 20_000, len(text))
            for item in self.detect_window(text[start:end], normalized[start:end], enabled, rules):
                if (start and item["start"] == 0) or (end < len(text) and item["end"] == end - start):
                    continue
                detected.append({**item, "start": item["start"] + start, "end": item["end"] + start})
            if end == len(text):
                break
        if "PHONE_NUMBER" in enabled:
            detected.extend(phone_spans(text, normalized, self.language, checkpoint))
        anchors.extend(item for item in detected if item.get("evidence") in {"validated", "field"})
        if guard is not None:
            guard[0].extend(anchors)
            guard[1].extend(ambiguous_numbers)
            guard.extend([normalized, technical])
        candidates = [item for item in detected if item["entity_type"] in enabled and item.get("evidence") not in {"validated", "field"}]
        for item in anchors:
            code = item["entity_type"]
            if code not in enabled and PARENTS.get(code) == "ID_NUMBER" and "ID_NUMBER" in enabled:
                item = {**item, "entity_type": "ID_NUMBER"}
            if item["entity_type"] in enabled:
                candidates.append(item)
        return respect_anchors(candidates, anchors, ambiguous_numbers, normalized, technical)

    def detect_window(self, text, normalized, enabled, rules):
        available = set(self.analyzer.get_supported_entities(language=self.language))
        # IBANs must block phone fragments even when IBAN recognition is deselected.
        builtin = sorted((enabled | ({"IBAN_CODE"} if "PHONE_NUMBER" in enabled else set())) & available)
        doc = None
        kwargs = {}
        if self.legacy_nlp and enabled & {"ORGANIZATION", "INDIRECT_IDENTIFIER"}:
            artifacts = self.analyzer.nlp_engine.process_text(normalized, self.language)
            doc = artifacts.tokens
            kwargs["nlp_artifacts"] = artifacts
        results = self.analyzer.analyze(text=normalized, language=self.language, entities=builtin,
                                        **kwargs) if builtin else []
        detected = [
            {"entity_type": result.entity_type, "text": text[result.start:result.end],
             "start": result.start, "end": result.end, "confidence": round(result.score, 3),
             "source": "recognizer", **({"evidence": "validated"} if result.entity_type == "IBAN_CODE" else {})}
            for result in sorted(results, key=lambda item: (item.start, item.end))
        ]
        return detected + arabic_entities(self.arabic, text, enabled) + suggestions(text, enabled, rules, doc, self.language)

    def suggest(
        self,
        text: str,
        entities: list[str] | None = None,
        rules: list[dict] | None = None,
        options: dict | None = None,
    ) -> list[dict]:

        options = {**validate_options(options, self.SUPPORTED_ENTITIES), "language": self.language}
        candidates = self.detect(text, entities, (rules or []) + options.get("session_rules", []))
        candidates, self.suppressed = filter_candidates(text, ExactFusion().fuse(candidates), options)
        return select_nonoverlapping(VeilRanking().rank(candidates))
