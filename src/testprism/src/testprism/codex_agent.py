"""Install Harbor Codex without changing the task's Node runtime."""

from .node_agent import install_npm_agent

try:
    from harbor.agents.installed.codex import Codex
    from harbor.environments.base import BaseEnvironment
except ModuleNotFoundError as exc:
    if exc.name != "harbor":
        raise
else:
    class TestPrismCodexAgent(Codex):
        @staticmethod
        def name() -> str:
            return "testprism-codex"

        async def install(self, environment: BaseEnvironment) -> None:
            check_installed = getattr(
                self, "is_requested_version_installed", None
            ) or getattr(self, "_installed_codex_satisfies_version", None)
            if check_installed is not None and await check_installed(environment):
                self.logger.debug("Codex is already available at the requested version")
                return

            await install_npm_agent(
                self, environment, "@openai/codex", "codex", self._version,
                install_prefix="/opt/testprism-codex", launcher="/usr/local/bin/codex",
            )
            await self.exec_as_agent(environment, command="codex --version")
