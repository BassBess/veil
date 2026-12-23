from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import unittest
from unicodedata import normalize
from unittest.mock import patch

from veil_engine.catalog import SUPPORTED_ENTITIES
from veil_engine.components import Capability, EngineError, Request, VeilRanking, algorithms, select_nonoverlapping
from veil_engine.contextual import ContextualCandidates, ContextualLinear
from veil_engine.detector import VeilDetector
from veil_engine.detection_options import filter_candidates, literal_matches
from veil_engine.pipeline import SharedCore, run_detection
from veil_engine.model_store import Store
from veil_engine.profiles import Profiles
from veil_engine.reconciliation import (
    TaxonomyFusion, corroborated_full_names, reconcile, recover_arabic_names, respect_anchors,
)
from veil_engine.runtime import ModelSessions


def proposal(text, value, code, model):
    start = text.index(value)
    return {"start": start, "end": start + len(value), "text": value, "entity_type": code,
            "confidence": .4, "provenance": [model], "native_labels": [code + "-native"]}


class StructuredIntelligence(unittest.TestCase):
    def test_model_email_label_requires_an_address_shape(self):
        source = "Contact morgan@example.org twice: autre＠exemple.fr; mail [at] example [dot] org."
        detector = VeilDetector("en", legacy_nlp=False)
        guard = [[], []]
        detections = detector.detect(source, ["EMAIL_ADDRESS"], guard=guard)
        ordinary_word = proposal(source, "twice", "EMAIL_ADDRESS", "local")
        self.assertEqual(respect_anchors([ordinary_word], *guard), [])
        explicit_phrase = {**ordinary_word, "source": "custom phrase"}
        self.assertEqual(respect_anchors([explicit_phrase], *guard), [explicit_phrase])
        self.assertEqual(
            [item["text"] for item in detections if item.get("evidence") == "validated"],
            ["mail [at] example [dot] org", "morgan@example.org", "autre＠exemple.fr"],
        )

    def test_four_language_fields_and_international_numbers(self):
        for language, source, expected in [
            ("en", "☎ +44 7700 900678; Employee number is HR-291842; postal code: W1A 1HQ",
             [("PHONE_NUMBER", "+44 7700 900678"), ("EMPLOYEE_ID", "HR-291842"), ("POSTAL_CODE", "W1A 1HQ")]),
            ("fr", "📎 Matricule : RH-184625 ; numéro de dossier médical : DSR-735281 ; code PIN : 8247",
             [("EMPLOYEE_ID", "RH-184625"), ("MEDICAL_ID", "DSR-735281"), ("PIN", "8247")]),
            ("es", "DNI: 29831547N; número de empleado es RH-309521; cuenta bancaria: 7192 8365 02",
             [("NATIONAL_ID", "29831547N"), ("EMPLOYEE_ID", "RH-309521"), ("BANK_ACCOUNT", "7192 8365 02")]),
            ("ar", "🧭 الرقم الوظيفي هو أ-٢٧٤٦٩ ورمز الدخول السري هو ٤٨٢٥؛ هاتف: ＋٩٦١ ٧٠ ٢٤٦ ٨١٣",
             [("EMPLOYEE_ID", "أ-٢٧٤٦٩"), ("PIN", "٤٨٢٥"), ("PHONE_NUMBER", "＋٩٦١ ٧٠ ٢٤٦ ٨١٣")]),
        ]:
            with self.subTest(language=language):
                items = VeilDetector(language, legacy_nlp=False).suggest(
                    source, [*{code for code, _ in expected}, "PHONE_NUMBER"])
                self.assertEqual([(item["entity_type"], item["text"]) for item in items], expected)
                self.assertTrue(all(source[item["start"]:item["end"]] == item["text"] for item in items))

    def test_low_specificity_predictions_need_shape_or_context(self):
        cases = [
            ("AGE", "Iteration 27", "27", False),
            ("AGE", "Age: 27", "27", True),
            ("AGE", "Elle a 27 ans", "27", True),
            ("AGE", "Tiene ٢٧ años", "٢٧", True),
            ("AGE", "العمر: ٢٧", "٢٧", True),
            ("TIME", "Q4:24 Q1", "Q4:24 Q1", False),
            ("TIME", "Departs at 9:24 pm", "9:24 pm", True),
            ("POSTAL_CODE", "Intervals: 18 19", "18 19", False),
            ("POSTAL_CODE", "Code postal: 75001", "75001", True),
            ("ACCOUNT_NUMBER", "Queue length: 7", "7", False),
            ("ACCOUNT_NUMBER", "Account number: 7", "7", True),
            ("LICENSE_PLATE", "Queue P1", "P1", False),
            ("LICENSE_PLATE", "License plate: P1", "P1", True),
            ("PHONE_NUMBER", "20 16 12 8 4 0", "20 16 12 8 4 0", False),
            ("PHONE_NUMBER", "Contact 06 12 34 56 78", "06 12 34 56 78", True),
            ("SECRET", "use seta(buffer)", "seta", False),
            ("SECRET", "client secret: Fc91-xyZ03", "Fc91-xyZ03", True),
            ("URL", "api.semaphore", "api.se", False),
            ("URL", "Portal: api.se", "api.se", True),
        ]
        from veil_engine.structured import normalize as normalize_source
        for code, source, value, expected in cases:
            with self.subTest(code=code, source=source):
                hit = proposal(source, value, code, "fixture")
                self.assertEqual(bool(respect_anchors([hit], [], normalized=normalize_source(source))), expected)

    def test_technical_numbers_do_not_become_identifiers(self):
        source = "Version is 14.20.718. Colour: #184AB2. 3481 + 2964 = 6445. Asset TAG-770012. See 1999."
        self.assertEqual(VeilDetector("en", legacy_nlp=False).suggest(source, ["PHONE_NUMBER"]), [])

    def test_calendar_context_disambiguates_homographs_in_all_languages(self):
        for language, cue, value in [
            ("en", "month of ", "June"), ("fr", "mois d’", "avril"),
            ("es", "mes de ", "enero"), ("ar", "شهر ", "آذار"),
        ]:
            text = f"🧭 {cue}{value}; {value}."
            hit = proposal(text, value, "CITY", "model")
            repeat_start = text.rindex(value)
            accepted, suppressed = filter_candidates(text, [hit, {**hit, "start": repeat_start,
                                                     "end": repeat_start + len(value)}], {"language": language})
            self.assertEqual(accepted[0]["start"], repeat_start)
            self.assertEqual(suppressed[0]["start"], text.index(value))

    def test_unrelated_location_subtypes_do_not_corroborate_each_other(self):
        text = "🧭 Giverny"
        city = proposal(text, "Giverny", "CITY", "two")
        generic = proposal(text, "Giverny", "LOCATION", "one")
        fused, = TaxonomyFusion().fuse([generic, city])
        self.assertEqual(fused["entity_type"], "CITY")
        self.assertEqual(fused["provenance"], ["one", "two"])
        self.assertEqual(set(fused["native_labels"]), {"LOCATION-native", "CITY-native"})
        unrelated = proposal(text, "Giverny", "COUNTRY", "three")
        result = {item["entity_type"]: item for item in TaxonomyFusion().fuse([generic, city, unrelated])}
        self.assertEqual(result["CITY"]["provenance"], ["two"])
        self.assertEqual(result["COUNTRY"]["provenance"], ["three"])

    def test_corroborated_span_can_replace_weak_core_and_cannot_override_user_phrase(self):
        text = "📎 38 Aspen Road, suite 8"
        registry = algorithms()

        class Stub:
            def __init__(self, item):
                self.item = item

            def detect(self, request):
                return [self.item]

        core = Stub({key: value for key, value in proposal(text, "38 Aspen Road", "STREET_ADDRESS", "none").items()
                     if key not in {"provenance", "native_labels"}})
        steps = []
        for model in ("first", "second"):
            registry.register(model, model, Stub(proposal(text, "38 Aspen Road, suite 8", "STREET_ADDRESS", model)),
                              Capability.DETECT)
            steps.append({"component": model, "capability": Capability.DETECT})
        steps.extend([{"component": "taxonomy-aware", "capability": Capability.FUSE},
                      {"component": "veil-ranking", "capability": Capability.RANK}])
        profile = {"budget": {}, "languages": ["en"], "legacy_nlp": False, "steps": steps}
        result = run_detection(text, ["STREET_ADDRESS"], "en", registry=registry, core=core, profile=profile)
        self.assertEqual([item["text"] for item in result["detections"]], ["38 Aspen Road, suite 8"])
        result = run_detection(text, ["PERSON", "STREET_ADDRESS"], "en", registry=registry, profile=profile,
                               rules=[{"entity_type": "PERSON", "phrase": "Aspen Road"}])
        self.assertEqual([(item["entity_type"], item["text"]) for item in result["detections"]],
                         [("PERSON", "Aspen Road")])


