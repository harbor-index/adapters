from __future__ import annotations

import json
from pathlib import Path

from .adapter import UPSTREAM_ROOT
from .optimization_native import ASSET_HOME, NativeTaskWriter

# The VM image, by far the largest asset, gets a build stage of its own (unpacked to Ubuntu.qcow2).
VM_ARCHIVE = "Ubuntu.qcow2.zip"
ASSETS = "dict(spec['assets'], files=[f for f in spec['assets']['files'] if (f['path'] == '" + VM_ARCHIVE + "') == {vm}])"
IMAGES_DIR = "runners/optimization/optimization_native/osworld_images"
# Upstream's provider container (osworld_provider.py): its capabilities and devices, which the provider slot service
# has, and its mounts, whose targets the slot image holds.
PROVIDER_CAPS = ("NET_ADMIN", "SYS_NICE")
PROVIDER_DEVICES = ("/dev/kvm", "/dev/net/tun", "/dev/vhost-net")
PROVIDER_TARGETS = ("/System.qcow2", "/boot.qcow2", "/provider_entry.sh", "/boot-assets/vmlinuz", "/boot-assets/initrd")
# The provider's VM (RAM_SIZE 4G, CPU_CORES 2) with QEMU and the provider's own services.
PROVIDER_CPUS, PROVIDER_MEMORY_MB = 4, 6144
PROVIDER_SCRIPT = "/opt/agentswe-harbor/agentswe_harbor/optimization_native_provider.py"
# The controller's per-attempt overlays of the VM image, on the volume the provider slot shares (an upstream setting).
OVERLAYS = "/var/agentswe/osworld-overlays"
ENGINE_SOCKET = "/run/agentswe-docker/engine.sock"


