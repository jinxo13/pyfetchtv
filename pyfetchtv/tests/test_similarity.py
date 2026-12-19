import unittest

from pyfetchtv.api.helpers.similarity import trigram_similarity, trigrams


class TrigramTests(unittest.TestCase):
    """Scores as the fuzzy-match package's trigram() gave them (checked on 13,000 pairs when it was replaced)"""

    def test_pieces_of_each_word_padded_and_lower_case(self):
        self.assertEqual(trigrams("Ab"), {"  a", " ab", "ab "})
        self.assertEqual(trigrams("a-B"), {"  a", " a ", "  b", " b "})
        self.assertEqual(trigrams(""), set())
        self.assertEqual(trigrams(None), set())
        self.assertEqual(trigrams(" -- "), set())

    def test_scores(self):
        self.assertEqual(trigram_similarity("Doctor Who", "doctor who"), 1.0)
        self.assertEqual(trigram_similarity("Doctor Who", "Lego Masters"), 0.0)
        self.assertEqual(trigram_similarity("Doctor Who", "Grand Designs"), 0.041667)
        self.assertEqual(trigram_similarity("The Chase Australia", "chase"), 0.3)
        self.assertEqual(trigram_similarity("MasterChef Australia", "Masterchef"), 0.52381)
        self.assertEqual(trigram_similarity("Tom & Jerry", "tom and jerry"), 0.714286)

    def test_symmetric(self):
        self.assertEqual(trigram_similarity("Test Cricket", "Cricket"), trigram_similarity("Cricket", "Test Cricket"))

    def test_nothing_to_compare_scores_zero(self):
        # fuzzy-match returned None here, which made max() fail
        self.assertEqual(trigram_similarity("", ""), 0.0)
        self.assertEqual(trigram_similarity("", "News"), 0.0)
