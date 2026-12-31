import unittest

from veil_engine.components import Capability, algorithms
from veil_engine.detector import VeilDetector
from veil_engine.pipeline import run_detection
from veil_engine.structured import scan, normalize

CODES = {"PASSWORD", "USERNAME", "PIN", "API_KEY"}


class CredentialContextTests(unittest.TestCase):
    def credentials(self, source):
        items, _ = scan(source, normalize(source), lambda _: False)
        return [(item["entity_type"], source[item["start"]:item["end"]])
                for item in items if item["entity_type"] in CODES]

    def test_arabic_and_mixed_script_values_have_exact_offsets(self):
        cases = [
            ("🧭 وكلمة المرور الخاصة بي هي BlueTiger123.", "BlueTiger123"),
            ("وَكَلِمَةُ الْمُرُورِ الخاصة بي هي «قمر سرّي ٣!.»؛", "قمر سرّي ٣!."),
            ("فكلمة المرور هي أبجد٧Beta‑!", "أبجد٧Beta‑!"),
            ("وكلمة السر الخاصة بنا هي Moon٣-test.", "Moon٣-test"),
            ("كلمة المرور الخاصة بنا: 'a phrase with spaces.'", "a phrase with spaces."),
            ("كلمة المرور الخاصة بي هي ١٢٣٤٥٦٧٨٩.", "١٢٣٤٥٦٧٨٩"),
        ]
        for text, value in cases:
            with self.subTest(text=text):
                self.assertEqual(self.credentials(text), [("PASSWORD", value)])

    def test_other_languages_and_neighboring_entities(self):
        cases = [
            ("My password is VioletOtter93! and my username is pilot_28.",
             [("PASSWORD", "VioletOtter93!"), ("USERNAME", "pilot_28")]),
            ("Mon mot de passe est Octobre#29. Mon code PIN est ９３８４.",
             [("PASSWORD", "Octobre#29"), ("PIN", "９３８４")]),
            ("Mi contraseña es Brisa#82;mi usuario es nube7.",
             [("PASSWORD", "Brisa#82"), ("USERNAME", "nube7")]),
            ("وكلمة المرور هي BlueTiger123؛ اسم المستخدم: demo_88",
             [("USERNAME", "demo_88"), ("PASSWORD", "BlueTiger123")]),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertCountEqual(self.credentials(text), expected)

    def test_bare_handle_excludes_sentence_period_but_quoted_value_is_literal(self):
        for label in ("Username", "Nom d’utilisateur", "Nombre de usuario", "اسم المستخدم"):
            with self.subTest(label=label):
                self.assertEqual(self.credentials(f"🧭 {label}: @lune.reef_7. Next."),
                                 [("USERNAME", "@lune.reef_7")])
                self.assertEqual(self.credentials(f'{label}: "@lune.reef_7."'),
                                 [("USERNAME", "@lune.reef_7.")])
        self.assertEqual(self.credentials("Password: violet_79."), [("PASSWORD", "violet_79.")])

    def test_prose_and_ambiguous_unquoted_values_do_not_expand(self):
        for text in ("تم تغيير كلمة المرور الخاصة بي.", "كلمة المرور الخاصة بي هي خاطئة!",
                     "Password is weak.", "Password is Incorrect.", "Password is out-of-date.",
                     "The API key is unavailable.", "Password is\nBlueTiger123.",
                     "My password is «unterminated value.", "اسم المستخدم هو غير معروف.",
                     "The word password appears here."):
            with self.subTest(text=text):
                self.assertEqual(self.credentials(text), [])
        self.assertEqual(self.credentials('password: "starts with username is user_20"'),
                         [("PASSWORD", "starts with username is user_20")])

    def test_rules_pipeline_keeps_whole_password_and_nearby_passport(self):
        text = "🧭 وكلمة المرور الخاصة بي هي BlueTiger123؛ رقم جواز السفر: AB1234567."
        profile = {"languages": ["ar"], "legacy_nlp": False, "budget": {}, "steps": [
            {"component": "exact-span", "capability": "detection_fusion"},
            {"component": "veil-ranking", "capability": "entity_ranking"},
        ]}
        output = run_detection(text, sorted(CODES | {"PASSPORT"}), "ar", profile=profile)["detections"]
        self.assertEqual([(row["entity_type"], row["text"]) for row in output],
                         [("PASSWORD", "BlueTiger123"), ("PASSPORT", "AB1234567")])
        self.assertTrue(all(text[row["start"]:row["end"]] == row["text"] for row in output))
        self.assertEqual(VeilDetector("ar", legacy_nlp=False).suggest(text, ["USERNAME", "PIN"]), [])

    def test_declared_password_wins_against_neural_fragments(self):
        class Detector:
            def detect(self, request):
                start = request.text.index("BlueTiger123")
                return [
                    {"entity_type": code, "start": a, "end": b, "text": request.text[a:b],
                     "confidence": 1.0, "source": "local model", "provenance": ["fixture"]}
                    for code, a, b in [("USERNAME", start, start + 9), ("PIN", start + 11, start + 12)]
                ]

        registry = algorithms()
        registry.register("fake-detect", "Fictional detector", Detector(), Capability.DETECT)
        profile = {"languages": ["ar"], "legacy_nlp": False, "budget": {}, "steps": [
            {"component": "fake-detect", "capability": "span_detection"},
            {"component": "exact-span", "capability": "detection_fusion"},
            {"component": "veil-ranking", "capability": "entity_ranking"},
        ]}
        text = "وكلمة المرور الخاصة بي هي BlueTiger123."
        for codes, expected in [(CODES, [("PASSWORD", "BlueTiger123")]), (CODES - {"PASSWORD"}, [])]:
            result = run_detection(text, sorted(codes), "ar", profile=profile, registry=registry)
            self.assertEqual([(row["entity_type"], row["text"]) for row in result["detections"]], expected)
