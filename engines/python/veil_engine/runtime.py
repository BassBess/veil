"""Local model runtime contracts and capability-specific ONNX adapters."""
from contextlib import ExitStack, contextmanager
import hashlib
import io
import os
import sys
from threading import RLock
from typing import Protocol
from unicodedata import category as unicode_category

from veil_engine.components import Capability, EngineError
from veil_engine.labels import group_label
from veil_engine.model_import import read_json, validate_tokenizer
from veil_engine import semantic_specs
from veil_engine.research_trace import ACTIVE, spans as trace_spans
from veil_engine.token_decoding import NativeSequence, arabic_source_view, sequence_spans

ONNX_HELP = "Install the optional ONNX dependencies from requirements-onnx.txt."


class ModelRuntime(Protocol):
    def open(self, graph: bytes): ...


class OnnxRuntime:
    def __init__(self, *, intra_op_threads=2):
        self.intra_op_threads = intra_op_threads

    def open(self, graph):
        # Set the opt-out before importing ORT so its native uploader never initializes.
        os.environ["ORT_DISABLE_TELEMETRY"] = "1"
        try:
            import onnx
            import onnxruntime as ort
            ort.disable_telemetry_events()
        except (ImportError, OSError):
            raise EngineError(ONNX_HELP, "model_unavailable") from None

        def validate(message):
            if isinstance(message, onnx.TensorProto) and (message.external_data or message.data_location):
                raise EngineError("ONNX external tensor data is unsupported.")
            if isinstance(message, (onnx.NodeProto, onnx.OperatorSetIdProto)):
                if message.domain not in ("", "ai.onnx", "ai.onnx.ml"):
                    raise EngineError("ONNX custom operators are unsupported.")
            for field, value in message.ListFields():
                if field.message_type:
                    for child in value if field.is_repeated else (value,):
                        validate(child)

        try:
            model = onnx.load_model_from_string(graph)
            if model.functions or model.training_info:
                raise EngineError("ONNX local functions and training graphs are unsupported.")
            validate(model)
            del model
            options = ort.SessionOptions()
            options.intra_op_num_threads = self.intra_op_threads
            options.inter_op_num_threads = 1
            options.log_severity_level = 4
            return ort.InferenceSession(graph, sess_options=options, providers=["CPUExecutionProvider"])
        except EngineError:
            raise
        except MemoryError:
            raise
        except Exception:
            raise EngineError("The local ONNX runtime could not open this graph.", "invalid_model") from None


class LogitAdapter:
    def __init__(self, spec, graph, tokenizer_json, runtime):
        try:
            import numpy as np
            from tokenizers import Tokenizer
        except ImportError:
            raise EngineError(ONNX_HELP) from None
        self.np = np
        self.spec = spec
        validate_tokenizer(tokenizer_json)
        try:
            self.tokenizer = Tokenizer.from_str(tokenizer_json.decode("utf-8"))
            self.tokenizer.no_padding()
            self.tokenizer.no_truncation()
        except Exception:
            raise EngineError("The tokenizer must be a compatible tokenizer.json.") from None
        self.session = runtime.open(graph)
        self.labels = spec["labels"]
        self.native_labels = spec.get("native_labels")
        self.dtypes = {}
        inputs = {tensor.name: tensor for tensor in self.session.get_inputs()}
        if set(inputs) != set(spec["inputs"].values()):
            raise EngineError("ONNX input names do not match the adapter descriptor.")
        integer_types = {"tensor(int64)": np.int64, "tensor(int32)": np.int32}
        for key, name in spec["inputs"].items():
            tensor = inputs[name]
            shape = tensor.shape
            if not shape or len(shape) != 2 or (isinstance(shape[0], int) and shape[0] != 1):
                raise EngineError("ONNX inputs must accept batch size one and token sequences.")
            if tensor.type not in integer_types or isinstance(shape[1], int):
                raise EngineError("ONNX inputs must use dynamic token axes with int32 or int64 tensors.")
            self.dtypes[key] = integer_types[tensor.type]
        output = next((item for item in self.session.get_outputs() if item.name == spec["output"]), None)
        rank = 3 if spec["capability"] == Capability.DETECT else 2
        if (output is None or output.type not in ("tensor(float)", "tensor(float16)", "tensor(double)")
                or not output.shape or len(output.shape) != rank
                or (isinstance(output.shape[-1], int) and output.shape[-1] != len(self.labels))):
            raise EngineError("ONNX logits do not match this adapter task and label map.")

    def predict(self, encoding, observe=None):
        np = self.np
        values = {"input_ids": encoding.ids, "attention_mask": encoding.attention_mask,
                  "token_type_ids": encoding.type_ids}
        if not encoding.ids or len(encoding.ids) > self.spec["max_length"]:
            raise EngineError("A token sequence exceeds the model adapter limit.")
        try:
            feed = {name: np.asarray([values[key]], dtype=self.dtypes[key])
                    for key, name in self.spec["inputs"].items()}
            logits, = self.session.run([self.spec["output"]], feed)
        except MemoryError:
            raise
        except Exception:
            raise EngineError("A local ONNX model failed during inference.") from None
        expected = ((1, len(encoding.ids), len(self.labels)) if self.spec["capability"] == Capability.DETECT
                    else (1, len(self.labels)))
        if logits.shape != expected or not np.isfinite(logits).all():
            raise EngineError("The model returned invalid ONNX logits.")
        scores = np.exp(logits[0].astype(np.float64) - logits[0].max(axis=-1, keepdims=True))
        scores /= scores.sum(axis=-1, keepdims=True)
        labels, confidence = scores.argmax(axis=-1), scores.max(axis=-1)
        if observe is not None:
            observe(labels, confidence, scores)
        return labels, confidence


