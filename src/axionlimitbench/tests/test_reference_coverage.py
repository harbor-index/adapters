from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

from axionlimitbench.adapter import AxionLimitBenchAdapter


def entry(plane, *additional, excluded=False):
    return SimpleNamespace(plane=plane, also_published_types=additional, excluded=excluded)


class ReferenceCoverageTest(TestCase):
    def setUp(self):
        self.adapter = AxionLimitBenchAdapter(Path("tasks"))
        self.adapter._ev = SimpleNamespace(
            _authoritative_coupling=lambda e: e.plane,
            _PLANE_ALIASES={("ScalarNucleon", "ScalarBaryon")},
        )

    def test_missing_or_excluded_reference_cannot_grade_headline(self):
        self.adapter._entries_by_paper = {
            "2002.01796": [entry("DarkPhoton", "AxionPhoton")],
            "excluded": [entry("DarkPhoton", "AxionPhoton"), entry("AxionPhoton", excluded=True)],
        }
        self.assertEqual(self.adapter._select(["2002.01796", "excluded"]), [])

    def test_other_entries_and_scorer_aliases_supply_references(self):
        self.adapter._entries_by_paper = {
            "both": [entry("DarkPhoton", "AxionPhoton"), entry("AxionPhoton")],
            "2303.00778": [entry("ScalarNucleon", "ScalarBaryon")],
        }
        ids = ["both", "2303.00778"]
        self.assertEqual(self.adapter._select(ids), ids)
