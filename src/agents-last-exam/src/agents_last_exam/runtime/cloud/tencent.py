"""Tencent CVM through the CVM Python SDK (``pip install tencentcloud-sdk-python-cvm``).

Credentials come from ``TENCENTCLOUD_SECRET_ID`` / ``TENCENTCLOUD_SECRET_KEY``,
or from the tccli profile when those are unset.

Its ``provider_params`` have three sections:

* ``location``: ``region``, ``zone``.
* ``network``: ``type`` first, then ``vpc_id``, ``subnet_id`` and ``security_group_ids``.

  - ``type: public_ip``: every VM gets its own public IP, released with it.
    ``bandwidth_mbps`` controls egress; CUA always uses ``access: private``.
  - ``type: nat``: no public IP. The subnet must already route outbound
    traffic through a NAT gateway, and the runner reaches the VM privately.
    The guest's outbound connectivity is checked once it is up
    (``outbound_check``, ``host:port`` or null).

* ``instance``: ``type`` or ``family``, ``disk_type``, ``name_prefix``,
  ``tags``, ``start_timeout_sec``.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

from ..config import reject_placeholders, settings
from .base import InstanceProvider, VmSpec, private_access

# Standard families (S3, S5, SA5, ...) name sizes by vCPU count, then GiB.
_SIZE_BY_VCPUS = {
    2: "MEDIUM",
    4: "LARGE",
    8: "2XLARGE",
    16: "4XLARGE",
    24: "6XLARGE",
    32: "8XLARGE",
}
_TERMINAL = {"STOPPED", "FAILED", "TERMINATED"}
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
_TERMINATE_GONE = {
    "InvalidInstanceId.NotFound",
    "ResourceNotFound.InvalidInstanceIdNotFound",
    "UnsupportedOperation.InstanceStateTerminated",
    "UnsupportedOperation.InstanceStateTerminating",
}
# What each network type may set, with its defaults.
_NETWORK_TYPES = {
    "public_ip": {"bandwidth_mbps": 100, "access": "private"},
    "nat": {"outbound_check": "pypi.org:443"},
}
_POLL_SEC = 5.0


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

    def __init__(
        self,
        *,
        location: dict | None = None,
        network: dict | None = None,
        instance: dict | None = None,
    ):
        where = settings("location", location, required=("region", "zone"))
        kind = network.get("type") if isinstance(network, dict) else None
        if kind not in _NETWORK_TYPES:
            raise ValueError(
                f"network.type must be one of {', '.join(_NETWORK_TYPES)}, got {kind!r}"
            )
        net = settings(
            "network",
            network,
            required=("type", "vpc_id", "subnet_id", "security_group_ids"),
            optional=_NETWORK_TYPES[kind],
        )
        # S5/S8 hosts break the imported ALE image (S5: session hangs, S8: boot hangs);
        # S3/C3/C4 boot it reliably (2026-10-06/07, ap-singapore-1).
        machine = settings(
            "instance",
            instance,
            optional={
                "type": None,
                "family": "S3",
                "disk_type": None,
                "name_prefix": "ale-harbor",
                "tags": {},
                "start_timeout_sec": 900,
            },
        )

        self.region, self.zone = where["region"], where["zone"]
        self.network_type = kind
        self.public_ip = kind == "public_ip"
        self.vpc_id, self.subnet_id = net["vpc_id"], net["subnet_id"]
        self.security_group_ids = net["security_group_ids"]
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
        self._sdk_cache: tuple[Any, Any, type[Exception]] | None = None

    def validate(self, spec: VmSpec) -> None:
        groups = self.security_group_ids
        if (
            not isinstance(groups, list)
            or not groups
            or not all(isinstance(g, str) and g.strip() for g in groups)
        ):
            # Without one the CVM lands in the VPC default group, which can be
            # open to the internet; cua-server has no authentication.
            raise ValueError(
                "network.security_group_ids must be a non-empty list of security group ids"
            )
        reject_placeholders(
            docker_image=spec.image,
            **{
                "location.region": self.region,
                "location.zone": self.zone,
                "network.vpc_id": self.vpc_id,
                "network.subnet_id": self.subnet_id,
            },
            **{f"network.security_group_ids[{i}]": sg for i, sg in enumerate(groups)},
        )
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
        if self.public_ip and (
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
                if attempt == attempts or exc.get_code() not in _TRANSIENT:
                    raise
                self.logger.warning(
                    "CVM %s failed (%d/%d), retrying: %s",
                    action,
                    attempt,
                    attempts,
                    exc,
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

    def _describe(self, vm_id: str) -> Any | None:
        instances = list(
            getattr(
                self._call("DescribeInstances", {"InstanceIds": [vm_id]}),
                "InstanceSet",
                [],
            )
            or []
        )
        return instances[0] if instances else None

    async def _wait_running(self, vm_id: str) -> str:
        deadline = time.monotonic() + self.start_timeout_sec
        states: list[str] = []
        while time.monotonic() < deadline:
            item = await asyncio.to_thread(self._describe, vm_id)
            if item is not None:
                state = str(getattr(item, "InstanceState", ""))
                if not states or states[-1] != state:
                    states.append(state)
                if state in _TERMINAL:
                    raise RuntimeError(
                        f"vm_not_running: {vm_id} reached {state}; states={' -> '.join(states)}"
                    )
                public = [
                    str(ip) for ip in getattr(item, "PublicIpAddresses", []) or []
                ]
                private = [
                    str(ip) for ip in getattr(item, "PrivateIpAddresses", []) or []
                ]
                # Wait for the public IP whenever one was asked for, also when the runner
                # uses the private one: the guest needs it for pip, the judge and model APIs.
                if state == "RUNNING" and private and (not self.public_ip or public):
                    return private[0]
            await asyncio.sleep(_POLL_SEC)
        # Not TimeoutError: harbor reports any TimeoutError from start() as its
        # own build timeout, which would hide this cause.
        raise RuntimeError(
            f"vm_startup_timeout: {vm_id} not RUNNING with a usable {self.access} IP "
            f"(network.type={self.network_type}) within "
            f"{self.start_timeout_sec}s; states={' -> '.join(states) or '<never listed>'}"
        )

    async def release(self, vm_id: str) -> None:
        # Pay-as-you-go CVMs are destroyed at once (no recycle bin). Terminate
        # is rejected while the instance is still PENDING; wait that out.
        sdk_error = self._sdk()[2]
        for attempt in range(1, 7):
            try:
                await asyncio.to_thread(
                    self._call,
                    "TerminateInstances",
                    {"InstanceIds": [vm_id]},
                    attempts=1,
                )
                return
            except sdk_error as exc:
                if exc.get_code() in _TERMINATE_GONE:
                    return
                if attempt == 6 or exc.get_code() not in _TERMINATE_BUSY:
                    raise
            await asyncio.sleep(10)

    async def state(self, vm_id: str) -> str:
        item = await asyncio.to_thread(self._describe, vm_id)
        return (
            str(getattr(item, "InstanceState", "")).upper()
            if item is not None
            else "NOT_FOUND"
        )

    def manual_delete_hint(self, vm_id: str) -> str:
        return f"tccli cvm TerminateInstances --region {self.region} --InstanceIds '[\"{vm_id}\"]'"
