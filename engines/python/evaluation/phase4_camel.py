#!/usr/bin/env python3
"""Convert the pinned CAMeLBERT MSA specialist to a local Arabic-only Veil bundle."""
import argparse
import json
import os
from pathlib import Path
from shutil import copyfile, disk_usage
from time import monotonic

from realworld import digest, private_directory, write_json
from veil_engine.components import Request
from veil_engine.model_import import install_local
from veil_engine.model_store import Store
from veil_engine.runtime import ModelSessions
from veil_engine.service import offline
from veil_engine.token_decoding import TokenDecoding

REVISION = "54e2905e7c756883b00877cd48ed710a304af0d1"
FILES = {
    "pytorch_model.bin": "6bb57947c055feedfb765d3b82f2ae5efbf7c01be6bc289b9e51968d1bb51920",
    "vocab.txt": "1df5f8da6ad6c56153c7a974c0b149bb7a0a6e332bcfa795c99deee6c1136ce2",
    "config.json": "ee69edfcdab0148af49a85cf6ab687415b32e233b420911d7db32811a1a6c1f1",
    "special_tokens_map.json": "303df45a03609e4ead04bc3dc1536d0ab19b5358db685b6f3da123d05ec200e3",
    "tokenizer_config.json": "73f5e97ab29042bac49dc96f7b8a7a790994509bbd2fe3e9cd4f59affc46c2ce",
    "README.md": "bfb965228f9e2e4a3f513dd875a633824054f81fd2a8d9b936280d725015cfd1",
}
PROBES = ["🧪 وصلت ليلى منصور إلى بيروت. قدّمت شركة شروق الأفق التقرير.",
          "بقيت النسخة على الطاولة. " * 115 + "🧪 وصلَ سامـر إلى بَيْرُوت\u200f."]
INPUTS = ("input_ids", "attention_mask", "token_type_ids")


def convert(source, destination):
    os.umask(0o077)
    if destination.resolve().is_relative_to(source.resolve()):
        raise ValueError("Keep the output outside the pinned source")
    private_directory(destination)
    if disk_usage(destination).free < 2 * 1024**3:
        raise ValueError("Conversion and verification need at least 2 GiB free")
    if any(digest(source / name) != sha for name, sha in FILES.items()):
        raise ValueError("CAMeLBERT input files differ from the pinned vendor snapshot")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", TORCH_FORCE_WEIGHTS_ONLY_LOAD="1")
    offline()
    import numpy as np
    import torch
    from transformers import BertConfig, BertForTokenClassification, BertTokenizerFast

    torch.set_num_threads(2)
    config = BertConfig.from_json_file(source / "config.json")
    model, loading = BertForTokenClassification.from_pretrained(
        source, config=config, local_files_only=True, weights_only=True, use_safetensors=False,
        output_loading_info=True, attn_implementation="eager")
    if loading["missing_keys"] or loading["mismatched_keys"] or loading["error_msgs"]:
        raise ValueError("The pinned checkpoint did not initialize the expected classifier")
    model.eval()
    tok = BertTokenizerFast.from_pretrained(source, local_files_only=True)

    class Logits(torch.nn.Module):
        def __init__(self, classifier):
            super().__init__()
            self.classifier = classifier

        def forward(self, input_ids, attention_mask, token_type_ids):
            return self.classifier(input_ids, attention_mask=attention_mask, token_type_ids=token_type_ids).logits

    graph_model = Logits(model).eval()
    bundle = destination / "bundle"
    bundle.mkdir(mode=0o700)
    copyfile(source / "README.md", bundle / "README.md")
    tok.backend_tokenizer.save(str(bundle / "tokenizer.json"))
    graph = bundle / "model.onnx"
    sample = tok(PROBES[0], return_tensors="pt")
    with torch.inference_mode():
        torch.onnx.export(graph_model, tuple(sample[key] for key in INPUTS), str(graph), opset_version=18,
                          dynamo=False, input_names=list(INPUTS), output_names=["logits"],
                          dynamic_axes={name: {0: "batch", 1: "tokens"} for name in (*INPUTS, "logits")})
    files = {p.name: digest(p) for p in bundle.iterdir()}
    manifest = {
        "schema": 1, "name": "CAMeLBERT MSA NER (local conversion)", "version": REVISION,
        "license": "Apache-2.0", "files": files,
        "adapters": [{"adapter": "onnx-token-v1", "model": graph.name, "tokenizer": "tokenizer.json",
                      "labels": [config.id2label[i] for i in range(config.num_labels)],
                      "label_map": {"LOC": "LOCATION", "ORG": "ORGANIZATION", "PERS": "PERSON", "MISC": "@ignore"},
                      "languages": ["ar"], "inputs": {key: key for key in INPUTS},
                      "max_length": 512, "stride": 64, "min_confidence": .5}],
    }
    write_json(bundle / "veil-model.json", manifest)
    library = Store(destination / "library")
    installed = install_local(library, bundle)
    started = monotonic()
    loaded = ModelSessions().load(library, installed["id"])
    init_ms = round((monotonic() - started) * 1000, 3)
    adapter = next(iter(loaded.adapters.values()))
    max_error, windows = 0., 0
    span_counts = []
    for text in PROBES:
        encoded = adapter.tokenizer.encode(text)
        for window in (encoded, *encoded.overflowing):
            feed = {key: np.array([values], dtype=np.int64) for key, values in
                    zip(INPUTS, (window.ids, window.attention_mask, window.type_ids), strict=True)}
            outputs, = adapter.session.run(["logits"], feed)
            with torch.inference_mode():
                expected = graph_model(*(torch.from_numpy(feed[key]) for key in INPUTS)).numpy()
            np.testing.assert_allclose(outputs, expected, atol=3e-4, rtol=3e-4)
            if not np.array_equal(outputs.argmax(-1), expected.argmax(-1)):
                raise ValueError("CAMeLBERT ONNX argmax differs")
            max_error = max(max_error, float(np.max(np.abs(outputs - expected))))
            windows += 1
        request = Request(text, "ar", frozenset({"PERSON", "ORGANIZATION", "LOCATION"}), [],
                          lambda: None, lambda operation, *args: operation(*args))
        spans = loaded.detect(request, TokenDecoding(mode="constrained", min_confidence=.25, outside_bias=-.5))
        if any(not 0 <= s["start"] < s["end"] <= len(text) or text[s["start"]:s["end"]] != s["text"]
               for s in spans):
            raise ValueError("CAMeLBERT offset smoke failed")
        span_counts.append(len(spans))
    if not span_counts[0]:
        raise ValueError("CAMeLBERT returned no spans on the short positive probe")
    report = {"revision": REVISION, "license": manifest["license"], "source_hashes": FILES,
              "files": installed["files"], "id": installed["id"],
              "init_ms": init_ms, "parity_windows": windows, "max_logit_error": max_error,
              "probe_span_counts": span_counts}
    write_json(destination / "verification.json", report)
    print(json.dumps({"init_ms": init_ms, "parity_windows": windows, "max_logit_error": max_error}), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    convert(args.source, args.output)
