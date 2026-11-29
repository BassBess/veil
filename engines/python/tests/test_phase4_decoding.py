import unittest

from veil_engine.components import EngineError
from veil_engine.token_decoding import NativeSequence, TokenDecoding, arabic_source_view, sequence_spans


class TokenDecodingTests(unittest.TestCase):
    def setUp(self):
        try:
            import numpy
        except ImportError:
            self.skipTest("Optional numpy dependency is unavailable")
        self.np = numpy

    def test_bioul_start_end_and_native_entity_transitions(self):
        sequence = NativeSequence(self.np, ["O", "B-PER", "I-PER", "L-PER", "U-PER", "B-ORG", "I-ORG"])
        probabilities = self.np.array([
            [.02, .45, .51, .01, .01, .00, .00],
            [.01, .01, .10, .40, .01, .01, .46],
            [.10, .01, .01, .01, .31, .54, .02],
        ])
        result = sequence.select(probabilities, TokenDecoding(mode="constrained"))
        self.assertEqual(result, [1, 3, 5])
        self.assertEqual(sequence.select(probabilities[:1], TokenDecoding(mode="constrained")), [0])

    def test_outside_bias_uses_original_confidence_and_whole_regions(self):
        sequence = NativeSequence(self.np, ["O", "B-PER", "I-PER"])
        probabilities = self.np.array([[.58, .42, 0], [.73, 0, .27]])
        self.assertEqual(sequence.select(probabilities, TokenDecoding()).tolist(), [0, 0])
        selected = sequence.select(probabilities, TokenDecoding(mode="constrained", outside_bias=-1.1))
        self.assertEqual(selected, [1, 2])
        scores = probabilities[self.np.arange(2), selected]
        regions = list(sequence_spans("Ada Vale", [(0, 3), (4, 8)], selected, scores, sequence.tags))
        self.assertEqual(regions, [[(0, 3, 1, .42), (4, 8, 2, .27)]])
        self.assertLess(min(token[3] for token in regions[0]), .30)

    def test_arabic_normalization_keeps_astral_and_bidi_source_bounds(self):
        original = "🧪 \u200fسَامـرُ\u061c"
        text, source = arabic_source_view(original)
        self.assertEqual(text, "🧪 \u200fسامر\u061c")
        begin, end = text.index("س"), text.index("\u061c")
        self.assertEqual(original[source[begin][0]:source[end - 1][1]], "سَامـرُ")
        self.assertEqual(source[0], (0, 1))
        self.assertEqual(source[2], (2, 3))

    def test_invalid_decoder_fields_do_not_fall_back(self):
        for fields in ({"version": True}, {"mode": "bio"}, {"outside_bias": .1},
                       {"min_confidence": float("nan")}, {"normalize_arabic": 1}):
            with self.subTest(fields=fields), self.assertRaises(EngineError):
                TokenDecoding.parse(fields)
