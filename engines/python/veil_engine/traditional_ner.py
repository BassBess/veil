"""Entity-only use of Veil's existing optional traditional language models."""
from veil_engine.components import EngineError

TRADITIONAL_NER = "local-traditional-ner"


class TraditionalNER:
    def __init__(self):
        self.loaded = None

    def detect(self, request):
        from veil_engine.languages import (ModelUnavailable, NER_LABELS, SPACY_MODELS, document_windows,
                                          load_arabic_ner, require_legacy_language, spacy)

        if not request.entities.intersection(NER_LABELS.values()) or not request.text.strip():
            return []
        if self.loaded is None or self.loaded[0] != request.language:
            self.loaded = None
            try:
                require_legacy_language(request.language)
                model = (load_arabic_ner() if request.language == "ar"
                         else spacy.load(SPACY_MODELS[request.language]))
            except ModelUnavailable as error:
                raise EngineError(str(error), "model_unavailable") from None
            self.loaded = request.language, model
        result = []
        for start, end in document_windows(request.text):
            doc = request.infer(self.loaded[1], request.text[start:end])
            for entity in doc.ents:
                native = entity.type if request.language == "ar" else entity.label_
                category = NER_LABELS.get(native)
                if (category not in request.entities or (start > 0 and entity.start_char == 0)
                        or (end < len(request.text) and start + entity.end_char == end)):
                    continue
                a, b = start + entity.start_char, start + entity.end_char
                result.append({"entity_type": category, "start": a, "end": b, "text": request.text[a:b],
                               "confidence": .75, "source": "traditional NER", "native_labels": [native],
                               "provenance": [f"model:{TRADITIONAL_NER}:{request.language}"]})
        return result
