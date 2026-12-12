"""Publisher-scorer fixtures for fragment, annotator and entity accounting."""
import unittest



class PublisherFixture(unittest.TestCase):
    def test_source_aligned_annotators_and_entity_grouping(self):
        from importlib.util import module_from_spec, spec_from_file_location
        from measurements import SCORER
        import spacy

        spec = spec_from_file_location("phase75_tab_fixture", SCORER)
        publisher = module_from_spec(spec)
        spec.loader.exec_module(publisher)
        text = "Mára met Mára. Request 24/11."
        def item(identity, start, end, category, policy):
            return {"entity_id": identity, "start_offset": start, "end_offset": end,
                    "entity_type": category, "identifier_type": policy}

        annotations = {
            "one": {"entity_mentions": [item("p", 0, 4, "PERSON", "DIRECT"), item("p", 9, 13, "PERSON", "DIRECT")]},
            "two": {"entity_mentions": [item("c", 23, 28, "CODE", "QUASI")]},
            "empty": {"entity_mentions": []},
        }
        gold = publisher.GoldDocument("fixture", text, annotations, spacy.blank("en")(text))
        self.assertEqual(list(gold.split_by_tokens(23, 28)), [(23, 25), (26, 28)])
        one = publisher.MaskedDocument("fixture", [(0, 4)])
        both = publisher.MaskedDocument("fixture", [(0, 4), (9, 13)])
        direct, = gold.get_entities_to_mask(True, False)
        self.assertFalse(gold.is_masked(one, direct))
        self.assertTrue(gold.is_masked(both, direct))
        scorer = publisher.GoldCorpus.__new__(publisher.GoldCorpus)
        scorer.documents = {"fixture": gold}
        self.assertEqual(scorer.get_entity_recall([one], True, False), 0)
        self.assertEqual(scorer.get_entity_recall([both], True, False), 1)
        self.assertEqual(scorer.get_precision([both], publisher.UniformTokenWeighting()), .5)


if __name__ == "__main__":
    unittest.main()
