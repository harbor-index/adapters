"""Generation checks. Run with: uv run python -m unittest discover -s tests"""

import json
import re
import tempfile
import unittest
from pathlib import Path

from prefertripplan import upstream
from prefertripplan.adapter import PACKAGE, PreferTripPlanAdapter

GENERATE_PLANS_SHA256 = (
    "92730124ed92d164dc122a7f79bec6255bbf68df9afc6cd7008752f0415b04a6"
)


class GenerationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name)
        cls.rows = {r["id"]: r for r in upstream.load_split("test")}
        PreferTripPlanAdapter(cls.out, include_infeasible=True).run()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_row_becomes_one_task(self):
        names = {p.name for p in self.out.iterdir()}
        self.assertEqual(names, {f"prefertripplan-{i:03d}" for i in range(1, 226)})

    def test_infeasible_rows_are_skipped_by_default(self):
        adapter = PreferTripPlanAdapter(self.out)
        ids = {r["id"] for r in adapter.select(list(self.rows.values()))}
        self.assertEqual(len(ids), 225 - len(adapter.infeasible))
        self.assertFalse(ids & {int(i) for i in adapter.infeasible})

    def test_parity_split_is_balanced(self):
        rows = PreferTripPlanAdapter(self.out, split="parity").select(
            list(self.rows.values())
        )
        self.assertEqual(
            [sum(r["level"] == x for r in rows) for x in ("easy", "medium", "hard")],
            [6, 6, 6],
        )

    def test_unknown_task_id_is_an_error(self):
        with self.assertRaises(ValueError):
            PreferTripPlanAdapter(self.out, task_ids=["999"]).run()

    def test_instruction_starts_with_the_upstream_prompt(self):
        source = upstream.fetch(
            f"{upstream.CODE_URL}/plan-generation/generate_plans.py",
            GENERATE_PLANS_SHA256,
        ).decode()
        prompt = source.split('PLANNER_INSTRUCTION_PTP = """')[1]
        trunk = prompt.split("Given information:")[0].rstrip()
        for task in self.out.iterdir():
            text = (task / "instruction.md").read_text(encoding="utf-8")
            self.assertTrue(text.startswith(trunk), task.name)

    def test_agent_sees_only_query_and_profile(self):
        """Structured constraints, labels and the reference plan stay out of agent files."""
        for i, row in self.rows.items():
            task = self.out / f"prefertripplan-{i:03d}"
            text = (task / "instruction.md").read_text(encoding="utf-8")
            self.assertIn(row["query"], text)
            self.assertIn(row["profile"], text)
            rest = text.replace(row["query"], "").replace(row["profile"], "")
            hidden = [
                row["preferences_json"],
                row["preferences_shorthand"],
                row["local_constraint"],
                row["reference_information"][:200],
            ]
            for p in json.loads(row["preferences_json"]):
                hidden += [p["trace"], p["rationale"]]
            for value in hidden:
                self.assertNotIn(value, rest)
            solution = (task / "solution" / "travel_plan.txt").read_text(
                encoding="utf-8"
            )
            for flight in re.findall(r"F\d{7}", solution):
                self.assertNotIn(flight, rest)

    def test_environment_is_identical_for_all_tasks(self):
        """One image serves the dataset, so nothing task-specific can be in it."""
        seen = {
            tuple(
                (p.name, p.read_bytes()) for p in sorted((t / "environment").iterdir())
            )
            for t in self.out.iterdir()
        }
        self.assertEqual(len(seen), 1)
        self.assertEqual(
            {name for name, _ in seen.pop()},
            {
                "Dockerfile",
                "_paths.py",
                "build_db.py",
                "db_tools.py",
                "schemas.py",
                "tripdb.py",
            },
        )

    def test_package_data_is_consistent(self):
        plans = json.loads((PACKAGE / "oracle_plans.json").read_text(encoding="utf-8"))
        self.assertEqual({int(i) for i in plans}, set(self.rows))


if __name__ == "__main__":
    unittest.main()
