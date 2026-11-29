#!/usr/bin/env python3
"""Reproduce the private Phase 4 semantic NER recipe and verify a local ONNX export."""
import argparse
from collections import defaultdict
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
from shutil import copyfile, disk_usage
from time import monotonic

from realworld import digest, private_directory, write_json
from realworld_metrics import GOLD_MAPS
from veil_engine.service import offline

SEED = 42691
WINDOW, STRIDE = 256, 32
LABELS = ["O", "B-LOCATION", "I-LOCATION", "B-ORGANIZATION", "I-ORGANIZATION", "B-PERSON", "I-PERSON"]
BASE_REVISION = "033028575b040790aef3064b2a045245ee54d238"
CLOUD_COHORT = "bd0f79e89c25ab1f2fb90fede308945f543e5fbf7fe91b20adbf98eddbcefb2a"
TRAIN_COHORT = "70dc68789d2087ad328dc37c7858e10103375167b768fd87fa1b116baa6ab3ac"
BASE_FILES = {
    "config.json": "524195c495314452b09b47fa45986eb5d696216b20743f8a53742a9e42e97aff",
    "tokenizer.json": "0a5069feab370ece9f452dcda41c0ba2c216eebf6cb49b06893698f53cdc2b0b",
    "tokenizer_config.json": "ea349495764b24570b4560fe2e4a557e5c0a47e6bce782c2409b1d6445cf8633",
    "special_tokens_map.json": "baec30ea10906f16adb8c18af7a34023002c1746542612b8b41c9f09e1351351",
    "LICENSE": "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
    "NOTICE": "b6b413257481107091c85161f036f62af71e3ebb67cff0d597bb8c7dde3597d9",
    "model.safetensors": "dcc15a46c5407c28ff0c280a4bfcd6ea5cc36f20418f80c137cfbacec8741664",
}
PROBES = ["🧪 Mira Vale met Nova Guild in Boston.", "Nadia écrit à Paris.",
          "María viaja desde Córdoba.", "🧪 وصلَ سامـر إلى بَيْرُوت\u200f.",
          "ordinary words " * 320 + "Mira Vale visited Lyon.", "12 × 7 = 84."]


def training_rows(path):
    cloud, train = sha256(), sha256()
    texts, groups, ids = defaultdict(set), defaultdict(set), set()
    chosen = []
    with path.open("rb") as stream:
        for raw in stream:
            row = json.loads(raw)
            if row["id"] in ids:
                raise ValueError("The frozen corpus has duplicate IDs")
            ids.add(row["id"])
            if row["suite"] != "tab":
                cloud.update(raw)
            role = row["role"]
            texts[sha256(row["text"].encode()).digest()].add(role)
            groups[row["cluster"]].add(role)
            if role == "train":
                train.update(raw)
                chosen.append(row)
    if (cloud.hexdigest(), train.hexdigest(), len(chosen)) != (CLOUD_COHORT, TRAIN_COHORT, 2580):
        raise ValueError("Use the exact frozen Phase 4 academic cohort")
    if any("train" in roles and len(roles) > 1 for index in (texts, groups) for roles in index.values()):
        raise ValueError("Training overlaps another split")
    return chosen


def token_targets(row, offsets):
    aliases = GOLD_MAPS["ner"]
    gold = [(s["start"], s["end"], aliases[s["type"]]) for s in row["gold"] if s["type"] in aliases]
    previous, targets = None, []
    for start, end in offsets:
        if start == end:
            targets.append(-100)
            continue
        ranked = [(a, b, label) for a, b, label in gold if a < end and b > start]
        current = max(ranked, key=lambda span: min(span[1], end) - max(span[0], start), default=None)
        tag = ("I-" if current == previous else "B-") + current[2] if current else "O"
        targets.append(LABELS.index(tag))
        previous = current
    return targets


def encode(tokenizer, rows, torch):
    encoded = tokenizer([row["text"] for row in rows], truncation=True, max_length=WINDOW, stride=STRIDE,
                        padding="max_length", return_overflowing_tokens=True, return_offsets_mapping=True)
    offsets = encoded.pop("offset_mapping")
    mapping = encoded.pop("overflow_to_sample_mapping")
    labels = [token_targets(rows[index], off) for index, off in zip(mapping, offsets, strict=True)]
    return tuple(torch.tensor(values) for values in (encoded["input_ids"], encoded["attention_mask"], labels))


