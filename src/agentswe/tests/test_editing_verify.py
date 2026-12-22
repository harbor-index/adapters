import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agentswe.adapter import DEFAULT_CACHE_DIR, RUNTIME_DIR, ensure_upstream

# Files of real trials of this task, as their verifier found them: the run directory's records and AgentSWECodex's
# session record. The other files and the scored run's per-case judge records are left out.
RUNS = Path(__file__).resolve().parent / "data" / "editing_runs"
TASK = "aider-worktree-transaction"
SESSION_RECORD = "harbor_builder_session.json"
# In a process of its own, as in the images: upstream's package is named agentswe too.
VERDICT = """
import json, shutil, sys
from pathlib import Path
runtime, trial = sys.argv[1], Path(sys.argv[2])
sys.path.insert(0, runtime)
from agentswe_editing import paths, verify
paths.RUNS = trial / "runs"
verify.AGENT_SESSION = trial / "agentswe_session.json"
shutil.copytree(trial / "run", paths.run_dir())
outcome = verify.outcome()
print(json.dumps(outcome and outcome["reward"]))
"""


class EditingVerifyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.upstream = ensure_upstream(None, DEFAULT_CACHE_DIR)

    def trial(self, name):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return Path(shutil.copytree(RUNS / name, Path(directory.name) / name))

    def reward(self, trial):
        env = {**os.environ, "AGENTSWE_TASK_ID": TASK, "AGENTSWE_UPSTREAM_ROOT": str(self.upstream)}
        command = [sys.executable, "-I", "-S", "-B", "-c", VERDICT, str(RUNTIME_DIR), str(trial)]
        return json.loads(subprocess.run(command, env=env, stdout=subprocess.PIPE, text=True, check=True).stdout)

    def test_recorded_trials(self):
        for name, reward in {"empty": 0.0, "session-limit": 0.0, "scored": 0.158333, "unpublished": None,
                             "provider-failure": None}.items():
            with self.subTest(name):
                self.assertEqual(self.reward(self.trial(name)), reward)

    def test_missing_records_withhold(self):
        for name in ("summary.json", "builder_session_attestation.json", SESSION_RECORD):
            with self.subTest(name):
                trial = self.trial("empty")
                (trial / "run" / name).unlink()
                self.assertIsNone(self.reward(trial))

    def test_refused_trial_and_other_evidence_errors_withhold(self):
        for change in ({"builder_exit_code": 125},
                       {"native_evidence": {"errors": ["Harbor trial failed or never started the native Agent"]}}):
            with self.subTest(change):
                trial = self.trial("empty")
                path = trial / "run" / "builder_session_attestation.json"
                path.write_text(json.dumps({**json.loads(path.read_text()), **change}))
                self.assertIsNone(self.reward(trial))


if __name__ == "__main__":
    unittest.main()
