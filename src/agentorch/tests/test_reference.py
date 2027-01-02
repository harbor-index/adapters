import unittest
from pathlib import Path
from runpy import run_path

import agentorch

adapt_reference_steps = run_path(
    Path(agentorch.__file__).with_name("task-template") / "tests" / "evaluate.py"
)["adapt_reference_steps"]


class ReferenceTests(unittest.TestCase):
    def test_bulk_append_uses_single_row_calls_inside_the_try(self):
        tool = "google_sheets.add_spreadsheet_row_v4"
        rows = {"kind": "output_ref", "binding": "contacts", "path": ["rows"]}
        sheet = {"kind": "input_ref", "path": ["parameters", "Region"]}
        catch = [{"kind": "return", "value": {"kind": "literal", "value": False}}]
        plan = [
            {
                "kind": "try",
                "body": [
                    {
                        "id": "p34",
                        "kind": "call",
                        "tool": tool,
                        "arguments": {"sheet": sheet, "rows": rows},
                        "bind": "append",
                    }
                ],
                "catch": catch,
            }
        ]

        adapt_reference_steps(plan)

        self.assertEqual(
            plan[0]["catch"],
            [{"kind": "return", "value": {"kind": "literal", "value": False}}],
        )
        loop = plan[0]["body"][0]
        self.assertEqual(loop["kind"], "foreach")
        self.assertEqual(loop["items"], rows)
        self.assertEqual(
            loop["body"],
            [
                {
                    "id": "p34",
                    "kind": "call",
                    "tool": tool,
                    "arguments": {
                        "sheet": sheet,
                        "data": {
                            "kind": "loop_ref",
                            "binding": loop["item_bind"],
                            "path": [],
                        },
                    },
                    "bind": "append",
                }
            ],
        )
        self.assertEqual(len(plan[0]["body"]), 1)
