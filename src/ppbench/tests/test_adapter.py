import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ppbench import Puzzle, load_dataset
from ppbench.benchmarks import DirectAskStrategy
from ppbench.benchmarks.strategies import direct_ask

from ppbench_adapter.adapter import (
    PencilPuzzleBenchAdapter,
    parity_task_names,
    task_name,
)


class AdapterTests(unittest.TestCase):
    def test_instruction_round_trips_upstream_prompts(self):
        record = load_dataset("golden")[0]
        puzzle = Puzzle.from_url(record["puzzlink_url"])
        with patch.object(direct_ask, "Agent", wraps=direct_ask.Agent) as agent:
            user_prompt = DirectAskStrategy().build_agent(puzzle, None, "x").prompt
            system_prompt = agent.call_args.kwargs["system_prompt"]

        name = task_name(record)
        with tempfile.TemporaryDirectory() as output:
            PencilPuzzleBenchAdapter(Path(output), task_ids=[name]).run()
            basename = name.split("/")[1]
            instruction = (Path(output) / basename / "instruction.md").read_bytes()

        system_start = b"<!-- PPBENCH_SYSTEM_PROMPT_BEGIN -->\n"
        self.assertTrue(instruction.startswith(system_start))
        system, user_section = instruction[len(system_start) :].split(
            b"\n<!-- PPBENCH_SYSTEM_PROMPT_END -->\n<!-- PPBENCH_USER_PROMPT_BEGIN -->\n",
            1,
        )
        user, suffix = user_section.split(b"\n<!-- PPBENCH_USER_PROMPT_END -->\n", 1)
        self.assertEqual(system, system_prompt.encode("utf-8"))
        self.assertEqual(user, user_prompt.encode("utf-8"))
        self.assertEqual(
            suffix,
            b"Write your final answer (the ```json code block with your list of moves) "
            b"to /app/answer.md.\n",
        )

    def test_incomplete_generation_fails(self):
        with tempfile.TemporaryDirectory() as output:
            adapter = PencilPuzzleBenchAdapter(Path(output), limit=1)
            with (
                patch.object(adapter, "_generate"),
                self.assertRaisesRegex(ValueError, "Task set mismatch"),
            ):
                adapter.run()

    def test_parity_manifest_matches_selection(self):
        manifest = Path(__file__).resolve().parents[1] / "parity_task_ids.json"
        expected = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(parity_task_names(load_dataset("golden")), expected)


if __name__ == "__main__":
    unittest.main()
