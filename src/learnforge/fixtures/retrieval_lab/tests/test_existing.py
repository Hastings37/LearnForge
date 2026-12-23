import unittest

from retrieval import rank, score


class ExistingContract(unittest.TestCase):
    def test_known_term_scores_positive(self):
        self.assertGreater(score("retrieval", "retrieval system"), 0)

    def test_rank_returns_all_documents(self):
        self.assertEqual(sorted(rank("graph", ["graph", "table"])), [0, 1])
