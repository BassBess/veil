import unittest

from veil_engine.catalog import ENTITIES, PARENTS
from veil_engine.components import ConfidenceRanking, select_nonoverlapping
from veil_engine.detector import VeilDetector
from veil_engine.reconciliation import reconcile


def prediction(source, value, code, model, confidence=.9, offset=0):
    start = source.index(value, offset)
    return {"start": start, "end": start + len(value), "text": value, "entity_type": code,
            "confidence": confidence, "provenance": [model], "native_labels": [f"B-{code}"]}


class TaxonomyContract(unittest.TestCase):
    def test_hierarchy_prefixes_and_legacy_tokens(self):
        by_code = {item["code"]: item for item in ENTITIES}
        self.assertEqual(len(by_code), len(ENTITIES))
        self.assertEqual(len({item["prefix"] for item in ENTITIES}), len(ENTITIES))
        self.assertEqual(PARENTS["GIVEN_NAME"], "PERSON")
        self.assertEqual(PARENTS["FAMILY_NAME"], "PERSON")
        self.assertEqual(PARENTS["COUNTRY"], "LOCATION")
        self.assertEqual(PARENTS["PASSPORT"], "ID_NUMBER")
        self.assertEqual(by_code["CREDIT_CARD"]["prefix"], "CARD")
        for item in ENTITIES:
            if item["parent"]:
                self.assertEqual(item["group"], by_code[item["parent"]]["group"])
        self.assertEqual(len({"PASSWORD", "PIN", "CREDIT_CARD", "CREDIT_CARD_CVV"} & by_code.keys()), 4)


class StructuredCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = VeilDetector("en", legacy_nlp=False)

    def assert_recognizes(self, source, expected, language="en"):
        detector = self.detector if language == "en" else VeilDetector(language, legacy_nlp=False)
        items = detector.suggest(source, sorted({code for code, _ in expected}))
        self.assertEqual([(item["entity_type"], item["text"]) for item in items], expected)
        self.assertTrue(all(source[item["start"]:item["end"]] == item["text"] for item in items))

    def test_payment_formats_are_whole_and_never_fall_back_to_phone(self):
        cards = ["4111111111111111", "4111 1111 1111 1111", "4111-1111-1111-1111",
                 "٤١١١ ١١١١ ١١١١ ١١١١", "４１１１‑１１１１‑１１１１‑１１１１"]
        for value in cards:
            source = f"🧭 بطاقة：{value}؛ التالي"
            self.assert_recognizes(source, [("CREDIT_CARD", value)])
            self.assertEqual(self.detector.suggest(source, ["PHONE_NUMBER"]), [])
        self.assertEqual(self.detector.suggest("4111-1111-1111-1112", ["CREDIT_CARD", "PHONE_NUMBER"]), [])

    def test_addresses_and_phones_remain_distinct(self):
        source = "192.168.1.105, [2001:db8::105]؛ ::ffff:192.0.2.8, 02:33:44:55:66:77, +961 71 234 567."
        self.assert_recognizes(source, [("IP_ADDRESS", "192.168.1.105"), ("IP_ADDRESS", "2001:db8::105"),
                                      ("IP_ADDRESS", "::ffff:192.0.2.8"), ("MAC_ADDRESS", "02:33:44:55:66:77"),
                                      ("PHONE_NUMBER", "+961 71 234 567")])
        self.assertEqual(self.detector.suggest("999.168.1.105", ["IP_ADDRESS", "PHONE_NUMBER"]), [])

    def test_urls_emails_and_financial_validation(self):
        source = "آدم＠example．com؛ (https://example.com/a?q=123), IBAN: GB82 WEST 1234 5698 7654 32; BIC: DEUTDEFF."
        self.assert_recognizes(source, [("EMAIL_ADDRESS", "آدم＠example．com"), ("URL", "https://example.com/a?q=123"),
                                      ("IBAN_CODE", "GB82 WEST 1234 5698 7654 32"), ("SWIFT_BIC", "DEUTDEFF")])
        self.assertEqual(self.detector.suggest("GB81 WEST 1234 5698 7654 32, BIC: abcd; Routing number: 021000022",
                                              ["IBAN_CODE", "SWIFT_BIC", "ROUTING_NUMBER"]), [])
        self.assert_recognizes("Routing number: 021000021", [("ROUTING_NUMBER", "021000021")])

    def test_credentials_and_document_fields_preserve_full_unicode_boundaries(self):
        for lang, source, expected in [
            ("en", 'Passport AB1234567. Password: "x;Y! €٣";PIN: 4829; CVV: 373',
             [("PASSPORT", "AB1234567"), ("PASSWORD", "x;Y! €٣"), ("PIN", "4829"), ("CREDIT_CARD_CVV", "373")]),
            ("fr", "Passeport : FR9876543, mot de passe: aB;4!; Clé API: fake_apikey_1234",
             [("PASSPORT", "FR9876543"), ("PASSWORD", "aB;4!"), ("API_KEY", "fake_apikey_1234")]),
            ("es", "DNI: ٤٤٤١٢٣٤٥A; contraseña: R8!eclipse4",
             [("NATIONAL_ID", "٤٤٤١٢٣٤٥A"), ("PASSWORD", "R8!eclipse4")]),
            ("ar", "🧪 رقم جواز السفر：AB١٢٣٤٥٦٧؛ كلمة المرور: أبي!٣x؛ الرقم السري: ٤٨٣٢",
             [("PASSPORT", "AB١٢٣٤٥٦٧"), ("PASSWORD", "أبي!٣x"), ("PIN", "٤٨٣٢")]),
        ]:
            with self.subTest(language=lang):
                self.assert_recognizes(source, expected, lang)

    def test_url_crosses_legacy_nlp_window_with_full_source_boundaries(self):
        url = "https://example.com/" + "a" * 1900
        source = "🧭" + "x " * 9420 + url + ", end."
        self.assert_recognizes(source, [("URL", url)])

    def test_dates_require_possible_calendar_values(self):
        self.assert_recognizes("Valid ٢٠٢٤‑٠٢‑٢٩; invalid 2023-02-29 and 4111-1111-1111-1112",
                               [("DATE_TIME", "٢٠٢٤‑٠٢‑٢٩")])
        self.assert_recognizes("Fecha de nacimiento: ٢٩/٠٢/٢٠٢٤; hora: ٠٩:١٢",
                               [("DATE_OF_BIRTH", "٢٩/٠٢/٢٠٢٤"), ("TIME", "٠٩:١٢")], "es")
        self.assertEqual(self.detector.suggest("Date: 31.02.2024", ["DATE_TIME"]), [])


