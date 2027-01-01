"""Harbor Daytona backend extension scoped to this trial's trusted broker."""
import asyncio
import contextlib
import json
import os

from harbor.environments.daytona.environment import DaytonaEnvironment

from .bridge import Bridge


class MirrorDaytonaEnvironment(DaytonaEnvironment):
    async def start(self, force_build: bool) -> None:
        self._mirror_task = None
        allowed = self.environment_dir / "broker/allowed-tools.json"
        if allowed.is_file():
            # Compose defaults the broker to its own loopback for the relay.
            # Harbor injects persistent environment variables into main.
            self._persistent_env.pop("STB_MIRROR_URL", None)
        await super().start(force_build)
        if not allowed.is_file():
            return  # Separate verifier environment has no tool broker.
        try:
            async def in_broker(command):
                result = await self.service_exec(command, service="broker", timeout_sec=40)
                if result.return_code != 0:
                    raise RuntimeError(f"Trusted broker command failed ({result.return_code}): {result.stderr}")
                return result.stdout or ""
            bridge = Bridge(in_broker, json.loads(allowed.read_text()),
                            self.trial_paths.trial_dir / "mirror-relay.jsonl")
            await bridge.start()
            self._mirror_task = asyncio.create_task(bridge.run())
        except BaseException:
            await super().stop(delete=True)
            raise

    async def stop(self, delete: bool):
        try:
            task = getattr(self, "_mirror_task", None)
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        finally:
            await super().stop(delete)


class CodexDaytonaEnvironment(MirrorDaytonaEnvironment):
    """Add Responses transport only for the explicitly prepared agent environment."""

    async def start(self, force_build: bool) -> None:
        from .codex import provider, run_mailbox

        self._cli_task = None
        if not (self.environment_dir / "broker/allowed-tools.json").is_file():
            return await super().start(force_build)  # Separate verifier.
        if not (self.environment_dir / "inference/mailbox.py").is_file():
            raise ValueError("Prepare the supplementary CLI task copies first")
        for name in ("STB_CLI_BASE_URL", "STB_CLI_KEY"):
            self._persistent_env.pop(name, None)
        if (os.getenv("OPENAI_API_KEY") != "local-mailbox"
                or os.getenv("OPENAI_BASE_URL") != "http://inference:8391/v1"
                or any(os.getenv(k) for k in ("CODEX_API_KEY", "CODEX_AUTH_JSON_PATH", "CODEX_FORCE_AUTH_JSON"))):
            raise ValueError("Use the isolated Codex credentials and URL in RELAY.md")
        endpoint = provider(os.environ["STB_CLI_BASE_URL"])
        key = os.environ["STB_CLI_KEY"]
        if not key:
            raise ValueError("Missing controller model key")
        await super().start(force_build)
        self._cli_task = asyncio.create_task(run_mailbox(self, endpoint, key))

    async def stop(self, delete: bool):
        try:
            task = getattr(self, "_cli_task", None)
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        finally:
            await super().stop(delete)
