"""Exercise the reward boundary without a cloud account or private files."""

import asyncio
import hashlib
import json
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agents_last_exam.adapter import TEMPLATE
from agents_last_exam.provenance import verify_reference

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

    def test_git_and_lfs_reference_identity(self):
        sample = self.logs / "sample"
        sample.write_bytes(b"hello\n")
        for identity in (
            "git-blob:ce013625030ba8dba906f756967f9e9ca394464a",
            "sha256:" + hashlib.sha256(sample.read_bytes()).hexdigest(),
        ):
            self.assertEqual(verify_reference(self.logs, sample.name, identity), sample)
        sample.write_bytes(b"other\n")
        with self.assertRaisesRegex(ValueError, "revision mismatch"):
            verify_reference(self.logs, sample.name, identity)

    def test_navswitch_zero_is_not_a_scorer_error(self):
        async def evaluate(config, session):
            result = await session.run_command(
                r'python "C:\Temp With Spaces\score_outputs.py"'
            )
            # Reproduce the upstream evaluator's zero fallback on failures.
            try:
                return [
                    json.loads(result.stdout).get("score", 0.0)
                    if not result.returncode
                    else 0.0
                ]
            except json.JSONDecodeError:
                return [0.0]

        task = SimpleNamespace(evaluate=evaluate)
        cases = [
            (0, b'{"score": 0.0}', 0.0),
            (0, b'{"score": 0.25}', 0.25),
            (9, b'{"score": 0.0}', None),
            (0, b"not JSON", None),
            (0, b"{}", None),
            (0, b'{"score": NaN}', None),
        ]
        for code, stdout, expected in cases:
            with (
                self.subTest(code=code, stdout=stdout),
                patch.dict(grade.__globals__, load_task=lambda: (task, None)),
                patch(
                    "asyncio.create_subprocess_exec", return_value=process(code, stdout)
                ) as run,
            ):
                self.reward.write_text("1")
                (self.logs / "reward.json").write_text("{}")
                if expected is None:
                    with self.assertRaises(ScoringError):
                        grade(self.logs)
                    self.assertFalse(self.reward.exists())
                else:
                    grade(self.logs)
                    self.assertEqual(float(self.reward.read_text()), expected)
                self.assertFalse((self.logs / "reward.json").exists())
                record = json.loads((self.logs / "scorer.json").read_text())
                self.assertEqual(
                    record["status"], "error" if expected is None else "scored"
                )
                self.assertEqual(record["commands"][0]["exit_code"], code)
                self.assertEqual(
                    run.call_args.args,
                    (
                        sys.executable,
                        "-I",
                        "-B",
                        "-S",
                        r"C:\Temp With Spaces\score_outputs.py",
                    ),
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

    def test_drc_tool_failure_is_not_a_design_violation(self):
        cmd = (
            r'powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Temp\run_drc.ps1"'
        )
        with (
            patch("asyncio.create_subprocess_exec", return_value=process(70)),
            self.assertRaisesRegex(ScoringError, "CLI unavailable"),
        ):
            asyncio.run(GuestSession().run_command(cmd))

        with (
            patch(
                "asyncio.create_subprocess_exec",
                return_value=process(1, stderr=b"Write-Error: kicad-cli not found"),
            ),
            self.assertRaisesRegex(ScoringError, "CLI unavailable"),
        ):
            asyncio.run(GuestSession().run_command(cmd))

        session = GuestSession()
        with patch("asyncio.create_subprocess_exec", return_value=process()):
            asyncio.run(session.run_command(cmd))
        with self.assertRaisesRegex(ScoringError, "missing"):
            session.check_drc()
        report = self.logs / "drc_report.json"
        report.write_text('{"violations":[{}],"unconnected_items":[]}')
        asyncio.run(session.read_bytes(report))
        session.check_drc()
        self.assertEqual(session.commands[0]["outcome"], "report_available")

    def test_bad_board_is_not_automatically_excluded(self):
        session = GuestSession()
        cmd = (
            r'powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Temp\run_drc.ps1"'
        )
        with patch("asyncio.create_subprocess_exec", return_value=process(3)):
            result = asyncio.run(session.run_command(cmd))
        session.check_drc()
        self.assertEqual(result.returncode, 3)
        self.assertEqual(session.commands[0]["outcome"], "cli_rejected_input_or_failed")
