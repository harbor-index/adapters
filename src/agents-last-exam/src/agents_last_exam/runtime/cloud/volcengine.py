"""Volcengine ECS through the ``ve`` CLI (credentials from its own profile).

In addition to InstanceProvider settings, location accepts an optional project.
Use network type nat or eip (released with the instance).
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from contextlib import suppress

from ..config import settings
from .base import (
    InstanceBusy,
    InstanceProvider,
    InstanceStatus,
    VmSpec,
    network_settings,
)

# ECS families name sizes by vCPU count; the letter fixes GiB per vCPU.
_SIZE_BY_VCPUS = {2: "large", 4: "xlarge", 8: "2xlarge", 16: "4xlarge", 32: "8xlarge"}
_GIB_PER_VCPU = {"c": 2, "g": 4, "r": 8}
# `ve` reports a request that never got an answer like this (seen 2026-10-08:
# "RequestError: send request failed caused by: Get ...: EOF").
_TRANSPORT_ERROR = re.compile(
    r"send request failed|connection reset|connection refused|i/o timeout|TLS handshake|"
    r"Client\.Timeout|: EOF\b|status code: 5\d\d",
    re.IGNORECASE,
)
_CLI_TIMEOUT = 60.0


class VolcengineProvider(InstanceProvider):
    label = "ECS"
    terminal_states = ("STOPPED", "ERROR", "DELETING")
    listing_grace_sec = 60  # A disappearing instance can indicate EIP quota exhaustion.
    delete_retry_sec = 12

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
        super().__init__(
            where,
            network_settings(network, "eip"),
            instance,
            family="ecs.g4i",
            disk_type="ESSD_PL0",
        )
        self.project = where["project"]
        self._ve_bin = shutil.which("ve")
        self._eips: dict[str, str] = {}

    def validate(self, spec: VmSpec) -> None:
        super().validate(spec)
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
            # CLI diagnostics may contain signed URLs. Classify them locally.
            if action == "DeleteInstance":
                if "notfound" in detail.lower().replace(".", "").replace("_", ""):
                    return {}
                if "InvalidInstanceStatus" in detail:
                    raise InstanceBusy("ECS deletion pending")
            if attempt == attempts or not _TRANSPORT_ERROR.search(detail):
                raise RuntimeError(
                    f"ve {service} {action} failed (rc={proc.returncode})"
                )
            self.logger.warning(
                "ve %s %s transport error, retrying (%d/%d)",
                service,
                action,
                attempt,
                attempts,
            )
            await asyncio.sleep(3 * attempt)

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
            if self.public_ip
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

    async def _describe(self, vm_id: str) -> InstanceStatus | None:
        result = await self._ve("DescribeInstances", "--InstanceIds.1", vm_id)
        instances = result["Instances"]
        if not instances:
            return None
        inst = instances[0]
        eip = inst.get("EipAddress") or {}
        if eip.get("AllocationId"):
            self._eips[vm_id] = str(eip["AllocationId"])
        interface = (inst.get("NetworkInterfaces") or [{}])[0]
        return InstanceStatus(
            str(inst.get("Status") or "?").upper(),
            interface.get("PrimaryIpAddress"),
            bool(eip.get("IpAddress")),
        )

    async def _delete(self, vm_id: str) -> None:
        await self._ve("DeleteInstance", "--InstanceId", vm_id)

    async def _released(self, vm_id: str) -> bool:
        if await self._describe(vm_id) is not None:
            return False
        if eip := self._eips.get(vm_id):
            found = await self._ve(
                "DescribeEipAddresses", "--AllocationIds.1", eip, service="vpc"
            )
            if found["EipAddresses"]:
                return False
            del self._eips[vm_id]
        return True

    def manual_delete_hint(self, vm_id: str) -> str:
        return f"ve ecs DeleteInstance --InstanceId {vm_id} --region {self.region}"
