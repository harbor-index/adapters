import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from agentswe.adapter import DEFAULT_CACHE_DIR, RUNTIME_DIR, ensure_upstream

# The dev rounds of a real database-analytics trial with Harbor's built-in codex agent, which leaves no session record.
DEV_LIFECYCLE = Path(__file__).resolve().parent / "data" / "creation_runs" / "stock-codex" / "dev_lifecycle.json"
# In a process of its own, as in the images: the runtime reads its settings from the environment at import.
VERDICT = """
import json, sys
from pathlib import Path
runtime, trial = sys.argv[1], Path(sys.argv[2])
sys.path.insert(0, runtime)
from agentswe_harbor import verify
verify.DEV_LIFECYCLE, verify.AGENT_SESSION = trial / "dev_lifecycle.json", trial / "agentswe_session.json"
print(json.dumps(verify.session_ended(submitted=verify.dev_round_completed())))
"""


class SessionEndedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        upstream = ensure_upstream(None, DEFAULT_CACHE_DIR)
        cls.env = {**os.environ, "AGENTSWE_TASK_DIR": str(upstream / "tasks" / "creation" / "database-analytics"),
                   "AGENTSWE_CREATION_SHARED": str(upstream / "runners" / "creation"),
                   "AGENTSWE_PROVIDER_BROKER_DIR": str(upstream / "broker"),
                   "AGENTSWE_CANDIDATE_ENV_PREFIX": "/opt/agentswe/candidate"}

    def scored(self, rounds, status):
        with tempfile.TemporaryDirectory() as trial:
            if rounds is not None:
                (Path(trial) / "dev_lifecycle.json").write_text(json.dumps(rounds))
            if status is not None:
                (Path(trial) / "agentswe_session.json").write_text(json.dumps({"status": status}))
            command = [sys.executable, "-I", "-S", "-B", "-c", VERDICT, str(RUNTIME_DIR), trial]
            return json.loads(subprocess.run(command, env=self.env, stdout=subprocess.PIPE, text=True, check=True).stdout)

    def test_record_and_dev_rounds(self):
        completed = json.loads(DEV_LIFECYCLE.read_text())
        unevaluated = [{**completed[0], "state": "infrastructure_error"}]
        for rounds, status, scored in ((None, None, False), (unevaluated, None, False), (completed, None, True),
                                       (None, "completed", True), (None, "session_limit", True),
                                       (None, "started", False), (completed, "started", False)):
            with self.subTest(rounds=rounds and rounds[0]["state"], status=status):
                self.assertEqual(self.scored(rounds, status), scored)


if __name__ == "__main__":
    unittest.main()
