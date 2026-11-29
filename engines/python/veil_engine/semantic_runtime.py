"""Offline CPU execution of the pinned, schema-conditioned boundary checkpoint."""
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from math import isfinite
import os

from veil_engine.components import EngineError
from veil_engine.semantic_specs import RUNTIME, SCHEMA

HELP = "Install the compatible optional GLiNER CPU runtime in the Veil installation and retry."
WINDOW_CHARS = 1000
OVERLAP_CHARS = 160
ENCODER_TOKENS = 2048


@lru_cache(maxsize=1)
def runtime_available():
    try:
        if not all(version(name) == expected for name, expected in RUNTIME.items()) or (
                version("torch").split("+", 1)[0] != "2.15.0"):
            return False
        os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
        from gliner2 import BoundaryExtractor, ExtractorConfig
        from transformers import AutoTokenizer, DebertaV2Config, DebertaV2Model
        import torch
        return all((torch, BoundaryExtractor, ExtractorConfig, AutoTokenizer, DebertaV2Config, DebertaV2Model))
    except (PackageNotFoundError, ImportError, OSError, RuntimeError):
        return False


def windows(source, checkpoint):
    start = 0
    while start < len(source):
        checkpoint()
        end = min(len(source), start + WINDOW_CHARS)
        if end < len(source):
            floor = end - OVERLAP_CHARS
            end = next((i for i in range(end, floor, -1) if source[i - 1].isspace()), end)
        yield start, end
        if end == len(source):
            break
        target = end - OVERLAP_CHARS
        start = next((i for i in range(target, target - OVERLAP_CHARS // 2, -1)
                      if source[i - 1].isspace()), target)


class BoundaryDecoder:
    def detect(self, request, decoding=None):
        if decoding is not None:
            raise EngineError("Token decoding settings do not apply to the GLiNER boundary model.")
        schema = {k: v for k, v in SCHEMA.items() if k in request.entities}
        if not schema:
            return []
        result = {}
        for start, end in windows(request.text, request.checkpoint):
            window = request.text[start:end]
            if not window.strip():
                continue
            output = request.infer(self.extract_checked, window, schema, request.checkpoint)
            for item in boundary_spans(output, window, start, schema):
                key = item["start"], item["end"], item["entity_type"]
                if ((start and item["start"] == start and request.text[start - 1].isalnum())
                        or (end < len(request.text) and item["end"] == end and request.text[end].isalnum())):
                    continue
                if key not in result or item["confidence"] > result[key]["confidence"]:
                    result[key] = item
        return [result[key] for key in sorted(result)]


    def extract_checked(self, window, schema, checkpoint):
        return self.extract(window, schema)


class BoundaryAdapter(BoundaryDecoder):
    def __init__(self, directory, verified_config, read_weights):
        if not runtime_available():
            raise EngineError(HELP, "model_unavailable")
        os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
        try:
            import torch
            from gliner2 import BoundaryExtractor, ExtractorConfig
            from transformers import AutoTokenizer, DebertaV2Config, DebertaV2Model
        except (ImportError, OSError):
            raise EngineError(HELP, "model_unavailable") from None

        try:
            torch.set_num_threads(2)
            config = ExtractorConfig.from_dict(verified_config("config.json"))
            encoder = DebertaV2Config.from_dict(verified_config("encoder_config/config.json"))
            # Supply native architecture and a verified local tokenizer explicitly.
            # AutoExtractor's released encoder loader opts into remote code.
            tokenizer = AutoTokenizer.from_pretrained(str(directory), local_files_only=True,
                                                      trust_remote_code=False, extra_special_tokens={})
            self.model = BoundaryExtractor(config, encoder_config=encoder, tokenizer=tokenizer, load_encoder=False)
            self.model.encoder = DebertaV2Model(encoder)
            self.model.encoder.resize_token_embeddings(len(self.model.processor.tokenizer))
            self.model.load_state_dict(read_weights(), strict=True)
            self.model.eval()
            # The reference API's default collator substitutes a dummy on preprocessing failures.
            self.model._inference_collator = self.collate
        except (EngineError, MemoryError):
            raise
        except Exception:
            raise EngineError("The pinned GLiNER boundary model could not load.", "invalid_model") from None

    def collate(self, records):
        batch = self.model.processor.collate_fn_inference(records, architecture="boundary",
                                                          error_policy="raise")
        if batch.input_ids.shape[1] > ENCODER_TOKENS:
            raise EngineError("The GLiNER window exceeded its encoded token budget. Detection did not complete.",
                              "incomplete")
        return batch

    def extract(self, window, schema):
        return self.model.extract_entities(window, schema, threshold=.50, overlap_policy="all",
                                           include_confidence=True, include_spans=True)


def boundary_spans(output, window, offset, schema):
    entities = output.get("entities") if isinstance(output, dict) else None
    if not isinstance(entities, dict) or entities.keys() != schema.keys():
        raise EngineError("GLiNER returned an incomplete entity schema.", "incomplete")
    for category in schema:
        hits = entities[category]
        if not isinstance(hits, list):
            raise EngineError("GLiNER returned invalid span data.", "invalid_model")
        for hit in hits:
            if not isinstance(hit, dict):
                raise EngineError("GLiNER returned invalid span data.", "invalid_model")
            first, last, score = hit.get("start"), hit.get("end"), hit.get("confidence")
            if (type(first) is not int or type(last) is not int or not 0 <= first < last <= len(window)
                    or type(score) not in (int, float) or not isfinite(score) or not 0 <= score <= 1
                    or hit.get("text") != window[first:last]):
                raise EngineError("GLiNER returned an invalid original-source span.", "invalid_model")
            yield {"start": offset + first, "end": offset + last, "text": hit["text"],
                   "entity_type": category, "confidence": float(score), "source": "local boundary model",
                   "native_labels": [category]}