class ContextualIntelligence(unittest.TestCase):
    def request(self, text, language, limit=1024):
        return Request(text, language, SUPPORTED_ENTITIES, [], lambda: None, lambda function: function(),
                       candidate_limit=limit)

    def test_fields_use_source_offsets_in_each_language(self):
        for language, header, name in [
            ("en", "Full name: ", "Ruth O’Riley"),
            ("fr", "Nom : ", normalize("NFD", "Maëlle d’Arcy")),
            ("es", "Nombre: ", "Maribel Díaz-Paz"),
            ("ar", "الاسم الكامل: ", "أَمل بنت ناصر"),
        ]:
            text = "🧭 " + header + name + "؛"
            request = self.request(text, language)
            region, = ContextualCandidates().generate(request)
            self.assertEqual(text[region["start"]:region["end"]], name)
            self.assertEqual(region["hint"], "PERSON")

    def test_releases_transient_legacy_analyzer_cycles_between_requests(self):
        with (patch("veil_engine.detector.VeilDetector") as detector,
              patch("veil_engine.pipeline.gc.collect") as collect):
            detector.return_value.detect.return_value = []
            SharedCore(legacy_nlp=False).detect(self.request("", "en"))
            collect.assert_not_called()
            SharedCore(legacy_nlp=True).detect(self.request("", "en"))
            collect.assert_called_once()

    def test_candidate_limit_fails_closed_and_artifact_failure_is_explicit(self):
        with self.assertRaisesRegex(EngineError, "candidate limit"):
            ContextualCandidates().generate(self.request("Name: Ruth Archer; Name: Zora Quinn.", "en", 1))
        with TemporaryDirectory() as root:
            missing = ContextualLinear(Path(root) / "missing.json")
            with self.assertRaisesRegex(EngineError, "artifact is missing or invalid"):
                missing.classify(self.request("Fictional text.", "en"), [])

    def test_optional_profile_aborts_on_missing_artifact(self):
        profile = {"languages": ["en"], "legacy_nlp": False, "budget": {}, "steps": [
            {"component": "contextual-regions", "capability": Capability.GENERATE, "max_candidates": 20},
            {"component": "contextual-linear", "capability": Capability.CLASSIFY},
            {"component": "exact-span", "capability": Capability.FUSE},
            {"component": "veil-ranking", "capability": Capability.RANK},
        ]}
        text = "Name: Cara Reeves; Email: test@example.com"
        metrics = []
        with patch("veil_engine.contextual.DIGEST", "broken"):
            with self.assertRaisesRegex(EngineError, "artifact is missing or invalid"):
                run_detection(text, None, "en", profile=profile, metrics=metrics)
        self.assertTrue(any(item["failures"] for item in metrics if item["component"] == "contextual-linear"))
        profile["steps"] = profile["steps"][-2:]
        self.assertEqual([hit["text"] for hit in run_detection(text, None, "en", profile=profile)["detections"]],
                         ["test@example.com"])

    def test_profile_configuration_round_trips_and_runs_offline(self):
        with TemporaryDirectory() as root, Store(Path(root)) as store:
            profiles = Profiles(store, algorithms(), ModelSessions())
            profile = {"name": "Fictional local classifier", "schema": 1, "policy": "static",
                       "legacy_nlp": False, "languages": ["ar"], "budget": {}, "steps": [
                           {"component": "contextual-regions", "capability": Capability.GENERATE, "max_candidates": 64},
                           {"component": "contextual-linear", "capability": Capability.CLASSIFY},
                           {"component": "learned-fusion", "capability": Capability.FUSE},
                           {"component": "veil-ranking", "capability": Capability.RANK},
                       ]}
            saved = profiles.save(profile)
            profiles.activate(saved["id"])
            actual = profiles.get(saved["id"])
            self.assertEqual(actual["steps"], profile["steps"])
            with patch.object(socket.socket, "connect", side_effect=AssertionError("No network")):
                found = run_detection("🧭 الاسم: أمل بنت ناصر؛ contact@example.com", None, "ar", profile=actual)
            self.assertIn("contact@example.com", [hit["text"] for hit in found["detections"]])
            actual["steps"][0]["max_candidates"] = 2
            with self.assertRaisesRegex(EngineError, "limit"):
                profiles.validate(actual)

    def test_learned_ranking_changes_only_equally_grounded_exact_conflicts(self):
        source = "🧭 Pont des Pins"
        place = {**proposal(source, "Pont des Pins", "LOCATION", "one"), "fusion_score": .15}
        company = {**proposal(source, "Pont des Pins", "ORGANIZATION", "two"), "fusion_score": .85}
        short = {**proposal(source, "Pins", "PERSON", "two"), "fusion_score": .99}
        selected, = select_nonoverlapping(VeilRanking().rank([place, short, company]))
        self.assertEqual(selected["entity_type"], "ORGANIZATION")
        selected, = select_nonoverlapping(VeilRanking().rank([{**place, "evidence": "field"}, short, company]))
        self.assertEqual(selected["entity_type"], "LOCATION")


