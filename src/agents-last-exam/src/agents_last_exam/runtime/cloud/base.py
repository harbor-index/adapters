"""What every cloud provides: one VM from a spec, and a way to delete it."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from abc import abstractmethod
from dataclasses import dataclass
from typing import Protocol

from ..config import reject_placeholders, settings
from ..lifecycle import settle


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


def network_settings(network: dict | None, public_type: str, *extra: str) -> dict:
    """NAT and provider-specific public IP modes both keep CUA private."""
    kind = network.get("type") if isinstance(network, dict) else None
    if kind not in ("nat", public_type):
        raise ValueError(f"network.type must be {public_type} or nat, got {kind!r}")
    options = (
        {"outbound_check": "pypi.org:443"}
        if kind == "nat"
        else {"bandwidth_mbps": 100, "access": "private"}
    )
    net = settings(
        "network",
        network,
        required=("type", "subnet_id", "security_group_ids", *extra),
        optional=options,
    )
    if net.get("access", "private") != "private":
        raise ValueError("network.access must be private; CUA is unauthenticated HTTP")
    return net


@dataclass(frozen=True)
class InstanceStatus:
    state: str
    private_ip: str | None
    has_public_ip: bool


class InstanceBusy(RuntimeError):
    """The cloud cannot delete an instance while it is still being created."""


class InstanceProvider(VmProvider):
    """Shared configuration, boot and ownership rules for the built-in clouds.

    Both take location (region, zone), network (type, subnet_id, security_group_ids)
    and instance (type or family, disk_type, name_prefix, tags, start_timeout_sec).
    NAT requires a preconfigured gateway; outbound_check is host:port or null.
    A public IP provides egress only (bandwidth_mbps); CUA always stays private.
    """

    access = "private"
    terminal_states: tuple[str, ...]
    delete_retry_sec: int
    listing_grace_sec: int | None = None

    def __init__(
        self,
        location: dict,
        network: dict,
        instance: dict | None,
        *,
        family: str,
        disk_type: str | None = None,
    ):
        self.logger = logging.getLogger(type(self).__module__)
        self.region, self.zone = location["region"], location["zone"]
        self.network_type = network["type"]
        self.public_ip = self.network_type != "nat"
        self.subnet_id = network["subnet_id"]
        self.security_group_ids = network["security_group_ids"]
        self.bandwidth_mbps = network.get("bandwidth_mbps")
        self.outbound_check = network.get("outbound_check")
        machine = settings(
            "instance",
            instance,
            optional={
                "type": None,
                "family": family,
                "disk_type": disk_type,
                "name_prefix": "ale-harbor",
                "tags": {},
                "start_timeout_sec": 900,
            },
        )
        self.instance_type, self.instance_family = machine["type"], machine["family"]
        self.disk_type, self.name_prefix = machine["disk_type"], machine["name_prefix"]
        self.start_timeout_sec = machine["start_timeout_sec"]
        if type(self.start_timeout_sec) is not int or self.start_timeout_sec <= 0:
            raise ValueError("instance.start_timeout_sec must be a positive integer")
        tags = machine["tags"]
        if not isinstance(tags, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) or not k
            for k, v in tags.items()
        ):
            raise ValueError("instance.tags must map non-empty strings to strings")
        self.tags = {"purpose": "agents-last-exam", **tags}

    def validate(self, spec: VmSpec) -> None:
        # Never default to a potentially open security group.
        groups = self.security_group_ids
        if (
            not isinstance(groups, list)
            or not groups
            or not all(isinstance(g, str) and g.strip() for g in groups)
        ):
            raise ValueError(
                "network.security_group_ids must be a non-empty list of security group ids"
            )
        reject_placeholders(
            docker_image=spec.image,
            **{
                "location.region": self.region,
                "location.zone": self.zone,
                "network.subnet_id": self.subnet_id,
            },
            **{f"network.security_group_ids[{i}]": sg for i, sg in enumerate(groups)},
        )
        if self.public_ip and (
            type(self.bandwidth_mbps) is not int or self.bandwidth_mbps <= 0
        ):
            raise ValueError("network.bandwidth_mbps must be a positive integer")
        if self.outbound_check is not None and (
            not isinstance(self.outbound_check, str)
            or not re.fullmatch(r"[A-Za-z0-9.-]+:[0-9]{1,5}", self.outbound_check)
            or not 1 <= int(self.outbound_check.rpartition(":")[2]) <= 65535
        ):
            raise ValueError("network.outbound_check must be host:port or null")

    def instance_name(self, spec: VmSpec) -> str:
        return f"{self.name_prefix}-{spec.name}"[:60]

    @abstractmethod
    async def create(self, spec: VmSpec) -> str:
        """Submit a bounded creation request and return its instance id."""

    @abstractmethod
    async def _describe(self, vm_id: str) -> InstanceStatus | None:
        """Translate a provider response; None when not listed."""

    async def state(self, vm_id: str) -> str:
        item = await self._describe(vm_id)
        return item.state if item else "NOT_FOUND"

    async def _wait_running(self, vm_id: str) -> str:
        started = time.monotonic()
        states: list[str] = []
        while time.monotonic() - started < self.start_timeout_sec:
            item = await self._describe(vm_id)
            if item is None:
                if self.listing_grace_sec is not None and (
                    states or time.monotonic() - started > self.listing_grace_sec
                ):
                    raise RuntimeError(
                        f"vm_not_running: {vm_id} disappeared after RunInstances; "
                        f"check quotas; states={' -> '.join(states) or '<never listed>'}"
                    )
            else:
                if not states or states[-1] != item.state:
                    states.append(item.state)
                if item.state in self.terminal_states:
                    raise RuntimeError(
                        f"vm_not_running: {vm_id} reached {item.state}; states={' -> '.join(states)}"
                    )
                # Wait for requested egress too; never use the public IP for CUA.
                if (
                    item.state == "RUNNING"
                    and item.private_ip
                    and (not self.public_ip or item.has_public_ip)
                ):
                    return item.private_ip
            await asyncio.sleep(5)
        # Harbor treats TimeoutError as its own build timeout.
        raise RuntimeError(
            f"vm_startup_timeout: {vm_id} not RUNNING with a usable private IP "
            f"(network.type={self.network_type}) within "
            f"{self.start_timeout_sec}s; states={' -> '.join(states) or '<never listed>'}"
        )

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

    @abstractmethod
    async def _delete(self, vm_id: str) -> None:
        """Submit a deletion request or raise InstanceBusy if not yet possible."""

    @abstractmethod
    async def _released(self, vm_id: str) -> bool:
        """Confirm the VM and any associated resources are no longer billed."""

    async def release(self, vm_id: str) -> None:
        for attempt in range(6):
            try:
                await self._delete(vm_id)
                break
            except InstanceBusy:
                if attempt == 5:
                    raise
                await asyncio.sleep(self.delete_retry_sec)

        # Acceptance is not completion. Keep the handle until the cloud confirms.
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            if await self._released(vm_id):
                return
            await asyncio.sleep(5)
        raise RuntimeError(f"{self.label} {vm_id} release not confirmed after 300s")


async def release_with_retry(provider: VmProvider, vm_id: str) -> None:
    """One dropped API call must not leave a billing VM behind."""
    for attempt in range(1, 4):
        try:
            # Allow for a pending instance and the provider's release poll.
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