def train(args, torch, model, inputs, provenance):
    device = args.device
    cuda = device == "cuda"
    batch = 8 if cuda else 2
    model = model.to(device)
    optimizer = torch.optim.AdamW([{"params": model.encoder.parameters(), "lr": 2e-5},
                                   {"params": model.head.parameters(), "lr": 1e-4}], weight_decay=.01)
    scaler = torch.amp.GradScaler("cuda", enabled=cuda)
    checkpoint = args.output / "checkpoint.pt"
    losses, start_epoch = [], 0
    if checkpoint.exists():
        if not args.resume:
            raise ValueError("Use --resume for the local checkpoint")
        saved = torch.load(checkpoint, map_location="cpu", weights_only=True)
        if saved["provenance"] != provenance:
            raise ValueError("Checkpoint provenance differs")
        model.load_state_dict(saved["model"])
        optimizer.load_state_dict(saved["optimizer"])
        scaler.load_state_dict(saved["scaler"])
        torch.set_rng_state(saved["rng"])
        if cuda:
            torch.cuda.set_rng_state_all(saved["cuda_rng"])
        losses, start_epoch = saved["losses"], len(saved["losses"])
        del saved
    for epoch in range(start_epoch, 1 if args.smoke else 3):
        started = monotonic()
        model.train()
        epoch_losses = []
        for indices in torch.randperm(len(inputs[0])).split(batch):
            ids, mask, labels = (tensor[indices] for tensor in inputs)
            width = int(mask.sum(dim=1).max())
            ids, mask, labels = [tensor[:, :width].to(device) for tensor in (ids, mask, labels)]
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast("cuda", dtype=torch.float16, enabled=cuda):
                logits = model(ids, mask)
                loss = torch.nn.functional.cross_entropy(logits.flatten(0, 1), labels.flatten(), ignore_index=-100)
            if not torch.isfinite(loss):
                raise ValueError("Non-finite training loss")
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(optimizer)
            scaler.update()
            epoch_losses.append(float(loss.detach()))
        losses.append(sum(epoch_losses) / len(epoch_losses))
        print({"epoch": epoch + 1, "loss": losses[-1], "seconds": round(monotonic() - started, 2)}, flush=True)
        if not args.smoke:
            tmp = checkpoint.with_suffix(".tmp")
            torch.save({"model": model.state_dict(), "optimizer": optimizer.state_dict(),
                        "scaler": scaler.state_dict(), "rng": torch.get_rng_state(),
                        "cuda_rng": torch.cuda.get_rng_state_all() if cuda else [],
                        "losses": losses, "provenance": provenance}, tmp)
            tmp.replace(checkpoint)
    return model.cpu().eval(), losses


def export(args, torch, model, tokenizer, provenance):
    import numpy as np
    from veil_engine.components import Request
    from veil_engine.model_import import install_local
    from veil_engine.model_store import Store
    from veil_engine.runtime import ModelSessions
    from veil_engine.token_decoding import TokenDecoding

    bundle = args.output / "local-bundle"
    bundle.mkdir(mode=0o700, exist_ok=False)
    copyfile(args.base / "LICENSE", bundle / "LICENSE")
    copyfile(args.base / "NOTICE", bundle / "NOTICE.txt")
    tokenizer.backend_tokenizer.save(str(bundle / "tokenizer.json"))
    graph = bundle / "model.onnx"
    sample = tokenizer(PROBES[0], return_tensors="pt")
    with torch.inference_mode():
        torch.onnx.export(model, (sample["input_ids"], sample["attention_mask"]), str(graph),
                          dynamo=False, opset_version=18, input_names=["input_ids", "attention_mask"],
                          output_names=["logits"], dynamic_axes={
                              "input_ids": {0: "batch", 1: "tokens"}, "attention_mask": {0: "batch", 1: "tokens"},
                              "logits": {0: "batch", 1: "tokens"}})
    metadata = {"schema": 1, "name": "Veil semantic NER (local research only)",
                "version": "phase4-reproduction-v1", "license": "Academic reproduction. Distribution pending.",
                "files": {p.name: digest(p) for p in bundle.iterdir()},
                "adapters": [{"adapter": "onnx-token-v1", "model": graph.name, "tokenizer": "tokenizer.json",
                              "languages": ["en", "fr", "es", "ar"], "labels": LABELS,
                              "max_length": WINDOW, "stride": STRIDE, "min_confidence": 0.0}]}
    write_json(bundle / "veil-model.json", metadata)
    store = Store(args.output / "verification-library")
    installed = install_local(store, bundle)
    loaded = ModelSessions().load(store, installed["id"])
    adapter = next(iter(loaded.adapters.values()))
    max_error, windows = 0., 0
    for text in PROBES:
        request = Request(text, "en", frozenset(GOLD_MAPS["ner"].values()), [],
                          lambda: None, lambda fn, *params: fn(*params))
        encoded = adapter.tokenizer.encode(text)
        for encoding in (encoded, *encoded.overflowing):
            ids = np.array([encoding.ids], dtype=np.int64)
            mask = np.array([encoding.attention_mask], dtype=np.int64)
            actual, = adapter.session.run(["logits"], {"input_ids": ids, "attention_mask": mask})
            with torch.inference_mode():
                expected = model(torch.from_numpy(ids), torch.from_numpy(mask)).numpy()
            np.testing.assert_allclose(actual, expected, rtol=3e-4, atol=3e-4)
            if not np.array_equal(actual.argmax(-1), expected.argmax(-1)):
                raise ValueError("ONNX argmax parity failed")
            max_error = max(max_error, float(np.max(np.abs(actual - expected))))
            windows += 1
        spans = loaded.detect(request, TokenDecoding(mode="constrained", min_confidence=0))
        if any(not 0 <= s["start"] < s["end"] <= len(text) or s["text"] != text[s["start"]:s["end"]]
               for s in spans):
            raise ValueError("The engine returned invalid source offsets")
    write_json(args.output / "export-verification.json", {**provenance, "parity_windows": windows,
                                                        "max_logit_error": max_error,
                                                        "artifact_sha256": metadata["files"]})
    print({"parity_windows": windows, "max_logit_error": max_error}, flush=True)


