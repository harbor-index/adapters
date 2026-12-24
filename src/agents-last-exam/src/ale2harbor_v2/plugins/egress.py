"""Plugin ``egress``: restrict the VM's outbound traffic while the agent works.

    - plugin: egress                        # the policy that ships with this package
    - plugin: egress
      plugin_params:
        policy: "<path>.yaml"               # or your own allow / deny domain lists

The built-in policy is ``egress.default.yaml`` next to this file; it also
documents the format, so a policy of one's own starts as a copy of it.

During the run the VM's firewall blocks every outbound connection except a
proxy this plugin starts inside the VM, and the proxy reaches only the domains
the policy allows (``guest/egress_proxy.py``). The model's API host must be
allowed, or the run would only fail later, inside the agent. The restriction is
lifted when the harness ends, before the task is scored; scoring runs with the
network open.

Each connection the proxy allowed or refused is one line in the trial's
``agent/egress.jsonl``. The agent has administrator rights in the VM; if the
restriction was changed during the run, a warning says so.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from ..guest import script
from ..guest.egress_proxy import Policy
from .base import AgentSession, Plugin

_DIR = r"C:\harbor\egress"
_PORT = 18080
_LOG = r"C:\logs\agent\egress.jsonl"                # harbor copies C:\logs\agent back after the run
_POWERSHELL = "powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File"
DEFAULT_POLICY = Path(__file__).with_name("egress.default.yaml")


def load_policy(path: str) -> Policy:
    """A policy file: YAML with ``allow`` and ``deny`` lists of domains."""
    file = Path(path).expanduser()
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise ValueError(f"egress policy {file}: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"egress policy {file}: expected a mapping with allow / deny")
    return Policy.from_dict(data, f"egress policy {file}")


class EgressPlugin(Plugin):
    def __init__(self, *, policy: str | None = None):
        self._policy = load_policy(policy or str(DEFAULT_POLICY))

    async def on_agent_setup(self, session: AgentSession) -> None:
        await session.environment.ensure_dirs([_DIR])
        for name, text in (("policy.json", json.dumps(self._policy.to_dict())),
                           ("egress_proxy.py", script("egress_proxy.py")),
                           ("on.ps1", script("egress_on.ps1")), ("off.ps1", script("egress_off.ps1"))):
            await session.put(text, f"{_DIR}\\{name}")

    async def on_agent_start(self, session: AgentSession) -> None:
        host = session.upstream_host
        if not self._policy.decide(host)[0]:
            raise ValueError(f"the egress policy blocks {host}, which the agent needs; allow it in a policy of "
                             "your own (plugin_params.policy)")
        # Run as a job, like every exec: the request that switches the firewall
        # loses its connection when the policy changes, and a transport retry
        # would run the script twice.
        python = getattr(session.environment, "guest_python", "python.exe")
        result = await session.environment.exec(
            f'{_POWERSHELL} "{_DIR}\\on.ps1" -EgressDir "{_DIR}" -Port {_PORT} '
            f'-GuestPython "{python}" -Log "{_LOG}"', timeout_sec=300)
        if result.return_code != 0:
            raise RuntimeError(f"egress restriction failed to start (rc={result.return_code}): "
                               f"{result.stderr or result.stdout}")
        # Windows variable names are case-insensitive, so one spelling each.
        proxy = f"http://127.0.0.1:{_PORT}"
        session.env.update({"HTTP_PROXY": proxy, "HTTPS_PROXY": proxy, "ALL_PROXY": proxy,
                            "NO_PROXY": "localhost,127.0.0.1,::1", "NODE_USE_ENV_PROXY": "1"})
        session.logger.info("egress restricted for the agent: %d allowed, %d denied domain(s); log %s",
                            len(self._policy.allow), len(self._policy.deny), _LOG)

    async def on_agent_stop(self, session: AgentSession) -> None:
        result = await session.environment.exec(
            f'{_POWERSHELL} "{_DIR}\\off.ps1" -EgressDir "{_DIR}" -Log "{_LOG}"', timeout_sec=300)
        if result.return_code == 2:         # the restriction never got as far as changing anything
            return
        if result.return_code != 0:
            raise RuntimeError(f"egress restriction could not be lifted (rc={result.return_code}); the VM may still "
                               f"be cut off, so it cannot be scored: {result.stderr or result.stdout}")
        lifted = json.loads((result.stdout or "").strip().splitlines()[-1])
        tampered = lifted.get("tampered") or []
        tampered = [tampered] if isinstance(tampered, str) else tampered
        missing = lifted.get("missing_rules") or []
        if missing:
            # An application updated itself during the run and replaced its firewall rules.
            session.logger.info("%d firewall rule(s) no longer existed when the restriction was lifted", len(missing))
        if tampered:
            session.logger.warning("egress restriction was changed during the agent phase, the run was not "
                                   "offline throughout: %s", "; ".join(tampered))
        else:
            session.logger.info("egress restriction lifted")
