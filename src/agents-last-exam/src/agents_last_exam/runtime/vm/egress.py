"""The VM's outbound network."""

from __future__ import annotations

import asyncio

from ..guest import script
from .cua import CuaServerClient

_ATTEMPTS = 3


async def check_outbound(client: CuaServerClient, target: str) -> None:
    """Fail now if the VM cannot open a connection to ``target`` (``host:port``).

    A VM without a public IP depends on its subnet for outbound traffic. If
    that route is missing the VM still boots and answers the runner, and the
    trial would only fail much later, when the agent or the scorer needs the
    network.
    """
    host, _, port = target.rpartition(":")
    detail = ""
    for attempt in range(1, _ATTEMPTS + 1):
        result = await client.powershell(
            script("outbound_check.ps1"), HostName=host, Port=port
        )
        if result.return_code == 0:
            return
        detail = (result.stdout or result.stderr).strip()
        if attempt < _ATTEMPTS:
            await asyncio.sleep(5)
    raise RuntimeError(
        f"vm_no_outbound: the VM could not connect to {target} ({detail or 'no detail'}). "
        "A VM without a public IP needs its subnet's route table to send outbound traffic through a NAT gateway."
    )
