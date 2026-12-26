"""Best-effort egress logging for proxy-aware agent processes.

Only CONNECT to allowed HTTPS endpoints on port 443 is supported. The proxy
cannot observe clients that ignore proxy environment variables. For network
isolation, use controls outside the VM.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from ..guest import script
from ..guest.egress_proxy import Policy, domain
from .base import AgentSession, Plugin

_DIR = r"C:\harbor\egress"
_PORT = 18080
_LOG = r"C:\logs\agent\egress.jsonl"
_COMMAND = rf'powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{_DIR}\egress.ps1"'
DEFAULT_POLICY = Path(__file__).with_name("egress.default.yaml")


def load_policy(path: str | Path) -> Policy:
    file = Path(path).expanduser()
    try:
        return Policy.from_dict(yaml.safe_load(file.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError, ValueError, TypeError) as exc:
        raise ValueError(f"egress policy {file}: {exc}") from exc


class EgressPlugin(Plugin):
    def __init__(self, *, policy: str | None = None):
        self._policy = load_policy(policy or DEFAULT_POLICY)

    async def on_agent_setup(self, session: AgentSession) -> None:
        await session.environment.ensure_dirs([_DIR])
        await session.put(json.dumps(asdict(self._policy)), rf"{_DIR}\policy.json")
        for name in ("egress_proxy.py", "egress.ps1"):
            await session.put(script(name), f"{_DIR}\\{name}")

    async def on_agent_start(self, session: AgentSession) -> None:
        # Setup hooks may have replaced the original endpoint with a gateway.
        host = session.upstream_host
        if base_url := session.model.get("base_url"):
            endpoint = urlsplit(base_url)
            if (
                endpoint.scheme != "https"
                or endpoint.port not in (None, 443)
                or endpoint.username is not None
                or not endpoint.hostname
            ):
                raise ValueError(
                    "egress requires an HTTPS endpoint on port 443 without userinfo"
                )
            host = endpoint.hostname
        if not self._policy.allows(domain(host)):
            raise ValueError(
                "egress policy blocks the model endpoint; set plugin_params.policy"
            )

        python = session.environment.guest_python
        result = await session.environment.exec(
            f'{_COMMAND} -Action Start -Port {_PORT} -GuestPython "{python}" -Log "{_LOG}"',
            timeout_sec=60,
        )
        if result.return_code != 0:
            raise RuntimeError(
                f"egress proxy failed to start (rc={result.return_code})"
            )
        proxy = f"http://127.0.0.1:{_PORT}"
        session.env.update(
            {
                "HTTP_PROXY": proxy,
                "HTTPS_PROXY": proxy,
                "ALL_PROXY": proxy,
                "NO_PROXY": "localhost,127.0.0.1,::1",
                "NODE_USE_ENV_PROXY": "1",
            }
        )
        session.logger.info(
            "Best-effort egress logging to %s; no network isolation", _LOG
        )

    async def on_agent_stop(self, session: AgentSession) -> None:
        result = await session.environment.exec(
            f"{_COMMAND} -Action Stop", timeout_sec=60
        )
        if result.return_code == 2 and "HTTPS_PROXY" not in session.env:
            return  # Startup failed before the proxy ran.
        if result.return_code != 0:
            raise RuntimeError(f"egress proxy failed to stop (rc={result.return_code})")
