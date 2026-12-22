import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agentswe.adapter import DEFAULT_CACHE_DIR, RUNTIME_DIR, ensure_upstream

TIME = 1_800_000_000
SESSION_RECORD = "harbor_builder_session.json"
RUN_DIR = "formal/codex_xhigh/aider/0905-edit-codex-xhigh-harbor-aider"
# In a process of its own, as in the images: upstream's package is named agentswe too.
VERDICT = """
import json, sys
from pathlib import Path
runtime, runs, ledger, session = sys.argv[1:]
sys.path.insert(0, runtime)
from agentswe_editing import builder, paths, verify
assert session == builder.SESSION_RECORD
paths.RUNS = Path(runs)
record = paths.run_dir() / session
if record.is_file():
    value = json.loads(record.read_text())
    record.write_text(json.dumps({**value, "last_model_request": builder.last_model_request(Path(ledger))}))
outcome = verify.outcome()
print(json.dumps(outcome and outcome["reward"]))
"""


class EditingVerifyTest(unittest.TestCase):
    """The verdict on a Builder session without an accepted submission, on the files aider's one-stop leaves."""

    @classmethod
    def setUpClass(cls):
        cls.env = {**os.environ, "AGENTSWE_TASK_ID": "aider-worktree-transaction",
                   "AGENTSWE_UPSTREAM_ROOT": str(ensure_upstream(None, DEFAULT_CACHE_DIR))}

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.ledger = root / "builder_requests"
        self.runs = root / "runs"
        self.run_dir = self.runs / RUN_DIR
        self.run_dir.mkdir(parents=True)

    def reward(self):
        command = [sys.executable, "-I", "-S", "-B", "-c", VERDICT, str(RUNTIME_DIR), str(self.runs), str(self.ledger),
                   SESSION_RECORD]
        return json.loads(subprocess.run(command, env=self.env, stdout=subprocess.PIPE, text=True, check=True).stdout)

    def put(self, name, value):
        (self.run_dir / name).write_text(json.dumps(value), encoding="utf-8")

    def request(self, number, event=None, failure=False):
        path = self.ledger / f"{number:064x}"
        path.mkdir(parents=True)
        (path / "intent.json").write_text("{}", encoding="utf-8")
        os.utime(path / "intent.json", (TIME + number, TIME + number))
        if failure:
            (path / "failure.json").write_text("{}", encoding="utf-8")
        elif event:
            (path / "response.bin").write_text(f"event: response.created\ndata: {{}}\n\nevent: {event}\ndata: {{}}\n\n",
                                               encoding="utf-8")
            (path / "completed.json").write_text('{"status": 200}', encoding="utf-8")

    def gate(self, exit_code=0, errors=("no accepted submissions",)):
        """The run directory of a session that stopped at the lifecycle gate."""
        self.put(SESSION_RECORD, {"exit_code": 0})
        self.put("summary.json", {"status": "builder_integration_incomplete", "builder_exit_code": exit_code})
        self.put("builder_session_attestation.json", {
            "native_evidence": {"errors": list(errors)}, "builder_exit_code": exit_code, "candidate_records": []})

    def test_empty_session_scores_zero(self):
        self.gate()
        self.assertEqual(self.reward(), 0.0)

    def test_session_cut_at_the_limit_scores_zero(self):
        self.request(1, "response.completed")
        self.request(2)
        self.gate(exit_code=124)
        self.assertEqual(self.reward(), 0.0)

    def test_recovered_provider_failure_scores_zero(self):
        self.request(1, failure=True)
        self.request(2, "response.completed")
        self.gate()
        self.assertEqual(self.reward(), 0.0)

    def test_provider_failure_withholds(self):
        for number, kind in enumerate(({"event": "response.failed"}, {"failure": True}), start=1):
            with self.subTest(kind):
                self.request(number, **kind)
                self.gate()
                self.assertIsNone(self.reward())

    def test_refused_trial_and_invalid_evidence_withhold(self):
        self.gate(exit_code=125)
        self.assertIsNone(self.reward())
        self.gate(errors=("accepted delivery is not bound to the Builder session",))
        self.assertIsNone(self.reward())

    def test_missing_summary_withholds(self):
        self.gate()
        (self.run_dir / "summary.json").unlink()
        self.assertIsNone(self.reward())

    def test_missing_session_record_withholds(self):
        self.gate()
        (self.run_dir / SESSION_RECORD).unlink()
        self.assertIsNone(self.reward())

    def test_publishable_result_is_scored(self):
        self.put("formal_aggregation.json", {"formal_result_publishable": True, "result_axis": {"score": 75}})
        self.assertEqual(self.reward(), 0.75)


if __name__ == "__main__":
    unittest.main()
