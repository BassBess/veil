"""Opt-in, append-only Veil profile for the offline Phase 7.5 model."""
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path
import math
import re
import unicodedata

import numpy as np

from evaluation.semantic_cohorts import digest
from evaluation.semantic_models import Encoder
from learning import joint_scores, structured
from mask_head import checked, design
from prepare import WINDOW
from veil_engine.components import Capability, EngineError
from veil_engine.profiles import validate_profile

COMPONENT = "mask-head-phase75"
REVIEW = "INDIRECT_IDENTIFIER"
TYPING = {"PERSON": "PERSON", "LOCATION": "LOCATION", "ORGANIZATION": "ORGANIZATION",
          "DATE_TIME": "DATE_TIME", "CODE": "ID_NUMBER"}
FEATURE_GROUPS = {"margin": 3, "agreement": 6, "boundary": 11, "context": 15, "repeat": 16}
REPEAT_CAP = 3


@dataclass(frozen=True)
class Proposal:
    start: int
    end: int
    first: int
    last: int


def word_character(char):
    return char.isalnum() or char == "_" or unicodedata.category(char).startswith("M")


def head_scores(x, head):
    weights, bias = head
    return x @ weights + bias


def decode(text, offsets, logits, cutoff):
    if len(offsets) == len(logits) == 0:
        return []
    starts, ends = checked(offsets, len(text))
    if logits.shape != starts.shape or not np.isfinite(logits).all() or not math.isfinite(cutoff):
        raise ValueError("Invalid Phase 7.5 token scoring")
    proposals = []
    for index in np.flatnonzero(logits >= cutoff):
        a, b = int(starts[index]), int(ends[index])
        previous = proposals[-1] if proposals else None
        is_adjacent = previous is not None and previous.last == index
        end = previous.end if previous else 0
        gap = text[end:a] if is_adjacent else ""
        if previous and (a <= end or (is_adjacent and 0 < len(gap) <= 3 and not gap.strip(" \t"))):
            proposals[-1] = Proposal(previous.start, max(end, b), previous.first, int(index) + 1)
        else:
            proposals.append(Proposal(a, b, int(index), int(index) + 1))
    return proposals


def features(text, spans, first, second):
    """Feature rows for proposals; the only string statistic is an in-document count."""
    words = re.compile(r"[^\W_]+", flags=re.UNICODE)
    supported_repeats = {}
    repeat_candidates = []
    for span in spans:
        value = text[span.start:span.end]
        terms = words.findall(value)
        complete = ((span.start == 0 or not word_character(text[span.start - 1])) and
                    (span.end == len(text) or not word_character(text[span.end])))
        # Count only independently proposed, boundary-aligned, multi-token occurrences
        # with case or digit evidence and support from both mask heads.
        eligible = (complete and 2 <= len(terms) <= 5 and
                    sum(term[0].isupper() or any(c.isdigit() for c in term) for term in terms) >= 2 and
                    first[span.first:span.last].mean() >= 0 and second[span.first:span.last].mean() >= 0)
        key = " ".join(terms).casefold() if eligible else None
        if key is not None:
            supported_repeats[key] = supported_repeats.get(key, 0) + 1
        repeat_candidates.append((key, terms, complete))
    rows = []
    for span, (key, terms, whole) in zip(spans, repeat_candidates, strict=True):
        a, b, i, j = span.start, span.end, span.first, span.last
        p, q = first[i:j], second[i:j]
        value = text[a:b]
        rows.append((p.mean(), p.min(), p.max(), q.mean(), (q >= 0).mean(), abs(p.mean() - q.mean()),
                     math.log1p(b - a), math.log1p(len(terms)), float(whole),
                     float(value[0].isalnum()), float(value[-1].isalnum()),
                     first[max(0, i - 2):i].mean() if i else 0.,
                     first[j:j + 2].mean() if j < len(first) else 0.,
                     sum(ch.isupper() for ch in value) / len(value),
                     sum(ch.isdigit() for ch in value) / len(value),
                     min(REPEAT_CAP, max(0, supported_repeats.get(key, 0) - 1))))
    return np.asarray(rows, dtype=np.float32).reshape(-1, FEATURE_GROUPS["repeat"])


def classify_geometry(proposal, typed):
    overlapping = [(min(proposal.end, hit.end) - max(proposal.start, hit.start), hit) for hit in typed]
    eligible = [(count, hit) for count, hit in overlapping
                if count * 2 >= proposal.end - proposal.start
                and count * 2 >= hit.end - hit.start]
    if not eligible:
        return None
    _, best = max(eligible, key=lambda item: (item[0], item[1].confidence, -item[1].start, item[1].category))
    return best


def free_ranges(text, start, end, baseline, ends):
    """Preserve every selected source span while allowing non-overlapping fragments."""
    i = bisect_right(ends, start)
    cursor = start
    while i < len(baseline) and baseline[i]["start"] < end:
        stop = baseline[i]["start"]
        if cursor < stop and text[cursor:stop].strip():
            yield cursor, stop
        cursor = max(cursor, baseline[i]["end"])
        i += 1
    if cursor < end and text[cursor:end].strip():
        yield cursor, end


