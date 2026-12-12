import importlib.util
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from run_full_local_parity import stats


class SummaryTest(unittest.TestCase):
    def test_uses_sample_sem_not_standard_deviation(self):
        summary=stats([0,0.5,1])
        self.assertEqual(summary['mean'],0.5)
        self.assertAlmostEqual(summary['sample_sem'],math.sqrt(1/12))

    def test_rejects_incomplete_and_invalid_measurements(self):
        for values in ([1], [1,1], [1,1,1,1], [0,1,float('nan')], [0,1,1.1]):
            with self.assertRaises(ValueError):stats(values)
