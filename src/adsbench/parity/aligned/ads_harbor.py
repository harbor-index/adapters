"""Harbor's Codex agent with a shared installer and symmetric CLI environment for gpt-5.4-2026-03-05."""
import re, shlex
from ads_shared import AGENT, INSTALL, SETUP, record
from harbor.agents.installed.codex import Codex


class AlignedCodex(Codex):
    async def install(self, environment):
        for src, dst in INSTALL:
            await environment.upload_file(src, dst)
        await self.exec_as_root(environment, command=shlex.join(SETUP))

    async def exec_as_agent(self, environment, command, env=None, cwd=None, timeout_sec=None):
        if "codex exec " in command:
            m = re.search(r"2>&1 <(/tmp/codex-instruction-[a-z0-9]+\.txt) \| tee (\S+)$", command)
            assert m and self._resolved_model_name() == "gpt-5.4-2026-03-05"
            assert env["OPENAI_BASE_URL"] and env["OPENAI_API_KEY"] and not env["OPENAI_API_KEY"].startswith("sk-")
            checked = await super().exec_as_agent(environment, command=shlex.join(AGENT + ["check"]))
            record(checked.stdout)
            command = (
                "set -o pipefail; "
                + shlex.join(AGENT + ["solve"])
                + " 2>&1 <"
                + shlex.quote(m[1])
                + " | tee "
                + shlex.quote(m[2])
            )
            env = {"ADS_ENDPOINT": env["OPENAI_BASE_URL"], "ADS_TOKEN": env["OPENAI_API_KEY"]}
        return await super().exec_as_agent(environment, command=command, env=env, cwd=cwd, timeout_sec=timeout_sec)