def main(args):
    import numpy as np
    import torch
    from transformers import AutoModel, AutoTokenizer

    os.umask(0o077)
    if args.output.resolve().is_relative_to(args.base.resolve()):
        raise ValueError("Use a results folder outside the pinned base")
    private_directory(args.output)
    required = BASE_FILES.keys() - ({"model.safetensors"} if args.prepare_only else set())
    if any(digest(args.base / name) != BASE_FILES[name] for name in required):
        raise ValueError("The pinned Horizon base artifacts differ")
    if not args.prepare_only and not args.smoke and not args.academic_reproduction:
        raise ValueError("Training requires explicit permission for private academic reproduction")
    if args.smoke:
        rows = [{"text": PROBES[0], "gold": [{"start": 2, "end": 11, "type": "PERSON"}]},
                {"text": PROBES[3], "gold": []}]
    else:
        rows = training_rows(args.cohort)
    offline()
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    torch.set_num_threads(args.threads)
    tokenizer = AutoTokenizer.from_pretrained(args.base, use_fast=True, trust_remote_code=False, local_files_only=True)
    tokenizer.padding_side = "right"
    inputs = encode(tokenizer, rows, torch)
    windows = len(inputs[0])
    if not args.smoke and windows != 2604:
        raise ValueError("The frozen training recipe should produce 2,604 windows")
    provenance = {"base_revision": BASE_REVISION, "base_files": BASE_FILES, "training_rows": len(rows),
                  "training_windows": windows, "seed": SEED, "device": args.device, "smoke": args.smoke,
                  "cloud_cohort_sha256": None if args.smoke else CLOUD_COHORT,
                  "train_sha256": None if args.smoke else TRAIN_COHORT,
                  "versions": {name: version(name) for name in ("transformers", "torch", "numpy", "tokenizers")}}
    write_json(args.output / "training-manifest.json", provenance)
    print({"rows": len(rows), "windows": windows}, flush=True)
    if args.prepare_only:
        return
    if args.device == "cuda" and not torch.cuda.is_available():
        raise ValueError("CUDA is unavailable. Choose a CUDA environment or --device cpu.")
    if disk_usage(args.output).free < 5 * 1024**3:
        raise ValueError("Training and export need at least 5 GiB free.")

    class SemanticNER(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.encoder = AutoModel.from_pretrained(args.base, trust_remote_code=False, local_files_only=True,
                                                    use_safetensors=True, attn_implementation="eager")
            self.encoder.config.reference_compile = False
            self.dropout = torch.nn.Dropout(.1)
            self.head = torch.nn.Linear(self.encoder.config.hidden_size, len(LABELS))

        def forward(self, input_ids, attention_mask):
            hidden = self.encoder(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
            return self.head(self.dropout(hidden))

    model = SemanticNER()
    parameters = sum(p.numel() for p in model.parameters())
    if parameters != 140_496_391:
        raise ValueError(f"Unexpected parameter count {parameters}")
    provenance["parameters"] = parameters
    model, losses = train(args, torch, model, inputs, provenance)
    provenance["training_loss"] = losses
    write_json(args.output / "training-manifest.json", provenance)
    if args.export:
        export(args, torch, model, tokenizer, provenance)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base", type=Path, required=True, help="pinned local Horizon encoder snapshot")
    p.add_argument("--cohort", type=Path, help="private frozen Phase 4 JSONL")
    p.add_argument("--output", type=Path, required=True, help="private experiment directory")
    p.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    p.add_argument("--threads", type=int, default=4)
    p.add_argument("--academic-reproduction", action="store_true")
    p.add_argument("--prepare-only", action="store_true")
    p.add_argument("--smoke", action="store_true", help="train one batch on two synthetic probes")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--export", action="store_true")
    flags = p.parse_args()
    if not flags.smoke and not flags.cohort:
        p.error("--cohort is required for the frozen academic recipe")
    main(flags)
