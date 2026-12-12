"""Pinned, local-only ONNX research adapters. No application model loader changes."""

from hashlib import file_digest
from pathlib import Path
from time import perf_counter

import numpy as np
import onnx
import onnxruntime as ort
from tokenizers import Tokenizer


ASSETS = {
    "opf": {
        "onnx/model_q4.onnx": (160219, "8f7dee8b46d096f052b359375dfba5d983cc4d18c44a783bf548615c472f8dea"),
        "onnx/model_q4.onnx_data": (917120144, "f30998e28c71c5374cc7e8b7de8f0f83e981592c0c2d652d2ad4928454dbb496"),
        "tokenizer.json": (27868174, "0614fe83cadab421296e664e1f48f4261fa8fef6e03e63bb75c20f38e37d07d3"),
    },
    "minilm": {
        "onnx/model_quint8_avx2.onnx": (118453870, "98a01d88b7de996cdea58c32ca71208c09968d143798814b2ea09d3439dc334f"),
        "tokenizer.json": (9081518, "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8"),
    },
    "yalen": {
        "model_quantized.onnx": (135138153, "1ebc91177ced827a31d5cc4fd8c461a2f1a39dda450e33b2e37467056c3f02e5"),
        "tokenizer.json": (2919460, "365be1735058e689dd4db1fe0cab05549f3283e9eb7097a053bead369e83d695"),
    },
}
REVISIONS = {
    "opf": "openai/privacy-filter@7ffa9a043d54d1be65afb281eddf0ffbe629385b",
    "minilm": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2@e8f8c211226b894fcb81acc59f3b34ba3efd5f42",
    "yalen": "YalenLabs/yalen-pii-ner-multilingual@cc290600797dac78051ecebd561a769852999d67",
}
OPF_TYPES = ("ACCOUNT_NUMBER", "ADDRESS", "DATE_TIME", "EMAIL_ADDRESS", "PERSON",
             "PHONE_NUMBER", "URL", "SECRET")
YALEN_TYPES = ("PERSON", "ORGANIZATION", "LOCATION", "MISC", "IBAN_CODE", "CREDIT_CARD",
               "PHONE_NUMBER", "EMAIL_ADDRESS", "DATE_TIME")


def verify_assets(root, assets):
    root = root.resolve(strict=True)
    for name, (size, digest) in assets.items():
        path = root / name
        if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_size != size:
            raise ValueError(f"Invalid model-owned artifact: {name}")
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Model artifact hash mismatch: {name}")
    return root


def tensors(message):
    if isinstance(message, onnx.TensorProto):
        yield message
        return
    for field, value in message.ListFields():
        if field.message_type:
            for child in value if field.is_repeated else (value,):
                yield from tensors(child)


def external_slice(tensor, owned):
    entries = [(entry.key, entry.value) for entry in tensor.external_data]
    if tensor.data_location != onnx.TensorProto.EXTERNAL:
        if entries:
            raise ValueError("Unexpected external metadata on an inline tensor")
        return
    if tensor.HasField("raw_data") or len(entries) != 3:
        raise ValueError("Ambiguous external tensor")
    values = dict(entries)
    if values.keys() != {"location", "offset", "length"} or values["location"] not in owned:
        raise ValueError("External tensor must reference an approved, graph-local artifact")
    offset, length = values["offset"], values["length"]
    if not all(value.isascii() and value.isdecimal() and len(value) <= 12 for value in (offset, length)):
        raise ValueError("Invalid external tensor slice")
    start, count = int(offset), int(length)
    if count == 0 or start + count > owned[values["location"]]:
        raise ValueError("External tensor slice exceeds the verified artifact")


