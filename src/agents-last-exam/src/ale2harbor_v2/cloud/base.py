"""What every cloud provides: one VM from a spec, and a way to delete it."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class VmSpec:
    """What a task needs from its VM. The cloud module decides how to get it."""

    name: str                    # unique per trial; the provider prefixes it
    image: str
    storage_mb: int
    cpus: int | None = None
    memory_mb: int | None = None


@dataclass(frozen=True)
class Vm:
    id: str
    address: str                 # the IP the runner reaches the guest on


class VmProvider(Protocol):
    """How a trial gets its VM and gives it back. Anything with these members
    works: a cloud, a gateway in front of one, a pool of machines.

    This package implements it for cloud vendors (``provider: volcengine``).
    Any other class is named in the job config as ``provider:
    "<module>:<Class>"``. Either way it is built as
    ``Class(**provider_params)``; what those parameters are is up to the class."""

    label: str                   # what this cloud calls a VM, for messages
    logger: logging.Logger
    # ``host:port`` the guest must be able to reach, checked as soon as it
    # answers; None when the VM's own public IP makes the check pointless.
    outbound_check: str | None

    def validate(self, spec: VmSpec) -> None:
        """Raise ValueError for anything that would fail later, before a VM exists."""

    async def acquire(self, spec: VmSpec) -> Vm:
        """Create the VM and return it once it is running and reachable. On
        failure, delete whatever was created before raising."""

    async def release(self, vm_id: str) -> None:
        """Delete the VM and everything billed with it."""

    async def state(self, vm_id: str) -> str:
        """Cloud state, upper-case; ``RUNNING`` while the guest is up."""

    def manual_delete_hint(self, vm_id: str) -> str:
        """The command a person runs to delete this VM by hand."""


async def release_with_retry(provider: VmProvider, vm_id: str) -> None:
    """One dropped API call must not leave a billing VM behind."""
    for attempt in range(1, 4):
        try:
            await provider.release(vm_id)
            return
        except Exception as e:
            if attempt == 3:
                raise RuntimeError(
                    f"could not delete {provider.label} {vm_id}; it is still billing. "
                    f"Delete it with `{provider.manual_delete_hint(vm_id)}`: {e}"
                ) from e
            provider.logger.warning("deleting %s %s failed (%d/3), retrying: %s", provider.label, vm_id, attempt, e)
            await asyncio.sleep(10)
