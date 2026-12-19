#!/usr/bin/env python3
"""Convert the upstream challenge corpus into Harbor task directories."""

import json
import logging
import re
import shutil
from pathlib import Path

from .keystrokes import normalize_text, tokenize

logger = logging.getLogger(__name__)

TASK_ORGANIZATION = "vimgolf-gym"
PARITY_STRIDE = 12  # every 12th task -> ~8% parity subset


def _difficulty_for(max_keystrokes):
    if max_keystrokes <= 60:
        return "easy"
    if max_keystrokes <= 250:
        return "medium"
    return "hard"


class VimgolfGymAdapter:
    """Generates one Harbor task per verified challenge in the upstream corpus."""

    def __init__(
        self,
        output_dir,
        challenges_dir,
        overwrite=False,
        limit=None,
        task_ids=None,
        split="full",
    ):
        self.output_dir = Path(output_dir)
        self.challenges_dir = Path(challenges_dir)
        self.template_dir = Path(__file__).parent / "task-template"
        self.package_dir = Path(__file__).parent
        self.overwrite = overwrite
        self.limit = limit
        self.task_ids = set(task_ids) if task_ids else None
        self.split = split

        if split not in ("full", "parity"):
            raise ValueError(f"split must be 'full' or 'parity', got '{split}'")

    def load_verified_challenges(self):
        """Read the curated list of challenges whose shipped oracle replays correctly."""
        records = json.loads((self.package_dir / "oracle_solutions.json").read_text())
        selected = [record for record in records if record["oracle_matches"]]
        selected.sort(key=lambda record: record["challenge_id"])

        if self.split == "parity":
            selected = selected[::PARITY_STRIDE]
        if self.task_ids is not None:
            selected = [
                record
                for record in selected
                if record["challenge_id"] in self.task_ids
                or self.task_name_for(record["challenge_id"]) in self.task_ids
            ]
        if self.limit is not None:
            selected = selected[: self.limit]
        return selected

    def task_name_for(self, challenge_id):
        return f"{TASK_ORGANIZATION}/{challenge_id}"

    def read_challenge(self, challenge_id):
        challenge_dir = self.challenges_dir / challenge_id
        challenge = json.loads((challenge_dir / "challenge.json").read_text())
        solution = json.loads((challenge_dir / "worst_solution.json").read_text())
        # metadata.json (title, detail) is deliberately not carried into the task: it names the
        # benchmark, links to its site and calls the task a challenge. See README Notes & Caveats.
        return {
            "starting_text": normalize_text(challenge["in"]["data"]),
            "target_text": normalize_text(challenge["out"]["data"]),
            "oracle_keystrokes": solution["solution"],
        }

    def _render(self, template_path, replacements):
        # Single pass: the substituted challenge text is arbitrary, so a sequential
        # replace could rewrite a placeholder-looking string that came from the data.
        pattern = re.compile("|".join(re.escape(key) for key in replacements))
        return pattern.sub(lambda match: replacements[match.group(0)], template_path.read_text())

    def write_task(self, challenge_id):
        challenge = self.read_challenge(challenge_id)
        task_dir = self.output_dir / challenge_id

        if task_dir.exists():
            if not self.overwrite:
                logger.info("Skipping existing task %s", challenge_id)
                return False
            shutil.rmtree(task_dir)

        max_keystrokes = len(challenge["target_text"])
        replacements = {
            "__TASK_NAME__": self.task_name_for(challenge_id),
            "__DIFFICULTY__": _difficulty_for(max_keystrokes),
            "__STARTING_TEXT__": challenge["starting_text"].rstrip("\n"),
            "__TARGET_TEXT__": challenge["target_text"].rstrip("\n"),
            "__MAX_KEYSTROKES__": str(max_keystrokes),
            "__ORACLE_KEYSTROKES__": challenge["oracle_keystrokes"],
        }

        (task_dir / "environment" / "workspace").mkdir(parents=True)
        (task_dir / "solution").mkdir()
        (task_dir / "tests").mkdir()

        (task_dir / "task.toml").write_text(
            self._render(self.template_dir / "task.toml", replacements)
        )
        (task_dir / "instruction.md").write_text(
            self._render(self.template_dir / "instruction.md", replacements)
        )
        shutil.copy2(
            self.template_dir / "environment" / "Dockerfile",
            task_dir / "environment" / "Dockerfile",
        )

        # Agent-visible copies of the two reference files.
        workspace = task_dir / "environment" / "workspace"
        (workspace / "input.txt").write_text(challenge["starting_text"])
        (workspace / "target.txt").write_text(challenge["target_text"])

        solve_path = task_dir / "solution" / "solve.sh"
        solve_path.write_text(self._render(self.template_dir / "solution" / "solve.sh", replacements))
        solve_path.chmod(0o755)

        # Ground truth for grading lives only here, under the harness-mounted tests directory.
        tests_dir = task_dir / "tests"
        (tests_dir / "starting_input.txt").write_text(challenge["starting_text"])
        (tests_dir / "expected_output.txt").write_text(challenge["target_text"])
        shutil.copy2(self.template_dir / "tests" / "grading.vimrc", tests_dir / "grading.vimrc")
        shutil.copy2(self.package_dir / "grade.py", tests_dir / "grade.py")
        shutil.copy2(self.package_dir / "keystrokes.py", tests_dir / "keystrokes.py")
        test_path = tests_dir / "test.sh"
        shutil.copy2(self.template_dir / "tests" / "test.sh", test_path)
        test_path.chmod(0o755)
        return True

    def run(self):
        selected = self.load_verified_challenges()
        self.output_dir.mkdir(parents=True, exist_ok=True)

        written = 0
        for record in selected:
            challenge_id = record["challenge_id"]
            oracle_keystrokes = self.read_challenge(challenge_id)["oracle_keystrokes"]
            recorded_count = record["keystroke_count"]
            actual_count = len(tokenize(oracle_keystrokes))
            if actual_count != recorded_count:
                raise ValueError(
                    f"{challenge_id}: keystroke count {actual_count} does not match the "
                    f"verified record {recorded_count}; the corpus revision has drifted"
                )
            if self.write_task(challenge_id):
                written += 1

        logger.info("Wrote %d task(s) to %s", written, self.output_dir)
        return written