class Encoder:
    def __init__(self, assets, name, threads, *, legacy_tokenizer=False):
        self.name = name
        started = perf_counter()
        root = verify_assets(assets / name, ASSETS[name])
        model_file = next(key for key in ASSETS[name] if key.endswith(".onnx"))
        model_path = root / model_file
        graph = onnx.load(model_path, load_external_data=False)
        owned = {Path(key).name: size for key, (size, _) in ASSETS[name].items()
                 if key.endswith(".onnx_data") and Path(key).parent == Path(model_file).parent}
        for tensor in tensors(graph):
            external_slice(tensor, owned)
        del graph
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(model_path), sess_options=opts,
                                            providers=["CPUExecutionProvider"])
        self.inputs = {value.name for value in self.session.get_inputs()}
        self.tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
        if not legacy_tokenizer:
            self.tokenizer.no_truncation()
            self.tokenizer.no_padding()
        self.special_ids = self.tokenizer.encode("", add_special_tokens=True).ids if name != "opf" else []
        if name != "opf" and len(self.special_ids) != 2:
            raise ValueError("Expected two single-sequence boundary tokens")
        self.cold_ms = (perf_counter() - started) * 1000

    def windows(self, text, limit, halo):
        encoded = self.tokenizer.encode(text, add_special_tokens=False)
        stride = limit - 2 * halo
        for core in range(0, len(encoded.ids), stride):
            left = max(0, core - halo)
            right = min(len(encoded.ids), core + stride + halo)
            ids = encoded.ids[left:right]
            if self.name != "opf":
                ids = [self.special_ids[0], *ids, self.special_ids[1]]
            values = np.asarray([ids], dtype=np.int64)
            feeds = {"input_ids": values, "attention_mask": np.ones_like(values),
                     "token_type_ids": np.zeros_like(values),
                     "position_ids": np.arange(len(ids), dtype=np.int64)[None, :]}
            output = self.session.run(None, {key: feeds[key] for key in self.inputs})[0][0]
            if self.name != "opf":
                output = output[1:-1]
            begin = core - left
            take = min(stride, len(output) - begin)
            offsets = encoded.offsets[core:core + take]
            valid = [i for i, (a, b) in enumerate(offsets) if 0 <= a < b <= len(text)]
            yield [offsets[i] for i in valid], output[begin:begin + take][valid]


def bioes_path(logits):
    """Maximum-score legal BIOES path under unadjusted publisher logits."""
    size = 1 + 4 * len(OPF_TYPES)
    starts = [0, *range(1, size, 4), *range(4, size, 4)]
    ends = [0, *range(3, size, 4), *range(4, size, 4)]
    allowed = np.full((size, size), -np.inf, dtype=np.float32)
    allowed[np.ix_(ends, starts)] = 0
    for first in range(1, size, 4):
        allowed[np.ix_([first, first + 1], [first + 1, first + 2])] = 0
    scores = np.full(size, -np.inf, dtype=np.float32)
    scores[starts] = logits[0, starts]
    pointers = []
    for row in logits[1:]:
        scores = scores[:, None] + allowed
        indices = scores.argmax(axis=0)
        scores = scores[indices, np.arange(size)] + row
        pointers.append(indices)
    state = ends[int(scores[ends].argmax())]
    states = [state]
    for pointer in reversed(pointers):
        state = int(pointer[state])
        states.append(state)
    return states[::-1]


def privacy_filter(encoder, text):
    windows = list(encoder.windows(text, 512, 64))
    if not windows:
        return set()
    offsets = [offset for positions, _ in windows for offset in positions]
    if not offsets:
        return set()
    predictions = set()
    start = 0
    rows = np.concatenate([logits for _, logits in windows])
    for (left, right), label in zip(offsets, bioes_path(rows), strict=True):
        if label == 0:
            continue
        class_id, kind = divmod(label - 1, 4)
        if kind in {0, 3}:
            start = left
        if kind in {2, 3}:
            add_span(predictions, text, start, right, OPF_TYPES[class_id])
    return predictions


def specialist(encoder, text):
    """Decode Yalen's published BIO labels without bridging an outside token."""
    predictions = set()
    active = None
    start = end = 0
    for offsets, logits in encoder.windows(text, 384, 48):
        for (left, right), tag in zip(offsets, logits.argmax(axis=1), strict=True):
            label = YALEN_TYPES[(tag - 1) // 2] if tag else None
            continues = active and active == label and tag % 2 == 0
            if active and not continues:
                add_span(predictions, text, start, end, active)
            if label:
                if continues:
                    end = max(end, right)
                else:
                    start, end = left, right
            active = label
    if active:
        add_span(predictions, text, start, end, active)
    return predictions


def add_span(spans, text, start, end, label):
    value = text[start:end]
    start += len(value) - len(value.lstrip())
    end -= len(value) - len(value.rstrip())
    if start < end:
        spans.add((start, end, label))
