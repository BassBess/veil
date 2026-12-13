"""Offline tests of the opt-in profiles. No model files or customer documents."""
from io import BytesIO
import unittest

from veil_engine.catalog import SUPPORTED_ENTITIES
from veil_engine.components import EngineError, OffsetVerifier, Request, VeilRanking, select_nonoverlapping
from veil_engine.document_parser import parse_snapshot
from veil_engine.preview_profiles import MAPPINGS, CellBounds, LocalDetector, review_business_numbers


def predict(text, rows, mode="fast", layout=None, enabled=SUPPORTED_ENTITIES):
    request = Request(text, "en", frozenset(enabled), [], lambda: None,
                      lambda op, *args: op(*args), structure=layout)
    found = LocalDetector(mode, lambda *_: rows).detect(request)
    OffsetVerifier().verify(request, found)
    return found


class PreviewTests(unittest.TestCase):
    def test_both_taxonomies(self):
        for mode, count in (("fast", 18), ("accurate", 9)):
            self.assertEqual(len(MAPPINGS[mode]), count)
            for native, code in MAPPINGS[mode].items():
                span, = predict("📄 Zoë", [(2, 5, native)], mode)
                self.assertEqual((span["text"], span["entity_type"]), ("Zoë", code))
                self.assertEqual(span["native_labels"], [native])
                self.assertEqual(bool(span.get("requires_review")), native == "other_pii")

    def test_enabled_categories(self):
        self.assertEqual(predict("Card: 4242 4242\n4242 4242",
                                 [(0, 4, "PERSON")], enabled=["SECRET"]), [])

    def test_bad_predictions(self):
        for wrong in [None, [[0, 2]], [[True, 2, "PERSON"]], [[0, 0, "PERSON"]],
                      [[-1, 3, "EMAIL"]], [[0, 4, "PERSON"]], [[0, 2, "unknown"]]]:
            with self.assertRaises(EngineError):
                predict("Ada", wrong)

    def test_model_failure_does_not_return_partial_results(self):
        def fail(*args):
            raise EngineError("Cancelled", "cancelled")
        request = Request("Card: 4242 4242\n4242 4242", "en", SUPPORTED_ENTITIES, [],
                          lambda: None, lambda fn, *args: fn(*args))
        with self.assertRaises(EngineError) as error:
            LocalDetector("fast", fail).detect(request)
        self.assertEqual(error.exception.code, "cancelled")

    def test_wrapped_card(self):
        for value in ["4242 4242\n4242 4242", "4242-4242\r\n 4242-4242",
                      "４２４２ ４２４２\n４２４２ ４２４２"]:
            span, = predict("Payment card number is " + value + ".", [])
            self.assertEqual((span["text"], span["entity_type"]), (value, "CREDIT_CARD"))

    def test_reject_non_cards(self):
        for t in ["Card: 4242 4242\n4242 4243", "Stock: 4242 4242\n4242 4242",
                  "Card: 0000 0000\n0000 0000", "Card: 4242 4242\n\n4242 4242"]:
            self.assertEqual(predict(t, []), [])

    def test_quoted_csv(self):
        parsed = parse_snapshot(b'card,sku\n"4242 4242\r\n4242 4242",Z99',
                                "preview.csv", include_structure=True)
        span, = predict(parsed["text"], [], layout=parsed["structure"])
        self.assertEqual(span["text"], "4242 4242  4242 4242")

    def test_xlsx(self):
        from openpyxl import Workbook
        book, stream = Workbook(), BytesIO()
        book.active.append(["Card number", "Stock"])
        book.active.append(["3782 822463 10005", "4242 4242 4242 4242"])
        second = book.create_sheet("Two")
        second.append(["Invoice"])
        second.append(["4242 4242 4242 4242"])
        book.save(stream)
        book.close()
        parsed = parse_snapshot(stream.getvalue(), "preview.xlsx", include_structure=True)
        span, = predict(parsed["text"], [], layout=parsed["structure"])
        self.assertEqual(span["text"], "3782 822463 10005")

    def test_no_card_extension_on_other_headers(self):
        parsed = parse_snapshot(b'invoice,code\n"4242 4242\r\n4242 4242",Z99',
                                "preview.csv", include_structure=True)
        self.assertEqual(predict(parsed["text"], [], layout=parsed["structure"]), [])

    def test_no_join_between_rows(self):
        parsed = parse_snapshot(b"4242 4242\n4242 4242", "preview.csv", include_structure=True)
        text, layout = parsed["text"], parsed["structure"]
        self.assertEqual(predict(text, [], layout=layout), [])
        with self.assertRaises(EngineError):
            predict(text, [(0, len(text), "PAYMENT_CARD")], layout=layout)

    def test_invalid_structure(self):
        for layout in [{"complete": False}, {"complete": True, "cells": [{"start": 1, "end": 9}]},
                       {"complete": True, "cells": [{"start": 0, "end": 3}, {"start": 2, "end": 4}]}]:
            with self.assertRaises(EngineError):
                CellBounds(layout, 8)


    def test_repeated_name(self):
        for name in ("Daniel Mercer", "Ana García", "Mia O’Neill"):
            text = "Employee: " + name + "\n📄 " + name + " submitted a report."
            a, b = text.index(name), text.rindex(name)
            end = b + len(name)
            rows = [(a, a+len(name), "PERSON"), (b, b+len(name.split()[0]), "PERSON"),
                    (end-3, end, "PERSON")]
            ranked = VeilRanking().rank(predict(text, rows))
            found = select_nonoverlapping(ranked)
            self.assertEqual([(s["start"], s["text"]) for s in found], [(a, name), (b, name)])

    def test_no_unsupported_join(self):
        for label, repeat, kind in [("Title", "Daniel Mercer", "PERSON"),
                                     ("Name", "Daniel Mercers", "PERSON"),
                                     ("Name", "Daniel Mercer", "SECRET"),
                                     ("Name", "Daniel Miller", "PERSON")]:
            text = label + ": Daniel Mercer\n" + repeat
            a, b = text.index("Daniel"), text.rindex("Daniel")
            rows = [(a, a+13, "PERSON"), (b, b+6, "PERSON"), (b+10, b+13, kind)]
            self.assertEqual(len(predict(text, rows)), 3)


