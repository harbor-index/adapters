"""Harbor Docker environment for IPv4 kernels with legacy netfilter support."""

import json
from pathlib import Path

from harbor.environments.docker.docker import DockerEnvironment


class LegacyDockerEnvironment(DockerEnvironment):
    """Keep Harbor's phase policies and use an IPv4 legacy sidecar."""

    _EGRESS_CONTROL_SIDECAR_CONTEXT_PATH = Path(__file__).with_name("legacy-egress-sidecar")
    _EGRESS_CONTROL_SIDECAR_DOCKER_NAME = "harbor-prebuilt:physcibench-legacy-egress"
    _DOCKER_COMPOSE_EGRESS_CONTROL_PATH = _EGRESS_CONTROL_SIDECAR_CONTEXT_PATH / "compose.yaml"

    @classmethod
    def _egress_control_kernel_support(cls) -> bool:
        # This explicitly selected backend validates IPv6 isolation and installs
        # real legacy rules before its sidecar reports ready.
        return True

    def _write_egress_control_services_compose_file(self) -> Path | None:
        path = super()._write_egress_control_services_compose_file()
        if not self._enable_egress_control:
            return path

        if self._user_compose_paths() or path is None:
            raise ValueError("Legacy egress requires a Dockerfile without task-supplied Compose services.")

        config = json.loads(path.read_text())
        for service in config["services"].values():
            service["cap_drop"] = ["NET_ADMIN", "NET_RAW"]
            service["security_opt"] = ["no-new-privileges:true"]
        path.write_text(json.dumps(config, indent=2))
        return path