class ReconciliationTests(unittest.TestCase):
    def select(self, text, candidates, enabled=None):
        enabled = enabled or {"PERSON", "GIVEN_NAME", "FAMILY_NAME"}
        return select_nonoverlapping(ConfidenceRanking().rank(reconcile(text, candidates, enabled)))

    def test_name_parts_merge_only_with_compatible_provenance_and_gap(self):
        text = "🧭هِبة سُويدان، Ana\nMarín; Lila\tDurand"
        items = [prediction(text, name, role, model) for name, role, model in [
            ("هِبة", "GIVEN_NAME", "one"), ("سُويدان", "FAMILY_NAME", "one"),
            ("Ana", "GIVEN_NAME", "one"), ("Marín", "FAMILY_NAME", "one"),
            ("Lila", "GIVEN_NAME", "one"), ("Durand", "FAMILY_NAME", "two"),
        ]]
        results = self.select(text, items)
        self.assertEqual([item["text"] for item in results], ["هِبة سُويدان", "Ana", "Marín", "Lila", "Durand"])
        self.assertEqual(results[0]["entity_type"], "PERSON")
        self.assertEqual(len(self.select(text, items, {"GIVEN_NAME", "FAMILY_NAME"})), 6)

    def test_neighboring_people_and_punctuation_stay_separate(self):
        text = "Jo Silva Ana Cruz, Mei Tran"
        names = ("Jo", "Silva", "Ana", "Cruz", "Mei", "Tran")
        items = [prediction(text, name, ("GIVEN_NAME", "FAMILY_NAME")[index % 2], "one")
                 for index, name in enumerate(names)]
        self.assertEqual([item["text"] for item in self.select(text, items)], ["Jo Silva", "Ana Cruz", "Mei Tran"])

    def test_document_completion_uses_a_bounded_whole_token(self):
        text = "🧭 AB١٢٣٤٥٦٧, 1234567; XAB1234567Z"
        items = [prediction(text, "١٢٣٤٥٦٧", "PASSPORT", "one"),
                 prediction(text, "1234567", "DRIVER_LICENSE", "two"),
                 prediction(text, "1234567", "PASSPORT", "one", offset=25)]
        self.assertEqual([item["text"] for item in self.select(text, items, {"PASSPORT", "DRIVER_LICENSE"})],
                         ["AB١٢٣٤٥٦٧", "1234567", "1234567"])

    def test_independent_support_beats_incompatible_model_scores(self):
        text = "😀 María Núñez"
        predictions = [prediction(text, "María Núñez", "PERSON", "one", .61),
                       prediction(text, "María", "PERSON", "two", .60),
                       prediction(text, "María", "LOCATION", "three", .99)]
        result, = self.select(text, predictions)
        self.assertEqual(result["text"], "María Núñez")
        self.assertEqual(result["provenance"], ["one", "two"])
