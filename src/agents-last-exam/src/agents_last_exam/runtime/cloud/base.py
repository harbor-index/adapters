"""What every cloud provides: one VM from a spec, and a way to delete it."""

from __future__ import annotations

import asyncio
import logging
from abc import abstractmethod
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Protocol, TypeVar

_T = TypeVar("_T")


async def settle(operation: Awaitable[_T], *, propagate_cancel: bool = True) -> _T:
    """Defer repeated caller cancellation until the owned operation has settled."""
    task = asyncio.ensure_future(operation)
    interrupted = None
    while not task.done():
        try:
            # Unlike awaiting the task directly, wait doesn't propagate cancellation.
            await asyncio.wait({task})
        except asyncio.CancelledError as exc:
            interrupted = exc
    if interrupted is not None and propagate_cancel:
        if not task.cancelled() and (error := task.exception()) is not None:
            interrupted.add_note(str(error))
            raise interrupted from error
        raise interrupted
    return task.result()


@dataclass(frozen=True)
class VmSpec:
    """What a task needs from its VM. The cloud module decides how to get it."""

    name: str  # unique per trial; the provider prefixes it
    image: str
    storage_mb: int
    cpus: int | None = None
    memory_mb: int | None = None


@dataclass(frozen=True)
class Vm:
    id: str
    address: str  # the IP the runner reaches the guest on


class VmProvider(Protocol):
    """How a trial gets its VM and gives it back. Anything with these members
    works: a cloud, a gateway in front of one, a pool of machines.

    This package implements it for cloud vendors (``provider: volcengine``).
    Any other class is named in the job config as ``provider:
    "<module>:<Class>"``. Either way it is built as
    ``Class(**provider_params)``; what those parameters are is up to the class."""

    label: str  # what this cloud calls a VM, for messages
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
        """A credential-free manual deletion command suitable for logs."""


def private_access(network: dict) -> str:
    """A public IP can provide outbound access, never the CUA control channel."""
    if network.get("access", "private") != "private":
        raise ValueError("network.access must be private; CUA is unauthenticated HTTP")
    return "private"


class InstanceProvider(VmProvider):
    """Shared ownership rules for clouds that allocate before waiting for boot."""

    name_prefix: str

    def instance_name(self, spec: VmSpec) -> str:
        return f"{self.name_prefix}-{spec.name}"[:60]

    @abstractmethod
    async def create(self, spec: VmSpec) -> str:
        """Submit a bounded creation request and return its instance id."""

    @abstractmethod
    async def _wait_running(self, vm_id: str) -> str:
        """Wait for a usable private address."""

    async def acquire(self, spec: VmSpec) -> Vm:
        # A build timeout can't retract an already submitted creation request.
        # Wait for its ID even if cancelled, so an eventual success is reclaimed.
        creation = asyncio.create_task(self.create(spec))
        try:
            vm_id = await settle(creation)
            self.logger.info("%s %s created", self.label, vm_id)
            return Vm(vm_id, await self._wait_running(vm_id))
        except BaseException as error:
            if creation.cancelled() or creation.exception() is not None:
                note = f"No instance ID confirmed; check {self.label} for {self.instance_name(spec)!r} before retrying"
                error.add_note(note)
                self.logger.warning("%s", note)
            else:
                try:
                    await settle(
                        release_with_retry(self, creation.result()),
                        propagate_cancel=False,
                    )
                except (RuntimeError, asyncio.CancelledError) as cleanup:
                    error.add_note(str(cleanup))
            raise


async def release_with_retry(provider: VmProvider, vm_id: str) -> None:
    """One dropped API call must not leave a billing VM behind."""
    for attempt in range(1, 4):
        try:
            # Allow for a pending instance and the provider's EIP release poll.
            async with asyncio.timeout(420):
                await provider.release(vm_id)
            return
        except Exception as e:  # noqa: BLE001 - providers have unrelated SDK errors; never expose their payloads
            if attempt == 3:
                # Harbor may suppress a verifier's stop error. Surface the
                # recovery action here, never a raw SDK response or signed URL.
                message = (
                    f"Could not delete {provider.label} {vm_id} ({type(e).__name__}); "
                    f"it may still be billing. Delete it with `{provider.manual_delete_hint(vm_id)}`."
                )
                provider.logger.error("%s", message)
                raise RuntimeError(message) from None
            provider.logger.warning(
                "deleting %s %s failed (%d/3), retrying: %s",
                provider.label,
                vm_id,
                attempt,
                type(e).__name__,
            )
            await asyncio.sleep(10)