class TokenAdapter(LogitAdapter):
    def __init__(self, *args):
        super().__init__(*args)
        available = self.spec["max_length"] - self.tokenizer.num_special_tokens_to_add(False)
        if available <= self.spec["stride"]:
            raise EngineError("The token overlap leaves no room for model input.")
        self.tokenizer.enable_truncation(max_length=self.spec["max_length"], stride=self.spec["stride"])
        probe = self.tokenizer.encode("Veil checks fictional text.")
        if not any(end > start for start, end in probe.offsets):
            raise EngineError("The tokenizer did not produce usable offsets.")
        self.predict(probe)

    def detect(self, request, decoding=None):
        if not request.text.strip():
            return []
        if decoding and decoding.normalize_arabic and request.language == "ar":
            model_text, source_map = arabic_source_view(request.text)
        else:
            model_text, source_map = request.text, None
        request.checkpoint()
        encoded = self.tokenizer.encode(model_text)
        sequence = NativeSequence(self.np, self.native_labels or self.labels) if decoding else None
        spans = []
        trace = ACTIVE.get()
        for index, window in enumerate((encoded, *encoded.overflowing)):
            offsets = window.offsets
            if source_map is not None:
                if any(not 0 <= a <= b <= len(source_map) for a, b in offsets):
                    raise EngineError("The tokenizer returned invalid normalized-text offsets.")
                offsets = [(source_map[a][0], source_map[b - 1][1]) if a < b else (0, 0)
                           for a, b in offsets]
            if sequence is None and trace is None:
                labels, confidence = request.infer(self.predict, window)
                candidates = self._decode(request, window, labels, confidence)
            else:
                observed = []

                def observe(labels, confidence, probabilities):
                    if trace is not None:
                        self._trace_window(trace, request, window, index, labels, confidence,
                                           probabilities, offsets=offsets)
                    if sequence is not None:
                        observed.extend(self._decode_sequence(request, window, offsets,
                                                              probabilities, sequence, decoding))

                labels, confidence = request.infer(self.predict, window, observe)
                candidates = observed if sequence is not None else self._decode(request, window, labels, confidence)
            for candidate in candidates:
                trimmed = trim_token_span(request.text, candidate)
                if trace is not None:
                    trace_spans("mapped_decoded", [candidate])
                if trimmed is not None:
                    spans.append(trimmed)
                elif trace is not None:
                    trace.add("adapter_rejected", candidate["start"], candidate["end"],
                              category=candidate["entity_type"], reason="trimmed_empty", window=index)
        if trace is not None:
            trace_spans("adapter_retained", spans)
        return spans

    def _trace_window(self, trace, request, window, index, labels, confidence, distribution, *, offsets=None):
        # Use native groups before mapping. Build the best non-O alternative
        # without copying or retaining the probability matrix past this call.
        native = [group_label(label, True) for label in (self.native_labels or self.labels)]
        sensitive = [i for i, (_, group) in enumerate(native) if group != "O"]
        best_alternative = distribution[:, sensitive].argmax(axis=-1) if sensitive else None
        active = None

        def emit_native(span):
            start, end, group, label, score, reason = span
            trace.add("native_decoded", start, end, category=self.labels[label].partition("-")[2] or None,
                      native=label, score=score, reason=reason, window=index)

        for pos, ((start, end), special, word, label, score) in enumerate(zip(
                window.offsets if offsets is None else offsets, window.special_tokens_mask,
                window.word_ids, labels, confidence, strict=True)):
            label, score = int(label), float(score)
            marker, group = native[label]
            category = self.labels[label].partition("-")[2] or None
            alternative = sensitive[best_alternative[pos]] if best_alternative is not None else None
            invalid = not 0 <= start < end <= len(request.text)
            reason = ("special" if special else "empty" if start == end else "invalid_offset" if invalid
                      else "native_O" if group == "O" else "ignored_mapping" if category is None
                      else "disabled_category" if category not in request.entities
                      else "below_threshold" if score < self.spec["min_confidence"] else "accepted")
            trace.add("token", start, end, category=category, native=label, score=score, reason=reason,
                      position=pos, word=word, window=index, alternative=alternative,
                      alternative_score=float(distribution[pos, alternative]) if alternative is not None else None,
                      alternative_category=self.labels[alternative].partition("-")[2] or None
                      if alternative is not None else None)
            if special or invalid or group == "O":
                if active:
                    emit_native(active)
                    active = None
                continue
            if (active and marker in {"I", "L"} and active[2] == group
                    and (start <= active[1] or request.text[active[1]:start].isspace())):
                active = (active[0], max(active[1], end), group, active[3], min(score, active[4]), active[5])
            else:
                if active:
                    emit_native(active)
                orphan = marker in {"I", "L"} and (self.native_labels or self.labels)[label].upper().startswith(
                    ("I-", "L-", "E-", "I_", "L_", "E_"))
                active = (start, end, group, label, score, "orphan_start" if orphan else None)
            if marker in {"L", "U"}:
                emit_native(active)
                active = None
        if active:
            emit_native(active)

    def _decode_sequence(self, request, window, offsets, probabilities, sequence, options):
        indices = [i for i, ((start, end), special) in
                   enumerate(zip(offsets, window.special_tokens_mask, strict=True))
                   if not special and start != end]
        if not indices:
            return
        positions = [offsets[i] for i in indices]
        if any(not 0 <= start < end <= len(request.text) for start, end in positions):
            raise EngineError("The tokenizer returned invalid original-text offsets.")
        probabilities = probabilities[indices]
        labels = sequence.select(probabilities, options)
        confidence = probabilities[self.np.arange(len(indices)), labels]
        for region in sequence_spans(request.text, positions, labels, confidence, sequence.tags):
            start, _, label, _ = region[0]
            _, _, category = self.labels[label].partition("-")
            score = min(token[3] for token in region)
            if category in request.entities and score >= options.min_confidence:
                item = span(request.text, start, max(token[1] for token in region), category, score)
                if self.native_labels:
                    item["native_labels"] = list(dict.fromkeys(self.native_labels[token[2]] for token in region))
                yield item

    def _decode(self, request, window, labels, scores):
        active = None
        for (start, end), special, label, score in zip(window.offsets, window.special_tokens_mask,
                                                      labels, scores, strict=True):
            marker, _, category = self.labels[label].partition("-")
            if special or start == end or category not in request.entities or score < self.spec["min_confidence"]:
                if active:
                    yield active
                    active = None
                continue
            if not 0 <= start < end <= len(request.text):
                raise EngineError("The tokenizer returned invalid original-text offsets.")
            if (active and marker in {"I", "L"} and category == active["entity_type"]
                    and (start <= active["end"] or request.text[active["end"]:start].isspace())):
                active["end"] = max(active["end"], end)
                active["text"] = request.text[active["start"]:active["end"]]
                active["confidence"] = min(active["confidence"], float(score))
                if self.native_labels and self.native_labels[label] not in active["native_labels"]:
                    active["native_labels"].append(self.native_labels[label])
            else:
                if active:
                    yield active
                active = span(request.text, start, end, category, score)
                if marker in {"I", "L"}:
                    active["requires_review"] = True
                if self.native_labels:
                    active["native_labels"] = [self.native_labels[label]]
            if marker in {"L", "U"}:
                yield active
                active = None
        if active:
            yield active


