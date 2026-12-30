"""Check the inclusive run-range criterion independently of reported SEM."""

import unittest
from unittest.mock import patch

import check_pairs


class RunRangeTest(unittest.TestCase):
    def overlap(self, direct, harbor):
        scores = {
            (r, task, arm): int(i < count)
            for arm, counts in zip(check_pairs.ARMS, (direct, harbor))
            for r, count in enumerate(counts, 1)
            for i, task in enumerate(check_pairs.PARITY_IDS)
        }
        with patch.object(check_pairs, "ROUNDS", (1, 2, 3)):
            return check_pairs.summarize(scores)["overlap"]

    def test_shared_endpoint_with_disjoint_sem_intervals(self):
        self.assertTrue(self.overlap([20, 20, 25], [25, 30, 30]))

    def test_gap_in_either_direction(self):
        low, high = [20, 20, 25], [26, 30, 30]
        self.assertFalse(self.overlap(low, high))
        self.assertFalse(self.overlap(high, low))
