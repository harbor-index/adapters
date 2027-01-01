"""Offline checks for the host agent, using the upstream eval loop.

Run from the adapter directory in a Harbor environment with the pinned
OpticsLab checkout on PYTHONPATH, separate from the generator package:
    python -m unittest discover -s tests -p test_parity_agent.py
"""

import json
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

if any(
    find_spec(module) is None
    for module in ("harbor", "opticslab", "opticslab.eval_runner")
):
    raise unittest.SkipTest("Requires Harbor and the upstream OpticsLab checkout")

from harbor.agents.installed.base import ApiError, ApiRateLimitError
from harbor.models.agent.context import AgentContext
from harbor.models.job.config import JobConfig

from opticslab import openai_shim
from parity_agent import LabTransport, OpticsLabAgent
from parity_config import prepare


def response(data):
    return {"result": {"content": [{"type": "text", "text": json.dumps(data)}]}}


def submission(**status):
    return response({"submitted": True, "score_summary": status})


class ParityTests(unittest.IsolatedAsyncioTestCase):
    def test_paired_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            names = ["t7-01", "t8-01", "t10-01", "t19-01", "t10-05"]
            for i, name in enumerate(names):
                (root / name).mkdir()
                (root / name / "task.toml").write_text(
                    f'[task]\nname = "opticslab/{name}"\n[metadata]\nupstream_id = "id{i}"\n'
                )
            config, ids = prepare(root, "offline", smoke=True)
            self.assertCountEqual(ids, [f"id{i}" for i in range(5)])
            job = JobConfig.model_validate(config)
            self.assertEqual(job.n_attempts, 1)
            self.assertEqual(job.retry.max_retries, 1)
            self.assertEqual(
                job.retry.include_exceptions, {"ApiError", "ApiRateLimitError"}
            )
            self.assertEqual(job.agents[0].model_name, "offline")
            with self.assertRaises(ValueError):
                prepare(root, "offline", smoke=False)

    def setUp(self):
        self.enterContext(patch.dict("os.environ", LITELLM_LOCAL_MODEL_COST_MAP="True"))

    async def episode(self, completion, *replies):
        brief = response({"system_prompt": "Measure", "user_prompt": "Report"})
        listing = {"result": {"tools": []}}
        context = AgentContext()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "task.toml").write_text('[metadata]\nupstream_id = "T7_710"\n')
            env = SimpleNamespace(environment_dir=root / "environment")
            agent = OpticsLabAgent(logs_dir=root, model_name="offline")
            with (
                patch.dict(
                    "os.environ",
                    OPTICSLAB_API_KEY="mock",
                    OPTICSLAB_BASE_URL="http://localhost",
                ),
                patch.object(
                    LabTransport, "rpc", side_effect=[brief, listing, *replies]
                ),
                patch.object(
                    openai_shim._Completions, "create", side_effect=[completion]
                ),
            ):
                await agent.run("", env, context)
        return context.metadata["submitted"]

    async def test_model_errors_before_submit(self):
        for code, expected in ((400, ApiError), (429, ApiRateLimitError)):
            with self.subTest(code=code):
                with self.assertRaises(expected) as exc:
                    await self.episode(openai_shim.OpenAIHTTPError(code, "test"))
                self.assertIs(type(exc.exception), expected)
                if find_spec("harbor.models.trial.error_policy") is not None:
                    from harbor.models.trial.error_policy import policy_for

                    self.assertFalse(policy_for(expected.__name__).has_valid_reward)

    async def test_no_submission_is_a_scored_failure(self):
        self.assertFalse(
            await self.episode(openai_shim._ChatCompletion({"choices": []}))
        )

    async def test_second_submit_cannot_invalidate_first(self):
        self.assertTrue(
            await self.episode(
                submit_calls(2),
                submission(ok=True, submitted=True, crash=False),
                submission(ok=False, submitted=False),
            )
        )

    async def test_lab_crash_is_not_a_model_api_error(self):
        with self.assertRaisesRegex(RuntimeError, "crash") as exc:
            await self.episode(
                submit_calls(1), submission(ok=True, submitted=True, crash=True)
            )
        self.assertIs(type(exc.exception), RuntimeError)


def submit_calls(count):
    calls = [
        {
            "id": str(i),
            "type": "function",
            "function": {"name": "submit", "arguments": "{}"},
        }
        for i in range(count)
    ]
    return openai_shim._ChatCompletion(
        {"choices": [{"message": {"role": "assistant", "tool_calls": calls}}]}
    )
