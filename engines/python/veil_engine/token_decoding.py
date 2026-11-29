"""Opt-in native sequence decoding. Scores remain original softmax values."""
from dataclasses import dataclass
import re
from unicodedata import category

from veil_engine.components import EngineError
from veil_engine.labels import group_label


@dataclass(frozen=True)
class TokenDecoding:
    version: int = 1
    mode: str = "argmax"
    min_confidence: float = 0.5
    outside_bias: float = 0.0
    normalize_arabic: bool = False

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict) or set(value) - set(cls.__dataclass_fields__):
            raise EngineError("Invalid token decoder configuration.")
        result = cls(**value)
        if (type(result.version) is not int or result.version != 1
                or result.mode not in ("argmax", "constrained")
                or type(result.min_confidence) not in (int, float) or not 0 <= result.min_confidence <= 1
                or type(result.outside_bias) not in (int, float) or not -2 <= result.outside_bias <= 0
                or type(result.normalize_arabic) is not bool):
            raise EngineError("Invalid token decoder mode, threshold, or outside bias.")
        return result


def native_tag(label):
    marker, group = group_label(label, True)
    if group == "O":
        return "O", group
    if not re.match(r"^[BILUES][\s_-]", label.strip(), re.I):
        return "P", group
    return marker, group


class NativeSequence:
    def __init__(self, np, labels):
        self.np = np
        self.tags = tuple(map(native_tag, labels))
        self.outside = [i for i, (marker, _) in enumerate(self.tags) if marker == "O"]
        closing = {group for marker, group in self.tags if marker == "L"}
        self.start = np.array([m not in ("I", "L") for m, _ in self.tags])
        self.end = np.array([m not in ("B", "I") or g not in closing for m, g in self.tags])
        self.transitions = np.array([
            [(before in ("B", "I") and group == other) if after in ("I", "L")
             else (before not in ("B", "I") or group not in closing)
             for after, other in self.tags] for before, group in self.tags
        ])

    def select(self, probabilities, options):
        if not self.outside:
            raise EngineError("The selected token decoder requires an explicit outside label.")
        np = self.np
        emissions = np.log(np.maximum(probabilities, np.finfo(probabilities.dtype).tiny))
        emissions[:, self.outside] += options.outside_bias
        if options.mode == "argmax":
            return emissions.argmax(axis=1)

        scores = np.where(self.start, emissions[0], -np.inf)
        transitions = np.where(self.transitions, 0., -np.inf)
        back = []
        indices = np.arange(scores.size)
        for emission in emissions[1:]:
            paths = scores[:, None] + transitions
            previous = paths.argmax(axis=0)
            back.append(previous)
            scores = paths[previous, indices] + emission
        last = np.where(self.end, scores, -np.inf)
        selected = [int(last.argmax())]
        for previous in reversed(back):
            selected.append(int(previous[selected[-1]]))
        return selected[::-1]


def arabic_source_view(text):
    """Return a normalized view and original bounds for each retained character."""
    characters, boundaries = [], []
    for index, char in enumerate(text):
        if char == "ـ" or (category(char).startswith("M") and
                          ("\u0600" <= char <= "\u06ff" or "\u08d3" <= char <= "\u08ff")):
            if boundaries and not characters[-1].isspace():
                boundaries[-1] = boundaries[-1][0], index + 1
            continue
        characters.append(char)
        boundaries.append((index, index + 1))
    return "".join(characters), boundaries


def sequence_spans(text, offsets, selected, probabilities, tags):
    """Collect a complete native span before considering its confidence or mapping."""
    active = []
    for (start, end), label, score in zip(offsets, selected, probabilities, strict=True):
        marker, group = tags[label]
        if active:
            _, previous_end, previous_label, _ = active[-1]
            previous_marker, previous_group = tags[previous_label]
            if (group != previous_group or previous_marker in ("L", "U")
                    or not (marker in ("I", "L") or marker == previous_marker == "P")
                    or (start > previous_end and not text[previous_end:start].isspace())):
                yield active
                active = []
        if marker != "O":
            active.append((start, end, int(label), float(score)))
    if active:
        yield active
