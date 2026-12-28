"""Tencent CVM through the CVM Python SDK (``pip install tencentcloud-sdk-python-cvm``).

Credentials come from ``TENCENTCLOUD_SECRET_ID`` / ``TENCENTCLOUD_SECRET_KEY``,
or from the tccli profile when those are unset.

In addition to InstanceProvider settings, network requires vpc_id.
Use type nat or public_ip.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

from ..config import reject_placeholders, settings
from .base import (
    InstanceBusy,
    InstanceProvider,
    InstanceStatus,
    VmSpec,
    network_settings,
)

# Standard families (S3, S5, SA5, ...) name sizes by vCPU count, then GiB.
_SIZE_BY_VCPUS = {
    2: "MEDIUM",
    4: "LARGE",
    8: "2XLARGE",
    16: "4XLARGE",
    24: "6XLARGE",
    32: "8XLARGE",
}
# Codes for a request that never got a usable answer, retried here: the SDK's
# StandardRetryer re-raises the first error even when a later attempt succeeds (3.1.186).
_TRANSIENT = {
    "ClientNetworkError",
    "ServerNetworkError",
    "RequestLimitExceeded",
    "RequestLimitExceeded.UinLimitExceeded",
    "RequestLimitExceeded.GlobalRegionUinLimitExceeded",
}
# TerminateInstances on an instance still being created or otherwise busy.
_TERMINATE_BUSY = {
    "UnsupportedOperation.InstanceStatePending",
    "OperationDenied.InstanceOperationInProgress",
}
_NOT_FOUND = {
    "InvalidInstanceId.NotFound",
    "ResourceNotFound.InvalidInstanceIdNotFound",
}
_TERMINATE_ACCEPTED = _NOT_FOUND | {
    "UnsupportedOperation.InstanceStateTerminated",
    "UnsupportedOperation.InstanceStateTerminating",
}


def _credential(variable: str, profile_key: str) -> str | None:
    """An explicit variable, else the local tccli profile, read in memory only."""
    value = os.environ.get(variable, "").strip()
    if value:
        return value
    path = Path(
        os.environ.get(
            "TCCLI_CREDENTIAL_FILE", Path.home() / ".tccli" / "default.credential"
        )
    )
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get(profile_key)
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return str(value) if value else None


class TencentProvider(InstanceProvider):
    label = "CVM"
    terminal_states = ("STOPPED", "FAILED", "TERMINATED")
    delete_retry_sec = 10

    def __init__(
        self,
        *,
        location: dict | None = None,
        network: dict | None = None,
        instance: dict | None = None,
    ):
        where = settings("location", location, required=("region", "zone"))
        net = network_settings(network, "public_ip", "vpc_id")
        # S5/S8 hosts hang with the imported ALE image; S3 boots reliably.
        super().__init__(where, net, instance, family="S3")
        self.vpc_id = net["vpc_id"]
        self._sdk_cache: tuple[Any, Any, type[Exception]] | None = None

    def validate(self, spec: VmSpec) -> None:
        super().validate(spec)
        reject_placeholders(**{"network.vpc_id": self.vpc_id})
        if not (spec.image or "").startswith("img-"):
            raise ValueError(
                "[environment].docker_image must be a Tencent Cloud CVM image id (img-...)"
            )
        if not str(self.vpc_id).startswith("vpc-"):
            raise ValueError("network.vpc_id must be a Tencent Cloud VPC id (vpc-...)")
        if not str(self.subnet_id).startswith("subnet-"):
            raise ValueError(
                "network.subnet_id must be a Tencent Cloud subnet id (subnet-...)"
            )
        self.instance_type_for(spec)
        if importlib.util.find_spec("tencentcloud") is None:
            raise ValueError(
                "Tencent CVM needs the optional dependency: pip install tencentcloud-sdk-python-cvm"
            )
        if not _credential("TENCENTCLOUD_SECRET_ID", "secretId") or not _credential(
            "TENCENTCLOUD_SECRET_KEY", "secretKey"
        ):
            raise ValueError(
                "set TENCENTCLOUD_SECRET_ID and TENCENTCLOUD_SECRET_KEY, or configure tccli"
            )

    def instance_type_for(self, spec: VmSpec) -> str:
        if self.instance_type:
            return self.instance_type
        if not spec.cpus or not spec.memory_mb:
            raise ValueError(
                "[environment].cpus and memory_mb are required to pick a CVM instance type"
            )
        size = _SIZE_BY_VCPUS.get(spec.cpus)
        if size is None or spec.memory_mb % 1024:
            raise ValueError(
                f"cpus={spec.cpus}, memory_mb={spec.memory_mb} has no {self.instance_family} size "
                f"(cpus in {sorted(_SIZE_BY_VCPUS)}, memory in whole GiB); pass instance.type explicitly"
            )
        return f"{self.instance_family}.{size}{spec.memory_mb // 1024}"

    def _sdk(self) -> tuple[Any, Any, type[Exception]]:
        """(client, request models, SDK error class); the SDK is imported on first use."""
        if self._sdk_cache is None:
            from tencentcloud.common import credential
            from tencentcloud.common.exception.tencent_cloud_sdk_exception import (
                TencentCloudSDKException,
            )
            from tencentcloud.cvm.v20170312 import cvm_client, models

            key = credential.Credential(
                _credential("TENCENTCLOUD_SECRET_ID", "secretId"),
                _credential("TENCENTCLOUD_SECRET_KEY", "secretKey"),
            )
            self._sdk_cache = (
                cvm_client.CvmClient(key, self.region),
                models,
                TencentCloudSDKException,
            )
        return self._sdk_cache

    def _call(self, action: str, params: dict, *, attempts: int = 4) -> Any:
        """One CVM API call; a request that never got a usable answer is retried."""
        client, models, sdk_error = self._sdk()
        request = getattr(models, f"{action}Request")()
        request.from_json_string(json.dumps(params))
        for attempt in range(1, attempts + 1):
            try:
                return getattr(client, action)(request)
            except sdk_error as exc:
                code = exc.get_code()
                if action == "DescribeInstances" and code in _NOT_FOUND:
                    return None
                if action == "TerminateInstances":
                    if code in _TERMINATE_ACCEPTED:
                        return None
                    if code in _TERMINATE_BUSY:
                        raise InstanceBusy("CVM termination pending") from None
                # Never propagate SDK messages, which can include request details.
                if attempt == attempts or code not in _TRANSIENT:
                    raise RuntimeError(f"CVM {action} failed ({code})") from None
                self.logger.warning(
                    "CVM %s failed (%d/%d), retrying: %s",
                    action,
                    attempt,
                    attempts,
                    code,
                )
                time.sleep(3 * attempt)

    def request(self, spec: VmSpec) -> dict:
        """The RunInstances parameters for one VM."""
        params: dict[str, Any] = {
            "Placement": {"Zone": self.zone},
            "InstanceChargeType": "POSTPAID_BY_HOUR",
            "InstanceType": self.instance_type_for(spec),
            "ImageId": spec.image,
            "InstanceCount": 1,
            "InstanceName": self.instance_name(spec),
            "TagSpecification": [
                {
                    "ResourceType": "instance",
                    "Tags": [
                        {"Key": key, "Value": value} for key, value in self.tags.items()
                    ],
                }
            ],
            "VirtualPrivateCloud": {"VpcId": self.vpc_id, "SubnetId": self.subnet_id},
            "InternetAccessible": {
                "InternetChargeType": "TRAFFIC_POSTPAID_BY_HOUR",
                "InternetMaxBandwidthOut": self.bandwidth_mbps if self.public_ip else 0,
                "PublicIpAssigned": self.public_ip,
            },
            "SecurityGroupIds": list(self.security_group_ids),
            # Same token on every retry: a lost reply must not launch a second CVM.
            "ClientToken": uuid.uuid4().hex,
        }
        if spec.storage_mb:
            # A prepared image needs a system disk at least as large as the image.
            params["SystemDisk"] = {"DiskSize": -(-spec.storage_mb // 1024)}
            if self.disk_type:
                params["SystemDisk"]["DiskType"] = self.disk_type
        return params

    async def create(self, spec: VmSpec) -> str:
        """Ask the cloud for one instance and return its id. A deployment that
        creates VMs through its own gateway overrides only this method."""
        response = await asyncio.to_thread(
            self._call, "RunInstances", self.request(spec)
        )
        instance_ids = list(getattr(response, "InstanceIdSet", []) or [])
        if not instance_ids:
            raise RuntimeError("RunInstances returned no instance id")
        return str(instance_ids[0])

    async def _describe(self, vm_id: str) -> InstanceStatus | None:
        response = await asyncio.to_thread(
            self._call, "DescribeInstances", {"InstanceIds": [vm_id]}
        )
        if response is None:  # Explicit instance-not-found error.
            return None
        instances = response.InstanceSet
        if not instances:
            return None
        item = instances[0]
        private = getattr(item, "PrivateIpAddresses", None)
        return InstanceStatus(
            str(getattr(item, "InstanceState", "")).upper(),
            private[0] if private else None,
            bool(getattr(item, "PublicIpAddresses", None)),
        )

    async def _delete(self, vm_id: str) -> None:
        await asyncio.to_thread(
            self._call, "TerminateInstances", {"InstanceIds": [vm_id]}, attempts=1
        )

    async def _released(self, vm_id: str) -> bool:
        return await self.state(vm_id) in {"NOT_FOUND", "TERMINATED"}

    def manual_delete_hint(self, vm_id: str) -> str:
        return f"tccli cvm TerminateInstances --region {self.region} --InstanceIds '[\"{vm_id}\"]'"
