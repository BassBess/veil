"""Regression cases for review and offset handling, with no model download."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from veil_engine.detection_options import filter_candidates
from veil_engine.review_safety import refine
from veil_engine.runtime import TokenAdapter
from veil_engine.structured import scan, normalize


def detection(text, value, kind="PERSON", source="detector"):
    start = text.index(value)
    return dict(start=start, end=start + len(value), text=value, entity_type=kind,
                confidence=.91, source=source)


def request(text, *types, structure=None):
    return SimpleNamespace(text=text, entities=set(types), structure=structure, checkpoint=lambda: None)


class ReviewRegressionTests(unittest.TestCase):
    def test_fresh_renderer_retries_only_verification_failures(self):
        from veil_engine import pdf_export as pdf
        with patch.object(pdf, "_render_pdf", side_effect=[pdf._FontMismatch("missing"), b"ok"]) as render:
            self.assertEqual(pdf.export_pdf("x ≠ y"), b"ok")
            self.assertEqual(render.call_count, 2)
            self.assertNotEqual(render.call_args_list[0].args[-1], render.call_args_list[1].args[-1])
        with patch.object(pdf, "_render_pdf", side_effect=ValueError("page limit")) as render:
            with self.assertRaisesRegex(ValueError, "page limit"):
                pdf.export_pdf("report")
            render.assert_called_once()
        with patch.object(pdf, "_render_pdf", side_effect=pdf._FontMismatch("failed")) as render:
            with self.assertRaisesRegex(ValueError, "failed"):
                pdf.export_pdf("x ≠ y")
            self.assertEqual(render.call_count, 3)

    def test_advanced_budget_counts_live_worker_on_checkpoint(self):
        from veil_engine.components import EngineError
        from veil_engine.preview_profiles import LocalDetector

        class Predictor:
            process = SimpleNamespace(pid=1234)

            def __call__(self, text, checkpoint):
                checkpoint()
                return []

        measured = []
        doc = request("Document", "PERSON")
        doc.infer = lambda operation, *args: operation(*args)
        doc.check_worker_memory = measured.append
        detector = LocalDetector("accurate", Predictor())
        for amount in (1024, None):
            with patch("veil_engine.controller.memory_bytes", return_value=amount), \
                    patch("veil_engine.optional_runtime.tree_rss", return_value=amount):
                if amount:
                    self.assertEqual(detector.detect(doc), [])
                    self.assertEqual(measured, [amount])
                else:
                    with self.assertRaises(EngineError) as failure:
                        detector.detect(doc)
                    self.assertEqual(failure.exception.code, "memory_budget")

    def test_whole_email_keeps_offsets_after_invisible_characters(self):
        for mark in "\u200b\u2060\ufeff\u00ad":
            value = "sana" + mark + "a@sample.invalid"
            text = "📄 قناة " + value + " please"
            items, _ = scan(text, normalize(text), lambda _: True)
            emails = [v for v in items if v["entity_type"] == "EMAIL_ADDRESS"]
            self.assertEqual([v["text"] for v in emails], [value])
            self.assertEqual(text[emails[0]["start"]:emails[0]["end"]], value)

    def test_orphan_after_threshold_requires_review(self):
        adapter = SimpleNamespace(spec={"min_confidence": .5}, labels=["B-PERSON", "I-PERSON"],
                                  native_labels=None)
        window = SimpleNamespace(offsets=[(0, 4), (5, 10)], special_tokens_mask=[False, False])
        doc = request("Sana Baker", "PERSON")
        for scores, expected, review in [([.4, .8], "Baker", True), ([.8, .8], doc.text, False)]:
            item, = TokenAdapter._decode(adapter, doc, window, [0, 1], scores)
            self.assertEqual(item["text"], expected)
            self.assertEqual(item.get("requires_review", False), review)

    def test_weak_signals_remain_visible_without_bulk_eligibility(self):
        for text, review in [("Step 14", True), ("Age 14", False)]:
            item = detection(text, "14", "AGE")
            result, = refine(request(text, "AGE"), [item], {})
            self.assertEqual(result.get("requires_review", False), review)
            self.assertEqual(result["text"], "14")
            self.assertNotIn("requires_review", item)

    def test_bounded_expansion_honors_exclusions_and_cell_boundaries(self):
        for address, piece in [("13 rue des Oliviers", "rue des Oliviers"),
                               ("Calle del Rio 27", "Calle del Rio"),
                               ("شارع الورد 12، الطابق الثاني", "شارع الورد")]:
            kind = "STREET_ADDRESS"
            hit = detection(address, piece, kind)
            doc = request(address, kind)
            item, = refine(doc, [hit], {})
            self.assertEqual(item["text"], address)
            self.assertTrue(item["requires_review"])
            for other in [request(address, kind, structure={}), request(address, "PERSON")]:
                self.assertEqual(refine(other, [hit], {}), [hit])
            locked = {**hit, "source": "custom phrase"}
            self.assertEqual(refine(doc, [locked], {}), [locked])
            self.assertEqual(refine(doc, [hit], {}, [hit]), [hit])
            self.assertEqual(refine(doc, [hit], {"ignored_phrases": [
                {"phrase": address, "entity_type": kind}]}), [hit])

    def test_indirect_cue_respects_category_and_context(self):
        text = "She is the only pianist in this village."
        kind = "INDIRECT_IDENTIFIER"
        doc = request(text, kind)
        hit, = refine(doc, [], {})
        self.assertEqual(hit["text"], "the only pianist in this village")
        self.assertTrue(hit["requires_review"])
        self.assertEqual(refine(request(text, "PERSON"), [], {}), [])
        self.assertEqual(refine(doc, [], {"required_context": [
            {"phrase": "absent", "entity_type": kind}]}), [])

    def test_context_index_still_requires_same_sentence_and_range(self):
        options = {"required_context": [{"phrase": "contact", "entity_type": "PERSON"}]}
        for gap, valid in [(" ", True), (" " * 80, True), (" " * 81, False), (". ", False), ("\n", False)]:
            text = "contact" + gap + "Soraya"
            accepted, _ = filter_candidates(text, [detection(text, "Soraya")], options)
            self.assertEqual(bool(accepted), valid)

    def test_prefer_the_exact_birth_field_without_losing_generic_date(self):
        from veil_engine.reconciliation import respect_anchors
        for source in ("Date of birth: 1997-03-12", "تاريخ الميلاد: ١٩٩٤-٠٣-٠٥"):
            text = normalize(source)
            items, excluded = scan(source, text, lambda _: False)
            generic = [x for x in items if x["entity_type"] == "DATE_TIME"]
            self.assertEqual(len(generic), 1)
            self.assertEqual(respect_anchors(generic, items, excluded, text), generic)
            chosen = respect_anchors(items, items, excluded, text)
            self.assertEqual([x["entity_type"] for x in chosen], ["DATE_OF_BIRTH"])
            self.assertEqual(chosen[0]["text"], source[-10:])

    def test_numeric_address_fragment_boundaries(self):
        from veil_engine.reconciliation import respect_anchors
        for code in ("POSTAL_CODE", "STREET_ADDRESS"):
            for example, value in [("rev A123B", "123"), ("batch 00052", "005"), ("رقم ١٢٣٤", "٢٣")]:
                hit = detection(example, value, code)
                self.assertFalse(respect_anchors([hit], [], normalized=normalize(example)))
                for protected in (dict(hit, source="custom phrase"), dict(hit, evidence="field")):
                    self.assertEqual(respect_anchors([protected], [], normalized=normalize(example)), [protected])
            for example, value in [("Zürich 8001", "8001"), ("郵便 123", "123"), ("12 rue Bleue", "12 rue Bleue")]:
                hit = detection(example, value, code)
                self.assertEqual(respect_anchors([hit], [], normalized=normalize(example)), [hit])

    def test_discretionary_breaks_and_mixed_ligatures_in_fresh_pdf(self):
        from io import BytesIO
        from pypdf import PdfReader
        from veil_engine.pdf_export import export_pdf
        data = export_pdf("Pro\u00adject [PERSON_001] ofﬁce office file - A-B")
        text = PdfReader(BytesIO(data), strict=True).pages[0].extract_text()
        self.assertEqual("".join(text.split()), "Project[PERSON_001]ofﬁceofficefile-A-B")
        with self.assertRaises(ValueError):
            export_pdf("\u00ad")

    def test_aliases_in_rtl_paragraphs_keep_both_brackets(self):
        from io import BytesIO
        from pypdf import PdfReader
        from veil_engine.pdf_export import _paragraph, export_pdf
        line = "رسالة إلى [PERSON_001] في [CITY_001]."
        data = export_pdf(line + "\nمثال [REDACTED]مثال")
        text = PdfReader(BytesIO(data), strict=True).pages[0].extract_text()
        for alias in ("[PERSON_001]", "[CITY_001]", "[REDACTED]"):
            self.assertEqual(text.count(alias), 1)
        self.assertNotIn("<img", _paragraph('هنا <img src="file:///x"> [PERSON_001]'))
