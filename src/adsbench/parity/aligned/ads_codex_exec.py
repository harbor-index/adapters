"""Verifiers v1 native harness interface with the matched Codex executable for gpt-5.4-2026-03-05."""
import shlex
from ads_shared import AGENT, INSTALL, SETUP, record
from verifiers.v1.harness import Harness
from verifiers.v1.harnesses.codex import CodexHarnessConfig


class AlignedExec(Harness[CodexHarnessConfig]):
    async def setup(self, runtime):
        root = runtime.with_user(None)
        for src, dst in INSTALL:
            await root.write(dst, src.read_bytes())
        result = await root.run(SETUP, {})
        if result.exit_code:
            raise RuntimeError("codex install failed " + str(result.stderr)[-300:])

    async def launch(self, ctx, trace, runtime, endpoint, secret, mcp_urls, data):
        assert not mcp_urls and ctx.model == "gpt-5.4-2026-03-05" and self.config.version == "0.166.0"
        system, prompt = self.resolve_text_prompt(data)
        assert system is None and isinstance(prompt, str)
        user = runtime.with_user("solver", "/home/solver")
        check = await user.run(AGENT + ["check"], {})
        if check.exit_code:
            raise RuntimeError("preflight " + str(check.stderr)[-360:])
        record(check.stdout)
        await user.write("/tmp/ads-instruction.txt", prompt.encode())
        return await user.run(
            ["bash", "-c", "exec " + shlex.join(AGENT + ["solve"]) + " </tmp/ads-instruction.txt"],
            {"ADS_ENDPOINT": endpoint, "ADS_TOKEN": secret},
        )


__all__ = ["AlignedExec", "CodexHarnessConfig"]