class MentionConsistency(unittest.TestCase):
    def test_only_explicit_unique_organization_acronyms_propagate(self):
        source = ("CTS referred to a technical metric. Cedar Technology Services (CTS) replied. "
                  "CTS followed up. CTSA remained public.")
        items = [proposal(source, "Cedar Technology Services", "ORGANIZATION", model)
                 for model in ("first", "second")]
        detections = reconcile(source, items, {"ORGANIZATION"})
        aliases = [s for s in detections if s.get("source") == "document acronym"]
        self.assertEqual([s["start"] for s in aliases],
                         [source.index("(CTS)") + 1, source.index("CTS followed")])
        self.assertEqual(len(reconcile(source, items[:1], {"ORGANIZATION"})), 1)

    def test_model_order_cannot_change_equally_supported_arbitration(self):
        source = "Nova Guild"
        items = [proposal(source, source, "ORGANIZATION", "first"),
                 proposal(source, source, "PERSON", "second")]
        before = select_nonoverlapping(VeilRanking().rank(TaxonomyFusion().fuse(items)))
        after = select_nonoverlapping(VeilRanking().rank(TaxonomyFusion().fuse(reversed(items))))
        self.assertEqual(before, after)

    def test_exact_parent_child_support_favors_full_name_over_supported_fragment(self):
        source = "🧭 Zora Quinn"
        items = [proposal(source, value, kind, model) for value, kind, model in (
            ("Zora", "PERSON", "first"), ("Zora", "GIVEN_NAME", "second"),
            ("Quinn", "FAMILY_NAME", "second"),
        )]
        result = reconcile(source, TaxonomyFusion().fuse(items), {"PERSON", "GIVEN_NAME", "FAMILY_NAME"})
        selected, = select_nonoverlapping(VeilRanking().rank(result))
        self.assertEqual(selected["text"], "Zora Quinn")

    def test_hidden_name_parts_only_complete_independently_supported_names(self):
        for given, family, other in (
            ("Jean", "Martin", "Hill"), ("Élodie", "Lefèvre", "Moreau"),
            ("Lucía", "Núñez", "Torres"), ("سامر", "محمود", "ناصر"),
        ):
            with self.subTest(given=given):
                full = f"{given} {family}"
                source = f"🙂 {full}. {full}. {given} {other}."
                parent = [proposal(source, given, "PERSON", "first")]
                parts = []
                for name in (family, other):
                    for offset in (match.start() for match in literal_matches(source, f"{given} {name}")):
                        for start, value, code in (
                            (offset, given, "GIVEN_NAME"), (offset + len(given) + 1, name, "FAMILY_NAME")
                        ):
                            parts.append({**proposal(source, value, code, "second"),
                                          "start": start, "end": start + len(value)})
                for seed in (parent, [proposal(source, full, "PERSON", "first")]):
                    matches = corroborated_full_names(source, seed, parts)
                    self.assertEqual([(hit["text"], hit["start"]) for hit in matches],
                                     [(full, 2), (full, len(full) + 4)])
                self.assertEqual(corroborated_full_names(source, [], parts), [])

    def test_repeats_require_full_normalized_literal_and_fragment_evidence(self):
        for full, repeat, fragment, different in [
            ("Maëlle D’Arcy-Legrand", normalize("NFD", "Maëlle D'Arcy-Legrand"), "Legrand", "Élodie Legrand"),
            ("أَمل بنت ناصر", "أَمل بنت ناصر", "ناصر", "رنا ناصر"),
        ]:
            source = f"🙂 {full}; {repeat}; {different}; {repeat}."
            repeat_start = len(f"🙂 {full}; ")
            fragment_start = source.index(fragment, repeat_start)
            names = [proposal(source, full, "PERSON", model) for model in ("first", "second")]
            names += [
                {**proposal(source, fragment, "FAMILY_NAME", "first"), "start": fragment_start,
                 "end": fragment_start + len(fragment)}
            ]
            detections = reconcile(source, names, {"PERSON", "GIVEN_NAME", "FAMILY_NAME"})
            inferred, = (hit for hit in detections if hit.get("source") == "document name consistency")
            self.assertEqual((inferred["start"], inferred["text"]), (repeat_start, repeat))

    def test_mixed_arabic_rescan_requires_matching_independent_name_evidence(self):
        passage = "يعيش سامر محمود في بيروت"
        source = f"🧭 For review. {passage}. Next."
        existing_part = proposal(source, "سامر", "GIVEN_NAME", "second")
        existing_person = proposal(source, "سامر محمود", "PERSON", "first")

        def detect(local_text):
            self.assertEqual(local_text, passage)
            return [proposal(local_text, value, "PERSON", "first")
                    for value in ("سامر محمود", "في بيروت")]

        recovered, = recover_arabic_names(source, [], [existing_part], detect)
        self.assertEqual((recovered["start"], recovered["end"], recovered["text"]),
                         (existing_person["start"], existing_person["end"], existing_person["text"]))
        self.assertEqual(recovered["provenance"], ["first", "second"])
        self.assertEqual(recover_arabic_names(source, [existing_person], [existing_part], detect), [])
        self.assertEqual(recover_arabic_names(
            source, [], [{**existing_part, "provenance": ["first"]}], detect), [])

    def test_diacritics_and_compound_names_add_no_neighboring_person(self):
        text = "Ana Díaz-Paz Vela; نُور أبو رامي"
        items = [proposal(text, value, kind, "first") for value, kind in (
            ("Ana", "GIVEN_NAME"), ("Díaz-Paz Vela", "FAMILY_NAME"),
            ("نُور", "GIVEN_NAME"), ("أبو رامي", "FAMILY_NAME"),
        )]
        merged = reconcile(text, items, {"PERSON", "GIVEN_NAME", "FAMILY_NAME"})
        self.assertEqual([hit["text"] for hit in merged if hit["entity_type"] == "PERSON"],
                         ["Ana Díaz-Paz Vela", "نُور أبو رامي"])