class BusinessContext(unittest.TestCase):
    def check_span(self, prefix, value, kind, review, **fields):
        text = prefix + value
        original = dict(start=len(prefix), end=len(text), text=value, entity_type=kind, **fields)
        before = original.copy()
        item, = review_business_numbers(text, [original])
        self.assertEqual(original, before)
        self.assertEqual(item, {**before, "requires_review": True} if review else before)

    def test_same_value_different_purpose(self):
        for kind in ("ACCOUNT_NUMBER", "EMPLOYEE_ID"):
            self.check_span("Stock code ", "AB-13579", kind, True)
            self.check_span("Employee ID ", "AB-13579", kind, False)
        self.check_span("Record count: ", "2025550147", "ACCOUNT_NUMBER", True)
        self.check_span("Account: ", "2025550147", "ACCOUNT_NUMBER", False)
        self.check_span("Record count: ", "2125550198", "PHONE_NUMBER", True)
        self.check_span("Phone: ", "2125550198", "PHONE_NUMBER", False)
        self.check_span("Public invoice reference ", "1234567890123456", "ACCOUNT_NUMBER", True)
        self.check_span("Account number ", "1234567890123456", "ACCOUNT_NUMBER", False)

    def test_strong_evidence_and_boundaries(self):
        for extra in ({"source": "custom phrase"}, {"evidence": "validated"}, {"evidence": "field"}):
            self.check_span("Rows processed ", "1234567890", "PHONE_NUMBER", False, **extra)
        self.check_span("Public invoice reference ", "4242424242424242", "ACCOUNT_NUMBER", False)
        self.check_span("Stock code ", "4242424242424242", "CREDIT_CARD", False)
        self.check_span("Stock code\n", "EMP-004271", "EMPLOYEE_ID", False)
        self.check_span("Rows processed ", "+12025550147", "PHONE_NUMBER", False)


if __name__ == "__main__":
    unittest.main()
