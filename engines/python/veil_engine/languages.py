"""Local-only language adapters. Model installation is a separate setup action."""
import os
from pathlib import Path
from pickle import UnpicklingError
from importlib.metadata import PackageNotFoundError, version
from packaging.version import Version
from veil_engine.catalog import LANGUAGES
from veil_engine.research_trace import ACTIVE
import spacy
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.nlp_engine import SpacyNlpEngine
from presidio_analyzer.predefined_recognizers import (
    DateRecognizer, IbanRecognizer,
    UrlRecognizer,
)

SPACY_MODELS = {"en": "en_core_web_sm", "fr": "fr_core_news_sm", "es": "es_core_news_sm"}
MODEL_DIR = Path(os.environ.get("VEIL_STANZA_DIR") or Path(__file__).resolve().parents[1] / "models" / "stanza")
ARABIC_PROCESSORS = {"tokenize": "padt", "mwt": "padt", "ner": "aqmar_nocharlm"}
NER_LABELS = {"PER": "PERSON", "PERSON": "PERSON", "LOC": "LOCATION",
              "GPE": "LOCATION", "ORG": "ORGANIZATION"}
CONTEXT = {
    "en": {"email": ["email", "mail"], "date": ["date", "birth", "born"]},
    "fr": {"email": ["courriel", "email", "mail"], "date": ["date", "naissance", "né"]},
    "es": {"email": ["correo", "electrónico", "email"], "date": ["fecha", "nacimiento"]},
    "ar": {"email": ["بريد", "إلكتروني", "ايميل"], "date": ["تاريخ", "ميلاد", "ولد"]},
}


class ModelUnavailable(ValueError):
    pass


def require_arabic_runtime():
    for package, minimum in (("stanza", "1.15.1"), ("torch", "2.15.0")):
        try:
            supported = Version(version(package)) >= Version(minimum)
        except PackageNotFoundError:
            supported = False
        if not supported:
            raise ModelUnavailable(f"The legacy Arabic model needs {package} {minimum} or later. Install Veil's Python requirements.")


def installed_arabic_processors():
    # Stanza 1.15 resolves the PADT package to padt_nocharlm. Support the
    # earlier on-disk name too so a compatible installation can be reused.
    tokenizer = MODEL_DIR / "ar/tokenize/padt_nocharlm.pt"
    return {**ARABIC_PROCESSORS, "tokenize": "padt_nocharlm"} if tokenizer.is_file() else ARABIC_PROCESSORS


def require_legacy_language(language):
    if language == "ar":
        from importlib.util import find_spec
        if find_spec("stanza") is None:
            raise ModelUnavailable("Arabic detection dependencies are missing. Run the multilingual model setup described in docs/multilingual-detection.md.")
        paths = [MODEL_DIR / "resources.json", MODEL_DIR / "ar/pretrain/fasttextwiki.pt"]
        paths += [MODEL_DIR / "ar" / processor / f"{package}.pt"
                  for processor, package in installed_arabic_processors().items()]
        if not all(path.is_file() for path in paths):
            raise ModelUnavailable("The local Arabic model is missing. Run python -m veil_engine.setup_models --languages ar from engines/python.")
        require_arabic_runtime()
    elif not spacy.util.is_package(SPACY_MODELS[language]):
        model = SPACY_MODELS[language]
        raise ModelUnavailable(f"The local {LANGUAGES[language]} model ({model}) is missing. Run python -m veil_engine.setup_models --languages {language} from engines/python.")


def load_language(language, email_recognizer, *, legacy_nlp=True):
    if language not in LANGUAGES:
        raise ValueError("Choose English, French, Spanish, or Arabic.")
    if legacy_nlp:
        require_legacy_language(language)
    arabic = None
    if not legacy_nlp:
        engine = SpacyNlpEngine(models=[{"lang_code": language, "model_name": "local-tokenizer"}])
        engine.nlp = {language: spacy.blank(language)}
    elif language == "ar":
        arabic = load_arabic_ner()
        engine = SpacyNlpEngine(models=[{"lang_code": "ar", "model_name": "local-ar-tokenizer"}])
        # Supply the tokenizer directly: SpacyNlpEngine.load() must never download.
        engine.nlp = {"ar": spacy.blank("ar")}
    else:
        model = SPACY_MODELS[language]
        engine = SpacyNlpEngine(models=[{"lang_code": language, "model_name": model}])
        engine.nlp = {language: spacy.load(model)}
    context = CONTEXT[language]
    registry = RecognizerRegistry(supported_languages=[language])
    if legacy_nlp:
        registry.add_nlp_recognizer(nlp_engine=engine)
    for recognizer in [
        email_recognizer(supported_language=language, context=context["email"]),
        DateRecognizer(supported_language=language, context=context["date"]),
        IbanRecognizer(supported_language=language, exact_match=True), UrlRecognizer(supported_language=language),
    ]:
        registry.add_recognizer(recognizer)
    return AnalyzerEngine(nlp_engine=engine, registry=registry, supported_languages=[language]), arabic


def load_arabic_ner():
    # Keep weights-only enforced throughout the local engine process.
    os.environ["TORCH_FORCE_WEIGHTS_ONLY_LOAD"] = "1"
    try:
        import stanza
        return stanza.Pipeline("ar", dir=str(MODEL_DIR), processors=installed_arabic_processors(),
                               package=None, download_method=None, use_gpu=False, verbose=False)
    except (ImportError, OSError, ValueError, RuntimeError, UnpicklingError):
        raise ModelUnavailable("The local Arabic model could not load. Run python -m veil_engine.setup_models --languages ar from engines/python.") from None


def document_windows(text):
    window_size, overlap = 20_000, 1_024
    for start in range(0, len(text), window_size - overlap):
        end = min(start + window_size, len(text))
        yield start, end
        if end == len(text):
            break


def arabic_entities(pipeline, text, enabled, *, source_offset=0):
    if pipeline is None or not enabled.intersection(NER_LABELS.values()):
        return []
    entities = pipeline(text).ents
    trace = ACTIVE.get()
    if trace is not None:
        for entity in entities:
            trace.add("core_native_stanza", source_offset + entity.start_char,
                      source_offset + entity.end_char, category=NER_LABELS.get(entity.type, entity.type))
    return [{"entity_type": NER_LABELS[entity.type], "text": text[entity.start_char:entity.end_char],
             "start": entity.start_char, "end": entity.end_char, "confidence": .75}
            for entity in entities if NER_LABELS.get(entity.type) in enabled]