def additions(text, proposals, selected, typed, enabled, *, exact_typing=False, keep=None):
    ends = [item["end"] for item in selected]
    # Both streams are sorted by source start. Keep only the typed spans that can overlap.
    first = 0
    output = []
    for index, p in enumerate(proposals):
        while first < len(typed) and typed[first].end <= p.start:
            first += 1
        last = first
        while last < len(typed) and typed[last].start < p.end:
            last += 1
        typed_match = classify_geometry(p, typed[first:last])
        category = TYPING.get(typed_match.category) if typed_match else None
        accepted = category is not None and (keep is None or bool(keep[index]))
        if exact_typing:
            accepted = accepted and (typed_match.start, typed_match.end) == (p.start, p.end)
        if category is not None and category not in enabled:
            continue
        code = category if accepted else REVIEW
        if code not in enabled:
            continue
        for a, b in free_ranges(text, p.start, p.end, selected, ends):
            # Clip typing evidence to the actual emitted range. A removed
            # prefix cannot authorize an unrelated suffix.
            supported = accepted and 2 * (min(b, typed_match.end) - max(a, typed_match.start)) >= b - a
            fragment_code = code if supported else REVIEW
            if fragment_code not in enabled:
                continue
            # Drop separator-only fragments left beside an existing validated span.
            if any(word_character(c) for c in text[a:b]):
                output.append({"start": a, "end": b, "text": text[a:b], "entity_type": fragment_code,
                               "confidence": typed_match.confidence if supported else .5,
                               "source": COMPONENT, "requires_review": not supported})
    return output


def full_encoding(encoder, text, checkpoint):
    windows = []
    offsets = []
    for boundaries, values in encoder.windows(text, **WINDOW):
        checkpoint()
        offsets.extend(boundaries)
        windows.append(values.astype(np.float16))
    if not offsets:
        return np.empty((0, 2), dtype=np.int32), np.empty((0, 384), dtype=np.float16)
    return np.asarray(offsets, dtype=np.int32), np.concatenate(windows)


class Masker:
    def __init__(self, model_path, expected, assets, *, encode=None):
        self.assets = assets
        self.path = Path(model_path)
        self.expected = expected
        self.encoder = None
        self.encode = encode
        self.state = None

    def ensure_available(self):
        if self.state is not None:
            return
        try:
            if digest(self.path) != self.expected:
                raise ValueError("Checkpoint integrity failure")
            with np.load(self.path, allow_pickle=False) as arrays:
                state = {k: arrays[k] for k in arrays.files}
            shape = {"mask_w": (768,), "mask_b": (), "second_w": (768,), "second_b": (),
                     "context_w": (768,), "context_b": (), "cutoff": (), "exact_typing": (),
                     "verify_b": (), "joint_center": (384,), "joint_scale": (384,),
                     "joint_A": (384, 48), "joint_a": (48,), "joint_W": (48, 36), "joint_bias": (36,)}
            if (set(state) != {*shape, "verify_w"} or
                    any(state[k].shape != dims or not np.isfinite(state[k]).all() for k, dims in shape.items())
                    or state["verify_w"].shape not in {(), *((n,) for n in FEATURE_GROUPS.values())}
                    or not np.isfinite(state["verify_w"]).all() or np.any(state["joint_scale"] <= 0)
                    or state["exact_typing"].item() not in {0, 1}):
                raise ValueError("Invalid Phase 7.5 model")
            if self.encode is None:
                self.encoder = Encoder(self.assets, "minilm", 2)
            self.state = state
        except (OSError, ImportError, RuntimeError, ValueError, KeyError):
            raise EngineError("The local Phase 7.5 checkpoint or encoder is unavailable.", "model_unavailable") from None

    def detect(self, request):
        self.ensure_available()
        if self.encode is None:
            offsets, values = full_encoding(self.encoder, request.text, request.checkpoint)
        else:
            offsets, values = self.encode(request.text, request.checkpoint)
        if not len(offsets):
            return []
        state = self.state
        x = design(values)
        logits = head_scores(x, (state["mask_w"], state["mask_b"]))
        joint = {k.removeprefix("joint_"): v for k, v in state.items() if k.startswith("joint_")}
        typed = structured(request.text, offsets, joint_scores(joint, values.astype(np.float32))[0], -1.25)
        proposals = decode(request.text, offsets, logits, state["cutoff"].item())
        keep = None
        if state["verify_w"].ndim:
            projected = head_scores(x, (state["context_w"], state["context_b"]))
            votes = head_scores(x, (state["second_w"], state["second_b"]))
            info = features(request.text, proposals, projected, votes)
            keep = info[:, :len(state["verify_w"])] @ state["verify_w"] + state["verify_b"] >= 0
        request.checkpoint()
        return additions(request.text, proposals, request.observations, typed, request.entities,
                         exact_typing=bool(state["exact_typing"]), keep=keep)


def opt_in(base, registry, store, masker):
    registry.register(COMPONENT, "Phase 7.5 experimental masking", masker, Capability.DETECT,
                      languages=("en",), categories={REVIEW, *TYPING.values()}, experimental=True,
                      mandatory=True, append_only=True,
                      description="Adds local semantic masks and review suggestions after the baseline selection.")
    profile = {k: v for k, v in base.items() if k != "recipe"}
    step = {"component": COMPONENT, "capability": Capability.DETECT}
    profile = {**profile, "name": "Phase 7.5 experimental", "steps": [step, *profile["steps"]]}
    return validate_profile(profile, store, registry)
