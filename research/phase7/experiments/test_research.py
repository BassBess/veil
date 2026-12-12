import random
import unittest

import numpy as np

from eternis_probe import occurrences
from identity import Mention, apply, associate, restore, shifted_date, synthesis
from learning import Candidate, project, select


class ResearchRegressions(unittest.TestCase):
    def test_scalar_boundaries_and_adjacent_same_type_spans(self):
        offsets = np.array([(0, 1), (2, 3), (3, 4), (5, 7)])
        policy, tags = project(offsets, {(2, 4, "PERSON", "QUASI"), (5, 7, "PERSON", "DIRECT")})
        self.assertEqual(policy.tolist(), [0, 2, 2, 1])
        self.assertEqual(tags.tolist(), [0, 1, 3, 4])

    def test_semantic_decoding_never_displaces_reserved_range(self):
        base = Candidate(3, 5, "PERSON", .89, "v1", False)
        broad = Candidate(0, 6, "PERSON", .999, "research")
        other = Candidate(6, 10, None, .87, "research")
        self.assertEqual(select([broad, other], [base]), [base, other])

    def test_model_call_requires_exact_unambiguous_approved_occurrence(self):
        source = "آدم and آدم heard Zoë"
        answer = ('<tool_call>{"name":"replace_entities","arguments":{"replacements":['
                  '{"original":"آدم","replacement":"نور"},{"original":"Zoe","replacement":"Iva"},'
                  '{"original":"Zoë","replacement":"Iva"}]}}</tool_call>')
        valid, rejected = occurrences(source, answer, {"آدم", "Zoë"})
        self.assertEqual(valid, {(18, 21): "Iva"})
        self.assertEqual(rejected, {"ambiguous_occurrence": 1, "invented_or_unapproved_span": 1})

    def test_bounded_json_rejects_incomplete_or_unwrapped_prose(self):
        self.assertEqual(occurrences("Élie", "PII: Élie", allow_json=True)[0], {})
        self.assertEqual(occurrences("Élie", '{"replacements": [', allow_json=True)[0], {})
        valid, _ = occurrences("Élie", '{"replacements":[{"original":"Élie","replacement":"Pat"}]}',
                               allow_json=True)
        self.assertEqual(valid, {(0, 4): "Pat"})

    def test_cannot_links_keep_identical_names_apart(self):
        source = "Miro Voss; Miro Voss."
        mentions = [Mention(0, 9, "PERSON"), Mention(11, 20, "PERSON")]
        self.assertNotEqual(*associate(source, mentions, "conservative", [(0, 1)]).values())

    def test_graph_coherence_with_arabic_and_reserved_domain(self):
        source = "مها كامل | كامل | staff@source.invalid"
        mentions = [Mention(0, 8, "PERSON", "full", "p"), Mention(11, 15, "PERSON", "family", "p"),
                    Mention(18, len(source), "EMAIL_ADDRESS", subject="p", organization="work")]
        values = synthesis(source, mentions, "graph-constrained", "ar", random.Random(7302026))
        self.assertEqual(values[0].split()[-1], values[1])
        self.assertTrue(values[2].endswith(".invalid"))
        self.assertEqual(restore(*apply(source, mentions, values)), source)

    def test_date_and_randomized_occurrence_restoration(self):
        self.assertEqual(shifted_date("2024-02-29", 1), "2024-03-01")
        self.assertIsNone(shifted_date("2023-02-29", 1))
        rng = random.Random(7302026)
        names = ["🌱 Sofia", "يُوسُف", "A\u0301rbol", "Iñes"]
        for _ in range(70):
            chosen = [rng.choice(names) for _ in range(rng.randint(1, 7))]
            text = "PERSON_001 " + " | ".join(chosen)
            cursor = len("PERSON_001 ")
            mentions = []
            for original in chosen:
                mentions.append(Mention(cursor, cursor + len(original), "PERSON"))
                cursor += len(original) + 3
            output, ledger = apply(text, mentions,
                                   synthesis(text, mentions, "typed", "en", rng, "strong"))
            self.assertEqual(restore(output, ledger), text)
        with self.assertRaises(ValueError):
            apply("🧪xyz", [Mention(0, 3, "PERSON"), Mention(2, 4, "PERSON")], ["one", "two"])


if __name__ == "__main__":
    unittest.main()
