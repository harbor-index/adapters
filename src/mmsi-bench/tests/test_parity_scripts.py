"""Tests for the original-side parity scripts, without the harness or a network."""

import importlib.util
import io
import json
import logging
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

PARITY = Path(__file__).resolve().parents[1] / "parity"
KEY = "sk-secret-123"

# Stands in for the harness's python: records its arguments, then prints the two
# lines in which the real harness shows the key (vlmeval/api/gpt.py lines 98, 146).
STUB_PYTHON = textwrap.dedent("""\
    #!/bin/sh
    printf '%s\\n' "$@" "LMUData=$LMUData" > "$STUB_ARGS"
    echo "INFO - ChatAPI - Using API Base: https://example.invalid/v1; API Key: $OPENAI_API_KEY"
    echo "AssertionError: Illegal openai_key $OPENAI_API_KEY. Please set OPENAI_API_KEY" >&2
    exit "${STUB_EXIT:-0}"
""")


class RunOriginalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.workdir = self.tmp / "orig"
        (self.workdir / "mmsi-bench").mkdir(parents=True)
        python = self.workdir / "venv" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text(STUB_PYTHON)
        python.chmod(0o755)
        self.args_file = self.tmp / "args.txt"

    def run_script(self, out, **env):
        env = dict(os.environ, OPENAI_API_KEY=KEY, STUB_ARGS=str(self.args_file), **env)
        cmd = ["bash", str(PARITY / "run_original.sh"), str(self.workdir), "gpt-x", str(out)]
        return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60)

    def test_runs_the_harness_unchanged(self):
        out = self.tmp / "run1"
        result = self.run_script(out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.args_file.read_text().splitlines(),
            ["run.py", "--data", "MMSI_Bench", "--model", "gpt-x",
             "--work-dir", os.path.realpath(out), "--api-nproc", "8",
             f"LMUData={os.path.realpath(self.workdir)}/LMUData"],
        )

    def test_masks_the_api_key(self):
        result = self.run_script(self.tmp / "run1")
        output = result.stdout + result.stderr
        self.assertNotIn(KEY, output)
        self.assertIn("API Key: [redacted]", output)
        self.assertIn("openai_key [redacted]", output)

    def test_refuses_an_output_dir_that_has_results(self):
        # Same-day runs share the harness's run folder, and it reuses the
        # predictions it finds there, so a second run would call no API.
        out = self.tmp / "run1"
        (out / "gpt-x").mkdir(parents=True)
        (out / "gpt-x" / "gpt-x_MMSI_Bench.xlsx").write_text("old")
        result = self.run_script(out)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not empty", result.stderr)
        self.assertFalse(self.args_file.exists())

    def test_keeps_the_harness_exit_status(self):
        result = self.run_script(self.tmp / "run1", STUB_EXIT="3")
        self.assertEqual(result.returncode, 3)


def load_original_subset():
    spec = importlib.util.spec_from_file_location("original_subset", PARITY / "original_subset.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OriginalSubsetTest(unittest.TestCase):
    def test_masks_a_logged_api_key(self):
        module = load_original_subset()
        self.addCleanup(logging.setLogRecordFactory, logging.getLogRecordFactory())
        module.mask_api_keys()
        stream = io.StringIO()
        logger = logging.getLogger("mmsi-bench-test-mask")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        handler = logging.StreamHandler(stream)
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        logger.info(f"Using API Base: https://example.invalid/v1; API Key: {KEY}")
        self.assertIn("API Key: [redacted]", stream.getvalue())
        self.assertNotIn(KEY, stream.getvalue())

    def test_rejects_a_key_the_harness_would_print(self):
        module = load_original_subset()
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "team-secret-123"}):
            with self.assertRaises(SystemExit) as ctx:
                module.check_api_key()
        self.assertNotIn("team-secret-123", str(ctx.exception))
        self.assertIn("sk-", str(ctx.exception))

    def test_accepts_an_sk_key(self):
        module = load_original_subset()
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": KEY}):
            module.check_api_key()

    def test_model_id_gets_the_config_entry_settings(self):
        # vlmeval/config.py lines 200-207, the "gpt-4.1-2025-04-14" entry, with another model.
        module = load_original_subset()
        self.assertEqual(
            module.config_entry_kwargs("deepseek-v4.1-flash", max_tokens=16384, timeout=300),
            {"model": "deepseek-v4.1-flash", "temperature": 0, "img_size": -1, "img_detail": "high",
             "retry": 10, "verbose": False, "max_tokens": 16384, "timeout": 300},
        )

    def test_model_id_defaults_are_the_harness_defaults(self):
        kwargs = load_original_subset().config_entry_kwargs("gpt-4.1-2025-04-14")
        self.assertEqual((kwargs["max_tokens"], kwargs["timeout"]), (2048, 60))

    def test_model_and_model_id_are_exclusive(self):
        module = load_original_subset()
        common = ["--ids-file", "ids.txt", "--work-dir", "out"]
        self.assertEqual(module.parse_args(["--model-id", "m", *common]).model_id, "m")
        for argv in (["--model", "a", "--model-id", "b", *common], common):
            with self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
                module.parse_args(argv)

    def test_writes_one_row_per_question_with_the_failed_flag(self):
        module = load_original_subset()
        out = Path(self.enterContext(tempfile.TemporaryDirectory())) / "predictions.jsonl"
        module.write_predictions(
            [{"index": 7, "prediction": module.FAIL_MSG, "score": 0.0},
             {"index": 3, "prediction": "``B``", "score": 1.0}],
            out,
        )
        rows = [json.loads(line) for line in out.read_text().splitlines()]
        self.assertEqual(rows, [
            {"index": 3, "prediction": "``B``", "score": 1.0, "failed": False},
            {"index": 7, "prediction": module.FAIL_MSG, "score": 0.0, "failed": True},
        ])

    def test_fail_message_is_the_harness_one(self):
        # vlmeval/inference.py line 8 and BaseAPI's default fail_msg.
        self.assertEqual(load_original_subset().FAIL_MSG, "Failed to obtain answer via API.")


if __name__ == "__main__":
    unittest.main()
