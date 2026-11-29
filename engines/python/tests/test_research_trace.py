from types import SimpleNamespace
from unittest import TestCase

from veil_engine.components import Request
from veil_engine.research_trace import ACTIVE, capture, component
from veil_engine.runtime import TokenAdapter


class TraceTests(TestCase):
    def test_native_and_adapter_stages_do_not_change_production_output(self):
        import numpy as np

        adapter = TokenAdapter.__new__(TokenAdapter)
        adapter.spec = {"min_confidence": .6}
        adapter.labels = ["O", "B-LOCATION", "I-LOCATION", "B-LOCATION", "O", "B-ORGANIZATION"]
        adapter.native_labels = ["O", "B-CITY", "I-CITY", "B-REGION", "B-DATE", "B-ORG"]
        window = SimpleNamespace(offsets=[(0, 0), (0, 2), (2, 4), (5, 6), (7, 8), (9, 10), (11, 12), (13, 14)],
                                 special_tokens_mask=[1, 0, 0, 0, 0, 0, 0, 0],
                                 word_ids=[None, 0, 0, 1, 2, 3, 4, 5], overflowing=[])
        adapter.tokenizer = SimpleNamespace(encode=lambda _: window)
        labels = np.array([0, 1, 2, 3, 0, 4, 5, 2])
        scores = np.array([.99, .95, .92, .85, .75, .8, .9, .45])
        distribution = np.zeros((len(labels), len(adapter.labels)))
        distribution[np.arange(len(labels)), labels] = scores
        distribution[4, 5] = .23

        def predict(_, observe=None):
            if observe:
                observe(labels, scores, distribution)
            return labels, scores

        adapter.predict = predict
        text = "Abcd E F G H I"
        request = Request(text, "en", frozenset({"LOCATION"}), [], lambda: None, lambda f, *args: f(*args))
        expected = adapter.detect(request)
        with capture() as trace, component("fake-model"):
            result = adapter.detect(request)
        self.assertEqual(expected, result)
        self.assertEqual([(r["start"], r["end"]) for r in result], [(0, 4), (5, 6)])
        self.assertIsNone(ACTIVE.get())
        self.assertNotIn(text, repr(trace.events))
        tokens = [e for e in trace.events if e[1] == "token"]
        self.assertEqual([e[7] for e in tokens], [
            "special", "accepted", "accepted", "accepted", "native_O",
            "ignored_mapping", "disabled_category", "below_threshold",
        ])
        self.assertEqual(tokens[4][11:14], (5, .23, "ORGANIZATION"))
        self.assertIn("orphan_start", [e[7] for e in trace.events if e[1] == "native_decoded"])

    def test_bound_and_scope(self):
        with capture(1) as trace:
            trace.add("start", 1, 2)
            trace.add("discarded", 2, 3)
        self.assertEqual((len(trace.events), trace.dropped), (1, 1))
        self.assertIsNone(ACTIVE.get())
