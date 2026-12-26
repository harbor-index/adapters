"""Volcengine ECS through the ``ve`` CLI (credentials from its own profile).

Its ``provider_params`` have three sections:

* ``location``: ``region``, ``zone``, and optionally the resource ``project``.
* ``network``: ``type`` first, then ``subnet_id`` and ``security_group_ids``.

  - ``type: eip``: every VM gets its own public IP, released with it.
    ``bandwidth_mbps`` controls egress; CUA always uses ``access: private``.
  - ``type: nat``: no public IP. The subnet must already route outbound
    traffic through a NAT gateway, and the runner reaches the VM privately.
    Nothing here can see the route table, so the guest's outbound connectivity
    is checked once it is up (``outbound_check``, ``host:port`` or null).

* ``instance``: ``type`` or ``family``, ``disk_type``, ``name_prefix``,
  ``tags``, ``start_timeout_sec``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import time
from contextlib import suppress

from ..config import reject_placeholders, settings
from .base import InstanceProvider, VmSpec, private_access

# ECS families name sizes by vCPU count; the letter fixes GiB per vCPU.
_SIZE_BY_VCPUS = {2: "large", 4: "xlarge", 8: "2xlarge", 16: "4xlarge", 32: "8xlarge"}
_GIB_PER_VCPU = {"c": 2, "g": 4, "r": 8}
_TERMINAL = {"STOPPED", "ERROR", "DELETING"}
# `ve` reports a request that never got an answer like this (seen 2026-10-08:
# "RequestError: send request failed caused by: Get ...: EOF").
_TRANSPORT_ERROR = re.compile(
    r"send request failed|connection reset|connection refused|i/o timeout|TLS handshake|"
    r"Client\.Timeout|: EOF\b|status code: 5\d\d",
    re.IGNORECASE,
)
_CLI_TIMEOUT = 60.0
# What each network type may set, with its defaults.
_NETWORK_TYPES = {
    "eip": {"bandwidth_mbps": 100, "access": "private"},
    "nat": {"outbound_check": "pypi.org:443"},
}


class VolcengineProvider(InstanceProvider):
    label = "ECS"

    def __init__(
        self,
        *,
        location: dict | None = None,
        network: dict | None = None,
        instance: dict | None = None,
    ):
        where = settings(
            "location",
            location,
            required=("region", "zone"),
            optional={"project": None},
        )
        kind = network.get("type") if isinstance(network, dict) else None
        if kind not in _NETWORK_TYPES:
            raise ValueError(
                f"network.type must be one of {', '.join(_NETWORK_TYPES)}, got {kind!r}"
            )
        net = settings(
            "network",
            network,
            required=("type", "subnet_id", "security_group_ids"),
            optional=_NETWORK_TYPES[kind],
        )
        machine = settings(
            "instance",
            instance,
            optional={
                "type": None,
                "family": "ecs.g4i",
                "disk_type": "ESSD_PL0",
                "name_prefix": "ale-harbor",
                "tags": {},
                "start_timeout_sec": 900,
            },
        )

        self.region, self.zone, self.project = (
            where["region"],
            where["zone"],
            where["project"],
        )
        self.network_type = kind
        self.allocate_eip = kind == "eip"
        self.subnet_id, self.security_group_ids = (
            net["subnet_id"],
            net["security_group_ids"],
        )
        self.bandwidth_mbps = net.get("bandwidth_mbps")
        self.access = private_access(net)
        self.outbound_check = net.get("outbound_check")
        self.instance_type, self.instance_family = machine["type"], machine["family"]
        self.disk_type, self.name_prefix = machine["disk_type"], machine["name_prefix"]
        self.start_timeout_sec = machine["start_timeout_sec"]
        if type(self.start_timeout_sec) is not int or self.start_timeout_sec <= 0:
            raise ValueError("instance.start_timeout_sec must be a positive integer")
        self.tags = (
            {"purpose": "agents-last-exam", **machine["tags"]}
            if isinstance(machine["tags"], dict)
            else machine["tags"]
        )
        self.logger = logging.getLogger(__name__)
        self._ve_bin = shutil.which("ve")
        self._eips: dict[str, str] = {}

    def validate(self, spec: VmSpec) -> None:
        groups = self.security_group_ids
        if (
            not isinstance(groups, list)
            or not groups
            or not all(isinstance(g, str) and g.strip() for g in groups)
        ):
            # cua-server has no authentication; never fall back to a default group.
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
        if not (spec.image or "").startswith("image-"):
            raise ValueError(
                "[environment].docker_image must be a Volcengine image id (image-...)"
            )
        if not spec.storage_mb:
            raise ValueError(
                "[environment].storage_mb is required; the system disk must hold the whole image"
            )
        if self._ve_bin is None:
            raise ValueError("the Volcengine `ve` CLI is not on PATH")
        if self.allocate_eip and (
            type(self.bandwidth_mbps) is not int or self.bandwidth_mbps <= 0
        ):
            raise ValueError("network.bandwidth_mbps must be a positive integer")
        if self.outbound_check and not re.fullmatch(
            r"[A-Za-z0-9.-]+:[0-9]{1,5}", str(self.outbound_check)
        ):
            raise ValueError(
                f"network.outbound_check must be host:port, got {self.outbound_check!r}"
            )
        if not isinstance(self.tags, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) or not k
            for k, v in self.tags.items()
        ):
            raise ValueError("instance.tags must map non-empty strings to strings")
        self.instance_type_for(spec)

    def instance_type_for(self, spec: VmSpec) -> str:
        if self.instance_type:
            return self.instance_type
        letter = self.instance_family.split(".")[-1][:1]
        size = _SIZE_BY_VCPUS.get(spec.cpus or 0)
        ratio = _GIB_PER_VCPU.get(letter)
        if size is None or ratio is None or spec.memory_mb != spec.cpus * ratio * 1024:
            raise ValueError(
                f"cpus={spec.cpus}, memory_mb={spec.memory_mb} has no {self.instance_family} size "
                f"(cpus in {sorted(_SIZE_BY_VCPUS)}, {ratio or '?'} GiB per vCPU); "
                "pass instance.type explicitly"
            )
        return f"{self.instance_family}.{size}"

    async def _ve(
        self, action: str, *params: str, attempts: int = 4, service: str = "ecs"
    ) -> dict:
        """`ve <service> <action>` in this region; returns the parsed Result.

        Transport failures (the call never got an answer) are retried; API
        errors are not. Pass ``attempts=1`` for calls that must not repeat.
        """
        for attempt in range(1, attempts + 1):
            proc = await asyncio.create_subprocess_exec(
                self._ve_bin,
                service,
                action,
                *params,
                "--region",
                self.region,
                "--version",
                "2020-04-01",
                "--endpoint",
                "open.volcengineapi.com",
                "--force",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                async with asyncio.timeout(_CLI_TIMEOUT):
                    out, err = await proc.communicate()
            except (TimeoutError, asyncio.CancelledError) as error:
                with suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
                if isinstance(error, asyncio.CancelledError):
                    raise
                raise RuntimeError(
                    f"ve {service} {action} timed out after {_CLI_TIMEOUT}s"
                ) from error
            text = out.decode(errors="replace")
            if proc.returncode == 0:
                return json.loads(text).get("Result") or {}
            detail = (err.decode(errors="replace") or text).strip()
            if attempt < attempts and _TRANSPORT_ERROR.search(detail):
                self.logger.warning(
                    "ve %s %s transport error, retrying (%d/%d): %s",
                    service,
                    action,
                    attempt,
                    attempts,
                    detail[-300:],
                )
                await asyncio.sleep(3 * attempt)
                continue
            raise RuntimeError(
                f"ve {service} {action} failed (rc={proc.returncode}): {detail[-1500:]}"
            )

    async def create(self, spec: VmSpec) -> str:
        """Ask the cloud for one instance and return its id."""
        eip_params = (
            (
                "--EipAddress.BandwidthMbps",
                str(self.bandwidth_mbps),
                "--EipAddress.ChargeType",
                "PayByTraffic",
                "--EipAddress.ReleaseWithInstance",
                "true",
            )
            if self.allocate_eip
            else ()
        )
        result = await self._ve(
            "RunInstances",
            # Not retried: a lost reply to a call that did create an instance
            # would launch a second, untracked one.
            "--ZoneId",
            self.zone,
            "--ImageId",
            spec.image,
            "--InstanceTypeId",
            self.instance_type_for(spec),
            "--InstanceChargeType",
            "PostPaid",
            "--InstanceName",
            self.instance_name(spec),
            "--NetworkInterfaces.1.SubnetId",
            self.subnet_id,
            *(
                arg
                for i, sg in enumerate(self.security_group_ids, 1)
                for arg in (f"--NetworkInterfaces.1.SecurityGroupIds.{i}", sg)
            ),
            # A prepared image needs a system disk at least as large as the image.
            "--Volumes.1.VolumeType",
            self.disk_type,
            "--Volumes.1.Size",
            str(-(-spec.storage_mb // 1024)),
            "--Volumes.1.DeleteWithInstance",
            "true",
            *eip_params,
            *(("--ProjectName", self.project) if self.project else ()),
            # Keep the image's own account: its autologon starts cua-server.
            "--KeepImageCredential",
            "true",
            *(
                arg
                for i, (key, value) in enumerate(self.tags.items(), 1)
                for arg in (f"--Tags.{i}.Key", key, f"--Tags.{i}.Value", value)
            ),
            attempts=1,
        )
        vm_id = str((result.get("InstanceIds") or [""])[0])
        if not vm_id:
            raise RuntimeError("RunInstances returned no instance id")
        return vm_id

    async def _wait_running(self, vm_id: str) -> str:
        deadline = time.monotonic() + self.start_timeout_sec
        unseen_deadline = time.monotonic() + 60
        states: list[str] = []
        while time.monotonic() < deadline:
            inst = await self._describe(vm_id)
            if inst is None:
                # An instance that is listed and then gone, or never listed,
                # failed creation asynchronously (e.g. no EIP quota left).
                if states or time.monotonic() > unseen_deadline:
                    raise RuntimeError(
                        f"vm_not_running: {vm_id} disappeared after RunInstances "
                        f"(creation failed asynchronously; check EIP and instance quotas); "
                        f"states={' -> '.join(states) or '<never listed>'}"
                    )
                await asyncio.sleep(5)
                continue
            state = str(inst.get("Status") or "?").upper()
            if not states or states[-1] != state:
                states.append(state)
            if state in _TERMINAL:
                raise RuntimeError(
                    f"vm_not_running: {vm_id} reached {state}; states={' -> '.join(states)}"
                )
            eip = inst.get("EipAddress") or {}
            if eip.get("AllocationId"):
                self._eips[vm_id] = str(eip["AllocationId"])
            private = ((inst.get("NetworkInterfaces") or [{}])[0]).get(
                "PrimaryIpAddress"
            )
            if (
                state == "RUNNING"
                and private
                and (not self.allocate_eip or eip.get("IpAddress"))
            ):
                return str(private)
            await asyncio.sleep(5)
        raise RuntimeError(
            f"vm_startup_timeout: {vm_id} not RUNNING with a usable {self.access} IP "
            f"(network.type={self.network_type}) within "
            f"{self.start_timeout_sec}s; states={' -> '.join(states)}"
        )

    async def _describe(self, vm_id: str) -> dict | None:
        instances = (await self._ve("DescribeInstances", "--InstanceIds.1", vm_id)).get(
            "Instances"
        ) or []
        return instances[0] if instances else None

    async def release(self, vm_id: str) -> None:
        # DeleteInstance rejects an instance that is still CREATING; retry that.
        last = ""
        for _ in range(6):
            try:
                await self._ve("DeleteInstance", "--InstanceId", vm_id)
                break
            except RuntimeError as e:
                last = str(e)
                if "notfound" in last.lower().replace(".", "").replace("_", ""):
                    break
                if "InvalidInstanceStatus" not in last:
                    raise
            await asyncio.sleep(12)
        else:
            raise RuntimeError(last)
        await self._wait_released(vm_id)

    async def _wait_released(self, vm_id: str) -> None:
        """DeleteInstance returns before the instance and its EIP are gone. The
        next trial's RunInstances can then exceed the EIP quota, so wait."""
        eip = self._eips.get(vm_id)
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            gone = await self._describe(vm_id) is None
            if gone and eip:
                found = await self._ve(
                    "DescribeEipAddresses", "--AllocationIds.1", eip, service="vpc"
                )
                gone = not found.get("EipAddresses")
            if gone:
                self._eips.pop(vm_id, None)
                return
            await asyncio.sleep(5)
        raise RuntimeError(
            f"{vm_id} or its EIP {eip} still exists 300s after DeleteInstance; "
            f"check `ve ecs DescribeInstances --InstanceIds.1 {vm_id}` and `ve vpc DescribeEipAddresses`"
        )

    async def state(self, vm_id: str) -> str:
        inst = await self._describe(vm_id)
        return str(inst.get("Status") or "?").upper() if inst else "NOT_FOUND"

    def manual_delete_hint(self, vm_id: str) -> str:
        return f"ve ecs DeleteInstance --InstanceId {vm_id} --region {self.region}"
