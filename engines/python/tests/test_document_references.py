"""Regression checks through the real sidecar Engine without model downloads."""
from pathlib import Path
import tempfile
import unittest

from veil_engine.components import EngineError
from veil_engine.model_store import Store
from veil_engine.reconciliation import respect_anchors
from veil_engine.service import Engine


class DocumentReferenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        store = Store(self.root)
        self.addCleanup(store.db.close)
        self.engine = Engine(store)
        profile = self.engine.dispatch({"action": "profile_save", "profile": {
            "schema": 1, "name": "Rules regression", "policy": "static", "legacy_nlp": False,
            "languages": ["en", "fr", "es", "ar"], "budget": {},
            "steps": [{"component": "exact-span", "capability": "detection_fusion"},
                      {"component": "veil-ranking", "capability": "entity_ranking"}],
        }})
        self.engine.dispatch({"action": "profile_activate", "id": profile["id"]})

    def detect(self, text, language="en", entities=None, **options):
        return self.engine.dispatch({"action": "detect", "text": text, "language": language,
                                     "entities": entities, **options})

    def test_complete_references_in_all_four_languages(self):
        cases = [
            ("en", "The application (no. XG-00127/23) closed. Repeat XG-00127/23.", "XG-00127/23"),
            ("fr", "Requête n°\r\n 04982 / 2021 ; rappel 04982 / 2021.", "04982 / 2021"),
            ("es", "Expediente n.º QA-08317／21. Véase QA-08317／21.", "QA-08317／21"),
            ("ar", "رقم القضية ۰۰۳۱۵\u200f/\u061c۲۴. ثم ۰۰۳۱۵\u200f/\u061c۲۴.", "۰۰۳۱۵\u200f/\u061c۲۴"),
        ]
        for language, document, value in cases:
            with self.subTest(language=language):
                source = "🧪 " + document
                hits = [s for s in self.detect(source, language)["detections"] if s["entity_type"] == "ID_NUMBER"]
                self.assertEqual([s["text"] for s in hits], [value, value])
                self.assertEqual(hits[0]["start"], source.index(value))
                self.assertEqual(hits[1]["start"], source.rindex(value))
                self.assertTrue(all(source[s["start"]:s["end"]] == value for s in hits))

    def test_negative_context_and_malformed_values(self):
        cases = [
            ("en", "Article 72139/08. Application date 2025/03/18. Ratio 72139/08 + 2."),
            ("en", "Docket. 72139/08. Claim no.\n\n72139/08. Case 72139/08/3."),
            ("en", "Case no. 72139/08X. Case 72139/08.7. Case 7213901291/2011."),
            ("en", "Case 72139/08 + 2. Case 11/23. Case 72139/08 - 2."),
            ("fr", "Article n° 72139/08. La version 123.104.0 précède une date 19/03/2025."),
            ("es", "Artículo n.º 72139/08. La fracción 12/18. Solicitud del 25/04/2025."),
            ("ar", "المادة ٧٢١٣٩/٠٨. نسبة ١٢/١٨. تاريخ القضية ٢٠٢٠/٠٦/٢٢."),
        ]
        for language, source in cases:
            with self.subTest(language=language, source=source):
                self.assertEqual(self.detect(source, language, ["ID_NUMBER"])["detections"], [])

    def test_administrative_references_and_contracts_with_exact_source_coordinates(self):
        for language, intro, contract, code, incompatible in (
            ("en", "Document registered under reference no.", "Contract number", "CNT-2026-1198", "Version"),
            ("fr", "Document enregistré sous la référence n°", "Numéro du contrat", "CTR-2026-1198", "Norme"),
            ("es", "Documento registrado con referencia n.º", "Número del contrato", "CTR-2026-1198", "Versión"),
            ("ar", "المستند المسجل تحت المرجع", "رقم العقد", "عقد-٢٠٢٦-١١٩٨", "إصدار"),
        ):
            value = "12345\u200f/\u061c08"
            source = f"🧪 {intro}\r\n {value}. {contract}: {code}. Encore {code}. {incompatible} {code}."
            with self.subTest(language=language):
                rows = self.detect(source, language, ["ID_NUMBER"])["detections"]
                starts = [source.index(value), source.index(code), source.index(code, source.index(code) + 1)]
                self.assertEqual([(r["start"], r["end"], r["entity_type"], r["text"]) for r in rows],
                                 [(i, i + len(v), "ID_NUMBER", v) for i, v in zip(starts, [value, code, code])])
                self.assertEqual(self.detect(source, language, [])["detections"], [])

    def test_hyphenated_shapes_require_an_explicit_compatible_introduction(self):
        for language, text in (
            ("en", "Ratio 12345/08. Contract number ISO-2026-1198. Contract number 2026-03-11. "
                   "Contract number CNT-2026-1198 + 2. https://example.test/CNT-2026-1198."),
            ("fr", "Proportion 12345/08. Numéro du contrat RFC-2026-1198. Version CTR-2026-1198."),
            ("es", "Fracción 12345/08. Número del contrato 2026-11-1198. Coordenadas MEX-2026-1198."),
            ("ar", "نسبة ١٢٣٤٥/٠٨. رقم العقد ٢٠٢٦-١١-١٩. إحداثيات عقد-٢٠٢٦-١١٩٨."),
        ):
            with self.subTest(language=language):
                self.assertEqual(self.detect(text, language, ["ID_NUMBER"])["detections"], [])

    def test_coordinated_references_stop_at_prose_citations_and_dates(self):
        for language, source, expected in (
            ("en", "Case no.00123/08. Application nos. 12345/08,\n23456/09 and 34567/10. "
             "Section 12345/08. ISO 23456/09. 3 + 34567/10. Case 12345/08, 2025/08.",
             ["00123/08", "12345/08", "23456/09", "34567/10", "12345/08"]),
            ("fr", "Requête nº 12345/08 et 23456/09. Section 12345/08. Page 23456/09.",
             ["12345/08", "23456/09"]),
            ("es", "Expediente n.º12345/08 y 23456/09. Sección 12345/08. Artículo n.º 23456/09.",
             ["12345/08", "23456/09"]),
            ("ar", "أرقام القضايا ٠١٢٣٤/٠٨، و\u200f٢٣٤٥٦/٠٩ و٣٤٥٦٧/١٠. القسم ٠١٢٣٤/٠٨. الصفحة ٢٣٤٥٦/٠٩.",
             ["٠١٢٣٤/٠٨", "٢٣٤٥٦/٠٩", "٣٤٥٦٧/١٠"]),
        ):
            with self.subTest(language=language):
                source = "🧪 " + source
                spans = self.detect(source, language, ["ID_NUMBER"])["detections"]
                self.assertEqual([source[s["start"]:s["end"]] for s in spans], expected)

    def test_repeat_is_exact_source_local_and_keeps_public_citations(self):
        document = ("Refer back to 00042/07. Case no. 00042/07. Article (no. 00042/07). "
                    "Ratio of 00042/07. "
                    "Other 0042/07, 00042/08, 100042/07 and 00042/0719.")
        hits = self.detect(document, entities=["ID_NUMBER"])["detections"]
        self.assertEqual([s["text"] for s in hits], ["00042/07", "00042/07"])
        self.assertEqual(self.detect("Again 00042/07.", entities=["ID_NUMBER"])["detections"], [])
        document = "Case ۰۰۰۴۲/۰۷. Repeated 00042 / 07; and 00042/08."
        hits = self.detect(document, entities=["ID_NUMBER"])["detections"]
        self.assertEqual([s["text"] for s in hits], ["۰۰۰۴۲/۰۷", "00042 / 07"])
        hits = self.detect("Docket number 2025/08. In 2025/08.", entities=["ID_NUMBER"])["detections"]
        self.assertEqual([s["text"] for s in hits], ["2025/08"])

    def test_selection_custom_phrases_and_suppression(self):
        source = "File no. 00128/25. Telephone: +1 (415) 555-0146. Keep Phrase."
        hits = self.detect(source, entities=["ID_NUMBER"])["detections"]
        self.assertEqual([s["text"] for s in hits], ["00128/25"])
        hits = self.detect(source, entities=["PHONE_NUMBER", "GOVERNMENT_ID"])["detections"]
        self.assertEqual([(s["entity_type"], s["text"]) for s in hits],
                         [("PHONE_NUMBER", "+1 (415) 555-0146")])
        self.assertEqual(self.detect(source, entities=[])["detections"], [])
        self.assertEqual(self.detect("", entities=["ID_NUMBER"])["detections"], [])
        suppressed = self.detect(source, entities=["ID_NUMBER"], options={
            "ignored_phrases": [{"entity_type": "ID_NUMBER", "phrase": "00128/25"}]})
        self.assertEqual(suppressed["detections"], [])
        self.assertEqual(suppressed["suppressed"][0]["text"], "00128/25")
        hits = self.detect(source, entities=["PERSON", "ID_NUMBER"], rules=[
            {"entity_type": "PERSON", "phrase": "Keep Phrase"}])["detections"]
        self.assertEqual([s["text"] for s in hits], ["00128/25", "Keep Phrase"])

    def test_anchor_blocks_weaker_type_but_keeps_independently_validated_data(self):
        reference = {"entity_type": "ID_NUMBER", "source": "document reference", "start": 1, "end": 10}
        fragments = [
            {"entity_type": "GOVERNMENT_ID", "text": "00123", "start": 1, "end": 6},
            {"entity_type": "DATE_TIME", "text": "2024", "start": 6, "end": 10},
            {"entity_type": "PERSON", "text": "Marked", "start": 12, "end": 18, "source": "custom phrase"},
        ]
        self.assertEqual(respect_anchors(fragments, [reference]), [fragments[-1]])

    def test_memory_units_exclude_only_address_fragments(self):
        from veil_engine.structured import non_identifier_ranges, normalize

        for source in ("768 MiB; 17 Rue des Aulnes.", "٧٦٨ ميبيبايت؛ ١٧ شارع الندى."):
            number = {"start": 0, "end": 3, "text": source[:3]}
            false_address = {**number, "entity_type": "STREET_ADDRESS"}
            amount = {**number, "entity_type": "ACCOUNT_NUMBER"}
            start = source.index(" ", 4) + 1
            other_address = {"start": start, "end": len(source) - 1,
                             "text": source[start:-1], "entity_type": "STREET_ADDRESS"}
            technical, memory = non_identifier_ranges(normalize(source))
            self.assertEqual(respect_anchors([false_address, amount, other_address], [], technical=technical,
                                             memory_values=memory), [amount, other_address])

    def test_explicitly_obfuscated_email_keeps_its_entire_source_spelling(self):
        for language, cue in (("en", "Contact"), ("fr", "Courriel"), ("es", "Correo"), ("ar", "بريد")):
            value = "nouvelle+audit ［ at ］ example [dot] invalid"
            source = f"🧪 {cue} : {value}. The argument [at] offset [dot] 5."
            hits = self.detect(source, language, ["EMAIL_ADDRESS"])["detections"]
            self.assertEqual([s["text"] for s in hits], [value])
            start = source.index(value)
            self.assertEqual((hits[0]["start"], hits[0]["end"]), (start, start + len(value)))
        for source in ("1.75 [dot] 6", "a [at] chapter [dot] 12", "x [at] example [dot]\ninvalid"):
            self.assertEqual(self.detect(source, entities=["EMAIL_ADDRESS"])["detections"], [])

    def test_mixed_email_formats_keep_full_bounds_and_respect_policy(self):
        examples = ["a [at] example.com", "a(at)example(dot)com", "a@example.org(dot)com",
                    "a（at）desk.example［dot］com", "a@desk[dot]example.com"]
        for value in examples:
            with self.subTest(value=value):
                source = f"🧪 ({value}), then Version 3.7 [dot] 2."
                hits = self.detect(source, entities=["EMAIL_ADDRESS"])["detections"]
                self.assertEqual([(s["start"], s["end"], s["text"]) for s in hits],
                                 [(3, 3 + len(value), value)])
                result = self.detect(source, entities=["EMAIL_ADDRESS"], options={
                    "ignored_phrases": [{"entity_type": "EMAIL_ADDRESS", "phrase": value}]})
                self.assertEqual(result["detections"], [])
                self.assertEqual(result["suppressed"][0]["text"], value)
        for source in ("a [at) example.com", "a..b(at)example(dot)com",
                       "a [at] -example.com", "a(at)example(dot)12", "a at example dot com"):
            self.assertEqual(self.detect(source, entities=["EMAIL_ADDRESS"])["detections"], [])

    def test_size_limit_and_cancel_are_fail_closed(self):
        value = "قضية رقم ٤٧١٢٠/٠٩"
        source = "س " * 166_000 + " " + value
        hits = self.detect(source, "ar", ["ID_NUMBER"])["detections"]
        self.assertEqual([s["text"] for s in hits], ["٤٧١٢٠/٠٩"])
        cancellation = self.root / "cancel"
        cancellation.touch()
        with self.assertRaisesRegex(EngineError, "cancelled"):
            self.detect(source, "ar", ["ID_NUMBER"], cancel_path=str(cancellation))
        self.assertFalse(self.engine.last_run["complete"])

    def test_dense_references_can_be_interrupted(self):
        from veil_engine.document_references import reference_bounds

        def cancel():
            raise EngineError("cancelled")

        with self.assertRaisesRegex(EngineError, "cancelled"):
            list(reference_bounds("Ref 47120/09 " * 750, "en", [], cancel))
