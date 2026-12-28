"""Exercise the reward boundary without a cloud account or private files."""

import asyncio
import json
import runpy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agents_last_exam.adapter import TEMPLATE

verifier = runpy.run_path(str(TEMPLATE / "tests/verify.py"))
grade = verifier["grade"]
GuestSession = verifier["GuestSession"]
ScoringError = verifier["ScoringError"]


def process(code=0, stdout=b"", stderr=b""):
    return SimpleNamespace(
        returncode=code, communicate=AsyncMock(return_value=(stdout, stderr))
    )


class VerifierTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = Path(tmp.name)
        self.reward = self.logs / "reward.txt"

    def test_publish_only_valid_scores_and_remove_stale_rewards(self):
        for value, status in [
            (0, "scored"),
            (0.5, "scored"),
            (1, "scored"),
            (None, "error"),
            (True, "error"),
            (-1, "error"),
            (1.1, "error"),
            (float("nan"), "error"),
        ]:
            task = SimpleNamespace(evaluate=AsyncMock(return_value=[value]))
            with (
                self.subTest(value=value),
                patch.dict(grade.__globals__, load_task=lambda task=task: (task, None)),
            ):
                self.reward.write_text("1")
                (self.logs / "reward.json").write_text("{}")
                if status == "scored":
                    grade(self.logs)
                    self.assertEqual(float(self.reward.read_text()), value)
                else:
                    with self.assertRaises(ScoringError):
                        grade(self.logs)
                    self.assertFalse(self.reward.exists())
                self.assertFalse((self.logs / "reward.json").exists())
                self.assertEqual(
                    json.loads((self.logs / "scorer.json").read_text())["status"],
                    status,
                )

    def test_powershell_fallback_for_renamed_board(self):
        script = "Get-ChildItem -Filter *.kicad_pcb | Select-Object -First 1"
        with patch("asyncio.create_subprocess_exec", return_value=process()) as run:
            asyncio.run(
                GuestSession().run_command(f"powershell -NoProfile -Command '{script}'")
            )
        self.assertEqual(
            run.call_args.args, ("powershell", "-NoProfile", "-Command", script)
        )

    def test_drc_failures_never_publish_a_fallback_zero(self):
        cmd = (
            r'powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Temp\run_drc.ps1"'
        )

        async def evaluate(config, session):
            await session.run_command(cmd)
            if report.exists():
                await session.read_bytes(report)
            return [
                0.0
            ]  # ALE may return zero for both a violation and a missing report.

        report = self.logs / "drc_report.json"
        task = SimpleNamespace(evaluate=evaluate)
        for code, stderr, body, outcome in [
            (70, b"", None, None),
            (1, b"Write-Error: kicad-cli not found", None, None),
            (0, b"", None, None),
            (0, b"", "not JSON", None),
            (0, b"", "{}", None),
            (0, b"", '{"violations":[{}],"unconnected_items":[]}', "report_available"),
            (3, b"", None, "cli_rejected_input_or_failed"),
        ]:
            with (
                self.subTest(code=code, report=body),
                patch.dict(grade.__globals__, load_task=lambda: (task, None)),
                patch(
                    "asyncio.create_subprocess_exec",
                    return_value=process(code, stderr=stderr),
                ),
            ):
                report.unlink(missing_ok=True)
                if body:
                    report.write_text(body)
                self.reward.write_text("1")
                if outcome is None:
                    with self.assertRaises(ScoringError):
                        grade(self.logs)
                    self.assertFalse(self.reward.exists())
                else:
                    grade(self.logs)
                    self.assertEqual(float(self.reward.read_text()), 0)
                record = json.loads((self.logs / "scorer.json").read_text())
                self.assertEqual(record["status"], "scored" if outcome else "error")
                self.assertEqual(record["commands"][0].get("outcome"), outcome)