class OsworldTaskWriter(NativeTaskWriter):
    """OSWorld: for each case, upstream's controller starts a broker container and, through DesktopEnv's docker
    provider (docker-py), the digest-pinned provider container, whose QEMU runs the pinned Ubuntu VM with KVM. The
    broker runs in the case's slot; the provider in a slot service of its own built from the provider image
    (optimization_native_provider.py), which docker-py reaches through a Docker Engine API endpoint
    (optimization_native_engine.py)."""

    # The lite profile's values (agentswe/config.py LITE_DEFAULTS); an unset effort keeps the vision broker's `high`.
    config_env = {"AGENTSWE_OSWORLD_SCHEMA_STRICT": "0", "AGENTSWE_OSWORLD_EFFORT": "",
                  "AGENTSWE_OSWORLD_MIN_NUMA_FREE_GIB": "", "OSWORLD_PROVIDER_CPUSET": "",
                  "OSWORLD_PROVIDER_CPUSET_MEMS": ""}

    def vm_manifest(self) -> dict:
        return json.loads((self.upstream / IMAGES_DIR / "vm_manifest.json").read_text(encoding="utf-8"))

    def native(self, hidden: bool) -> dict:
        provider = self.vm_manifest()["provider"]
        image = {"Id": provider["local_image_id"], "RepoTags": [], "RepoDigests": [provider["image"]]}
        return {"images": {provider["pull_image"]: image},
                "engine": {"images": [provider["pull_image"]], "cap_add": list(PROVIDER_CAPS),
                           "devices": list(PROVIDER_DEVICES)}}

    def native_stages(self, hidden: bool) -> str:
        vm = f"setup.fetch_assets(cfg, {ASSETS.replace('{vm}', 'True')})"
        rest = f"setup.fetch_assets(cfg, {ASSETS.replace('{vm}', 'False')}); setup.uv_venv(cfg, spec['uv_venv'])"
        # The OSWorld environment's wheels (about 3 GB: torch, CUDA) two at a time, so that a stalled connection to
        # the index restarts at most two of them from zero.
        return (self.setup_stage("osworld-vm", vm)
                + self.setup_stage("osworld-assets", rest, env="UV_CONCURRENT_DOWNLOADS=2 "))

    @property
    def assets_root(self) -> str:
        return f"{ASSET_HOME}/{self.task.data['runner_config']['assets']['root']}"

    def native_final(self, hidden: bool) -> str:
        env = self.runner_env() | {"AGENTSWE_OSWORLD_OVERLAYS": OVERLAYS, "DOCKER_HOST": f"unix://{ENGINE_SOCKET}"}
        return (super().native_final(hidden)
                + f"COPY --from=osworld-vm {self.assets_root} {self.assets_root}\n"
                + f"COPY --from=osworld-assets {ASSET_HOME} {ASSET_HOME}\n"
                + "ENV " + " \\\n    ".join(f"{key}={value}" for key, value in env.items()) + "\n")

    def write_native_context(self, context: Path, setup: Path, env_stages: str, hidden: bool) -> None:
        """The provider slot image: upstream's pinned provider image with the VM image and boot files at the paths
        the controller mounts them from, and the Optimization runtime for the slot service."""
        boot = self.vm_manifest()["boot_assets"]
        python = self.runtime_python
        image = self.vm_manifest()["provider"]["image"]
        entry = f"{UPSTREAM_ROOT}/{IMAGES_DIR}/{boot['entrypoint']['path']}"
        files = [f"{self.assets_root}/{boot[key]['path']}" for key in ("kernel", "initrd")]
        targets = " ".join(PROVIDER_TARGETS)
        (context / "provider.Dockerfile").write_text(
            env_stages + "\n" + self.image_stages("opt-python312") + "\n" + self.native_stages(hidden)
            + f"FROM ${{DOCKER_REGISTRY}}/{image}\n"
            + f"COPY --from=envbuild {self.task.env_prefix} {str(Path(python).parent.parent)}\n"
            + f"COPY --from=osworld-vm {self.assets_root}/Ubuntu.qcow2 {self.assets_root}/Ubuntu.qcow2\n"
            + f"COPY --from=osworld-assets {' '.join(files)} {self.assets_root}/\n"
            + f"COPY upstream/{IMAGES_DIR}/{boot['entrypoint']['path']} {entry}\n"
            + f"COPY agentswe_harbor/optimization_native_provider.py {PROVIDER_SCRIPT}\n"
            + f"RUN mkdir -p /boot-assets && touch {targets}\n"
            + "ENTRYPOINT []\n"
            + f'CMD ["{python}", "{PROVIDER_SCRIPT}"]\n', encoding="utf-8")

    def slot_services(self, prefix: str, context: str, adapter, slots: int, cpus: float, memory_mb: int) -> str:
        return super().slot_services(prefix, context, adapter, slots, cpus, memory_mb) + (
            f"\n\n  {prefix}-osworld-provider:\n"
            "    platform: linux/amd64\n"
            "    build:\n"
            f"      context: {context}\n"
            "      dockerfile: provider.Dockerfile\n"
            "      args: *build-args\n"
            "    init: true\n"
            "    devices:" + "".join(f"\n      - {device}" for device in PROVIDER_DEVICES) + "\n"
            # SYS_ADMIN for the provider's mount and network namespaces, which unconfined AppArmor lets it set up.
            "    cap_add:" + "".join(f"\n      - {cap}" for cap in (*PROVIDER_CAPS, "SYS_ADMIN")) + "\n"
            "    security_opt:\n"
            "      - apparmor=unconfined\n"
            "    sysctls:\n"
            "      - net.ipv4.ip_forward=1\n"
            f"    cpus: {PROVIDER_CPUS}\n"
            f"    mem_limit: {PROVIDER_MEMORY_MB}m\n"
            "    volumes:\n"
            "      - agentswe-state:/var/agentswe"
        )

    def controller_service(self, verifier: bool) -> str:
        """The controllers' container starts the Engine API endpoint before its command (optimization_native.py);
        Harbor starts tests/test.sh once the verifier's is up (compose up --wait)."""
        python = self.runtime_python
        log = "/logs/verifier" if verifier else "/var/agentswe/run"
        entry = f'\n    entrypoint: ["{python}", "-m", "agentswe_harbor.optimization_native", "{log}"]'
        if verifier:
            return (entry + f'\n    healthcheck:\n      test: ["CMD", "test", "-S", "{ENGINE_SOCKET}"]'
                    "\n      interval: 5s\n      timeout: 5s\n      retries: 3\n      start_period: 120s")
        return entry + f'\n    command: ["{python}", "-m", "agentswe_harbor.optimization_devserver"]'