class ContextAdapter(LogitAdapter):
    def __init__(self, *args):
        super().__init__(*args)
        self.predict(self.encode("Fictional Name", "A fictional example."))

    def encode(self, candidate, context):
        pair = self.spec["context_input"] == "pair"
        if len(self.tokenizer.encode(candidate, "" if pair else None).ids) > self.spec["max_length"]:
            raise EngineError("A contextual candidate exceeds the model token limit.")
        while True:
            encoded = self.tokenizer.encode(candidate, context if pair else None)
            if len(encoded.ids) <= self.spec["max_length"]:
                return encoded
            context = context[len(context) // 4 + 1: -(len(context) // 4 + 1)]

    def classify(self, request, regions):
        spans = []
        margin = self.spec["context_chars"]
        for region in regions:
            request.checkpoint()
            start, end = region["start"], region["end"]
            context = request.text[max(0, start - margin):end + margin]
            labels, scores = request.infer(self.predict, self.encode(request.text[start:end], context))
            category = self.labels[int(labels)]
            if category in request.entities and scores >= self.spec["min_confidence"]:
                item = span(request.text, start, end, category, scores)
                if self.native_labels:
                    item["native_labels"] = [self.native_labels[int(labels)]]
                spans.append(item)
        return spans


def trim_token_span(source, item):
    # Some byte-level tokenizers include a separator in the first or last token's offset.
    start, end = item["start"], item["end"]
    while start < end and source[start].isspace():
        start += 1
    while end > start and source[end - 1].isspace():
        end -= 1
    if start == end:
        return None
    while end < len(source) and unicode_category(source[end]).startswith("M"):
        end += 1
    return {**item, "start": start, "end": end, "text": source[start:end]}


def span(source, start, end, category, score):
    return {"entity_type": category, "start": start, "end": end, "text": source[start:end],
            "confidence": float(score), "source": "local model"}


FACTORIES = {"onnx-token-v1": TokenAdapter, "onnx-context-v1": ContextAdapter}


class LoadedModel:
    def __init__(self, adapters, ownership):
        self._adapters = adapters
        self._ownership = ownership
        self._lock = RLock()

    def invoke(self, capability, method, *args):
        with self._lock:
            if self._ownership is None:
                raise EngineError("This model was unloaded. Load it again and retry.", "model_unavailable")
            return getattr(self._adapters[capability], method)(*args)

    def detect(self, request, decoding=None):
        return self.invoke(Capability.DETECT, "detect", request, decoding)

    def classify(self, request, regions):
        return self.invoke(Capability.CLASSIFY, "classify", request, regions)

    @contextmanager
    def research_adapters(self):
        with self._lock:
            if self._ownership is None:
                raise EngineError("This model was unloaded.", "model_unavailable")
            yield self._adapters

    def close(self):
        with self._lock:
            if self._ownership is not None:
                self._adapters.clear()
                self._ownership.close()
                self._ownership = None

    def healthy(self):
        with self._lock:
            return self._ownership is not None and all(
                getattr(adapter, "healthy", lambda: True)() for adapter in self._adapters.values())

    def __del__(self):
        self.close()


class ModelSessions:
    """One cache for a single catalog and serial engine dispatcher."""
    def __init__(self, runtime=None, *, optional_python=None, in_process_boundary=True):
        self.loaded = {}
        self.generations = {}
        self.runtime = runtime if runtime is not None else OnnxRuntime()
        self.optional_python = optional_python
        self.in_process_boundary = in_process_boundary

    def is_loaded(self, model):
        model_id = model["id"]
        generation = model.get("generation", 0)
        loaded = self.loaded.get(model_id)
        return (loaded is not None and self.generations.get(model_id, generation) == generation
                and (not isinstance(loaded, LoadedModel) or loaded.healthy()))

    def load(self, store, model_id, checkpoint=lambda: None):
        with ExitStack() as ownership:
            ownership.enter_context(store.model_lease(model_id, checkpoint=checkpoint))
            model = store.model(model_id)
            if self.is_loaded(model):
                return self.loaded[model_id]
            self.unload(model_id)
            adapters = {}
            native = {spec["adapter"]: spec["labels"] for spec in model.get("adapter_candidates", ())
                      if "labels" in spec}
            for spec in model["adapters"]:
                checkpoint()
                factory = FACTORIES.get(spec["adapter"])
                if spec["adapter"] == semantic_specs.ADAPTER:
                    adapters[spec["capability"]] = self.boundary(store, model, ownership, checkpoint)
                elif factory:
                    adapters[spec["capability"]] = factory(
                        {**spec, "native_labels": native.get(spec["adapter"])},
                        self.read_verified(store, model, spec["model"]),
                        self.read_verified(store, model, spec["tokenizer"]), self.runtime,
                    )
                elif spec.get("capability"):
                    raise EngineError("This model requires an unavailable adapter.", "model_unavailable")
            if not adapters:
                raise EngineError("This model has no supported Veil adapter.")
            checkpoint()
            loaded = LoadedModel(adapters, ownership.pop_all())
            self.loaded[model_id] = loaded
            self.generations[model_id] = model.get("generation", 0)
            return loaded

    def unload(self, model_id):
        loaded = self.loaded.pop(model_id, None)
        self.generations.pop(model_id, None)
        if isinstance(loaded, LoadedModel):
            loaded.close()

    def close(self):
        for model_id in tuple(self.loaded):
            self.unload(model_id)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def boundary(self, store, model, ownership, checkpoint):
        if self.optional_python is not None:
            from veil_engine.optional_runtime import BoundaryProxy
            worker = BoundaryProxy(self.optional_python, store.root, model["id"], model.get("generation", 0))
            ownership.callback(worker.close)
            worker.load(checkpoint)
            return worker
        if self.in_process_boundary:
            return self.load_boundary(store, model)
        from veil_engine.semantic_runtime import HELP
        raise EngineError(HELP, "model_unavailable")

    def load_boundary(self, store, model):
        from veil_engine.semantic_runtime import BoundaryAdapter, HELP, runtime_available

        if not runtime_available():
            raise EngineError(HELP, "model_unavailable")
        files = {name: {"size": size, "sha256": sha}
                 for name, (size, sha) in semantic_specs.FILES.items()}
        if model["files"] != files:
            raise EngineError("The GLiNER boundary adapter requires the exact pinned artifact set.", "invalid_model")
        directory = store.models / model["id"]
        store.check_tree(directory, files)
        config = {name: self.read_verified(store, model, name)
                  for name in files if name != semantic_specs.WEIGHTS}
        validate_tokenizer(config["tokenizer.json"])

        def weights():
            from safetensors.torch import load, load_file
            with self.verified_stream(store, model, semantic_specs.WEIGHTS) as stream:
                if sys.platform.startswith("linux"):
                    return load_file(f"/proc/self/fd/{stream.fileno()}")
                return load(stream.read())

        return BoundaryAdapter(directory, lambda name: read_json(io.BytesIO(config[name])), weights)

    @staticmethod
    @contextmanager
    def verified_stream(store, model, name):
        entry = model["files"][name]
        directory = store.models / model["id"]
        try:
            if directory.is_symlink():
                raise EngineError("An installed model directory is unsafe.", "invalid_model")
            with store.open_model_file(model["id"], name) as stream:
                if os.fstat(stream.fileno()).st_size != entry["size"] or hashlib.file_digest(
                        stream, "sha256").hexdigest() != entry["sha256"]:
                    raise EngineError("An installed model file has changed. Repair or reinstall the model.",
                                      "invalid_model")
                stream.seek(0)
                yield stream
        except EngineError as error:
            if error.code == "invalid_model":
                raise
            raise EngineError("An installed model file is unsafe. Repair or reinstall the model.",
                              "invalid_model") from None
        except FileNotFoundError:
            raise EngineError("An installed model file is missing. Repair or reinstall the model.",
                              "model_unavailable") from None
        except OSError:
            raise EngineError("An installed model file could not be opened safely. Review or repair the model.",
                              "invalid_model") from None

    @classmethod
    def read_verified(cls, store, model, name):
        with cls.verified_stream(store, model, name) as stream:
            return stream.read()
