from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .adapter import RUNTIME_DIR, UPSTREAM_ROOT
from .optimization_native import ASSET_HOME, NativeTaskWriter

NATIVE = Path("runners/optimization/optimization_native")
NATIVE_TASKS = Path("benchmark/evaluator/native_tasks")
# Harbor 0.20.0 with upstream's `site` patch profile (third_party/harbor), the Harbor upstream's TerminalBench
# controller runs for `harbor task migrate` and each case's nested job (runtime optimization_native_harbor.py).
HARBOR = "0.20.0"
SITE_HARBOR = "/opt/agentswe-harbor-site"
# The official task images, built from the migrated and stabilized tasks (see migrate), as root filesystems.
IMAGES_ROOT = "/opt/agentswe-tbench"
ASSETS = f"{ASSET_HOME}/assets/terminalbench"
# What upstream's runner sets for one_stop.py besides the runtime's settings (agentswe/runners/optimization_native_v1.py):
# the Harbor overlay of the Optimization family and its resume policy, which the nested jobs load.
RUNNER_ENV = {
    "OPTIMIZATION_HARBOR_OVERLAY": f"{UPSTREAM_ROOT}/runners/optimization/harbor_overlay",
    "AGENTSWE_INFRA_RESUME_MAX_ATTEMPTS": "3",
    "AGENTSWE_INFRA_RESUME_MIN_WAIT_SEC": "30",
    "AGENTSWE_INFRA_RESUME_MAX_WAIT_SEC": "180",
}
# The controller's build transport settings, at upstream's defaults: the task images are built from them, and the
# controller's migrated task must match the image it runs in (runtime optimization_native_sandbox.py).
TRANSPORT = {"AGENTSWE_TERMINALBENCH_APT_MIRROR": "", "AGENTSWE_TERMINALBENCH_PIP_INDEX": "https://pypi.org/simple",
             "AGENTSWE_TERMINALBENCH_DEBIAN_ARCHIVE": ""}
# A case runs its official task container, its broker and the nested Harbor job in its slot, which needs mount and
# network namespaces for the container (CAP_SYS_ADMIN, no AppArmor or seccomp profile: overlay and pivot_root), packet
# forwarding for its network, an init that reaps the container supervisors, and room for it: `harbor task migrate`
# gives the task containers no resource limits.
SLOT_CPUS, SLOT_MEMORY_MB = 4, 8192
SLOT_SANDBOX = ("      - SYS_ADMIN\n    security_opt:\n      - apparmor=unconfined\n      - seccomp=unconfined\n"
                "    sysctls:\n      - net.ipv4.ip_forward=1\n    cgroup: private\n    init: true\n")
SANDBOX_PACKAGES = "bubblewrap iproute2"
# Build downloads of the official tasks whose host no longer serves the file (HTTP 404), with an archived copy of the
# same file at its sha256: a fetch stage downloads and checks it, and the task's image takes it in place of the download
# (its build context, and so its digest, stays the controller's).
DEAD_DOWNLOADS = {
    "make-mips-interpreter": {
        "line": "RUN curl --retry 5 --retry-all-errors --connect-timeout 30 "
                "https://distro.ibiblio.org/slitaz/sources/packages/d/doom1.wad > doom.wad\n",
        "url": "https://web.archive.org/web/20260714010718id_/"
               "http://distro.ibiblio.org/slitaz/sources/packages/d/doom1.wad",
        "sha256": "1d7d43be501e67d927e415e0b8f3e29c3bf33075e859721816f652a526cac771",
        "target": "doom.wad",
    },
}
EDITING_RUNTIME = ("__init__.py", "cgroups.py", "docker.py", "paths.py", "systemd.py")
INSTRUCTION = re.compile(r"(?ms)^(?P<line>[ \t]*(?P<keyword>[A-Za-z]+)\b.*?)(?<!\\)$")


def environment_digest(entries: dict[str, str]) -> str:
    """A task's build context by its files' paths and sha256 (runtime optimization_native_sandbox.py: the same)."""
    digest = hashlib.sha256()
    for path in sorted(entries):
        digest.update(f"{path}\0{entries[path]}\n".encode())
    return digest.hexdigest()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def context_path(path: str) -> str:
    """A COPY source of the build context as a path of the context stage."""
    relative = path.removeprefix("./")
    return "/" if relative in ("", ".") else "/" + relative


class TbenchTaskWriter(NativeTaskWriter):
    """TerminalBench 2.0: for each case, upstream's controller migrates the official task with Harbor, builds its
    image and runs Harbor's Terminus-2 loop in its container against a broker container, then the official tests.
    The images are built here, the container runs in the case's slot (optimization_native_sandbox.py)."""

    # The verifier's download base reaches the controller; its build transport settings are TRANSPORT's.
    config_env = {"AGENTSWE_TERMINALBENCH_GITHUB_DOWNLOAD_BASE": ""}

    def write(self) -> None:
        with tempfile.TemporaryDirectory(prefix="agentswe-tbench-") as scratch:
            self.scratch = Path(scratch)
            super().write()

    def base_stage(self) -> str:
        """With the tools of the task containers' sandboxes (the Editing family's bubblewrap containers)."""
        return super().base_stage().replace("--no-install-recommends ca-certificates nftables;",
                                            "--no-install-recommends ca-certificates nftables " + SANDBOX_PACKAGES + ";")

    @property
    def controller(self):
        """Upstream's terminalbench_controller.py with the default transport and a wheelhouse of the pinned wheels'
        names (patch_test_dependencies copies it into the task; the image build takes the wheels themselves)."""
        if not hasattr(self, "_controller"):
            for line in self.wheel_sums():
                (self.scratch / "wheelhouse" / line[1]).parent.mkdir(parents=True, exist_ok=True)
                (self.scratch / "wheelhouse" / line[1]).touch()
            saved = dict(os.environ)
            os.environ.update(TRANSPORT | {"AGENTSWE_TERMINALBENCH_WHEELHOUSE": str(self.scratch / "wheelhouse")})
            spec = importlib.util.spec_from_file_location(
                "terminalbench_controller", self.upstream / NATIVE / "terminalbench_controller.py")
            self._controller = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self._controller)
            os.environ.clear()
            os.environ.update(saved)
        return self._controller

    def wheel_sums(self) -> list[tuple[str, str]]:
        sums = self.upstream / self.task.data["runner_config"]["wheels"]["sums"]
        return [tuple(line.split()) for line in sums.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")]

    def migrate(self) -> dict[str, dict]:
        """The official tasks as upstream's controller prepares each one at run time: `harbor task migrate` (Harbor
        0.20.0), then its stabilize_migrated_task steps on the files (the build assets and verifier wheels that it
        copies in are entries of their pinned sha256 here; its image identity check runs at run time)."""
        if hasattr(self, "_migrated"):
            return self._migrated
        controller = self.controller
        out = self.scratch / "migrated"
        subprocess.run([shutil.which("uvx"), "--python", "3.12", "--from", f"harbor=={HARBOR}", "harbor", "task",
                        "migrate", "-i", str(self.task.root / NATIVE_TASKS), "-o", str(out)],
                       check=True, capture_output=True)
        wheels = {path: digest for digest, path in self.wheel_sums()}
        self._migrated = {}
        for task in sorted(out.iterdir()):
            controller.stabilize_build_transport(task)
            if task.name in controller.QEMU_TASKS:
                controller.stabilize_qemu_verifier(task)
            elif task.name in controller.STABILIZED_TEST_TASKS:
                controller.use_evaluator_owned_system_dependencies(task)
                controller.patch_test_dependencies(task)
            environment = task / "environment"
            abi = None
            if (environment / "wheels").is_dir():
                # The wheelhouse patch_test_dependencies copied in, by its own choice: py312 and py313 share wheel
                # names, so the files alone do not tell them apart.
                abi = "py313" if task.name in controller.PY313_TASKS else "py312"
                shutil.rmtree(environment / "wheels")
            entries = {path.relative_to(environment).as_posix(): sha256(path)
                       for path in sorted(environment.rglob("*")) if path.is_file()}
            assets = controller.TASK_BUILD_ASSETS.get(task.name, {})
            entries |= {f"agentswe-assets/{name}": item["sha256"] for name, item in assets.items()}
            if abi:
                entries |= {f"wheels/{path.split('/')[1]}": digest for path, digest in wheels.items()
                            if path.startswith(abi + "/")}
            self._migrated[task.name] = {"dir": environment, "entries": entries, "abi": abi, "assets": {
                name: Path(item["path"]).relative_to(controller.ASSETS_ROOT).as_posix() for name, item in assets.items()}}
        return self._migrated

    def native_tasks(self, hidden: bool) -> list[str]:
        """The official tasks of the cases this image evaluates: dev in the evaluator, held-out in the verifier."""
        adapter = self.import_upstream()[0].adapter
        benchmark = self.task.root / "benchmark"
        role = "hidden" if hidden else "dev"
        return sorted({adapter.native_task_id(benchmark, case) for case in adapter.split_cases(benchmark, role)})

    def pinned(self) -> dict[str, str]:
        """The official base images the controller checks, by tag, at the digests upstream's setup pulls."""
        return {item["image"]: item["ref"] for item in self.task.data["runner_config"]["pull_images"]}

    def locked(self) -> dict[str, dict]:
        """The controller's locked dependency images (docker save archives), each on the pinned base image whose
        layers it starts with."""
        controller = self.controller
        layers = {tag: tuple(item["layers"]) for tag, item in
                  ((item["image"], item) for item in self.task.data["runner_config"]["pull_images"])}
        images = {}
        for image, archive in controller.DERIVED_IMAGE_ARCHIVES.items():
            own = controller.PINNED_IMAGE_LAYERS[image]
            base = next(tag for tag, base_layers in layers.items() if own[:len(base_layers)] == base_layers)
            images[image] = {"base": base, "skip": len(layers[base]),
                             "archive": Path(archive["path"]).relative_to(controller.ASSETS_ROOT).as_posix(),
                             "stage": "tb-locked-" + re.sub(r"[^a-z0-9]+", "-", image.split("/")[-1]).strip("-")}
        return images

    def native(self, hidden: bool) -> dict:
        """The pinned base images, the image's task images (their build contexts' digests, root filesystems and
        recorded configuration) and the locked image archives."""
        images = {tag: {"Id": ref.split("@", 1)[1], "RepoTags": [tag], "RepoDigests": [ref],
                        "RootFS": {"Type": "layers", "Layers": item["layers"]}}
                  for tag, ref, item in ((item["image"], item["ref"], item)
                                         for item in self.task.data["runner_config"]["pull_images"])}
        tasks = {name: {"digest": environment_digest(self.migrate()[name]["entries"]),
                        "root": f"{IMAGES_ROOT}/{name}/rootfs", "config": f"{IMAGES_ROOT}/{name}"}
                 for name in self.native_tasks(hidden)}
        return {"images": images, "tasks": tasks,
                "archives": {image: f"{ASSETS}/{item['archive']}" for image, item in self.locked().items()}}

    def write_native_context(self, context: Path, setup: Path, env_stages: str, hidden: bool) -> None:
        sums = Path(self.task.data["runner_config"]["wheels"]["sums"])
        (setup / sums).parent.mkdir(parents=True)
        shutil.copy2(self.upstream / sums, setup / sums)
        shutil.copytree(self.upstream / "third_party" / "harbor", context / "harbor-site",
                        ignore=shutil.ignore_patterns("__pycache__", "tests"))
        migrated = self.migrate()
        for name in self.native_tasks(hidden):
            shutil.copytree(migrated[name]["dir"], context / "tbench" / name)
        (context / "agentswe_editing").mkdir()
        for name in EDITING_RUNTIME:
            shutil.copy2(RUNTIME_DIR / "agentswe_editing" / name, context / "agentswe_editing" / name)

    def native_stages(self, hidden: bool) -> str:
        assets = self.setup_stage("tbench-assets", "setup.fetch_assets(cfg, spec['assets']); "
                                                   "setup.fetch_wheels(cfg, spec['wheels'])")
        # As upstream's setup installs it (agentswe/setup.py ensure_harbor), on the CPython 3.12 of opt-python312.
        harbor = (f"FROM opt-python312-fetch AS harbor-site\n"
                  f"ARG PIP_INDEX_URL=https://pypi.org/simple\n"
                  f"COPY harbor-site /src/harbor\n"
                  f"RUN /python/bin/python3 -m venv {SITE_HARBOR} \\\n"
                  f' && {SITE_HARBOR}/bin/pip install -q --index-url "$PIP_INDEX_URL" '
                  f"-c /src/harbor/constraints-0.20.0.txt harbor=={HARBOR} \\\n"
                  f" && {SITE_HARBOR}/bin/python -B /src/harbor/harbor_patch.py apply --venv {SITE_HARBOR} "
                  f"--profile site --receipt {SITE_HARBOR}/receipt-site.json\n\n")
        names = self.native_tasks(hidden)
        locked = {image: item for image, item in self.locked().items()
                  if any(f"FROM {image}" in (self.migrate()[name]["dir"] / "Dockerfile").read_text() for name in names)}
        stages = "".join(self.locked_stage(item) for item in locked.values())
        stages += "".join(self.task_stages(name, locked) for name in names)
        return assets + harbor + stages

    def locked_stage(self, item: dict) -> str:
        """A locked dependency image: its pinned base with the archive's further layers applied, as `docker load`
        restores it (optimization_native_layers.py)."""
        return (f"FROM {self.pinned()[item['base']]} AS {item['stage']}\n"
                f"RUN --mount=type=bind,from=opt-python312,source=/python,target=/run/agentswe-python \\\n"
                f"    --mount=type=bind,from=tbench-assets,source={ASSETS}/{item['archive']},target=/run/agentswe-image \\\n"
                f"    --mount=type=bind,source=agentswe_harbor/optimization_native_layers.py,target=/run/agentswe-layers.py \\\n"
                f"    /run/agentswe-python/bin/python3 -I /run/agentswe-layers.py /run/agentswe-image {item['skip']}\n\n")

    def task_stages(self, name: str, locked: dict) -> str:
        """The official task's image as its stabilized Dockerfile builds it, as stages named tb-<task>-*: its build
        context (the task's files, its build assets and verifier wheels), its own stages, and the image's environment
        (as a build step's shell starts with it: the image's and the build's proxy settings) and working directory."""
        record = self.migrate()[name]
        context = (f"FROM scratch AS tb-{name}-context\n"
                   f"COPY tbench/{name}/ /\n"
                   + "".join(f"COPY --from=tbench-assets {ASSETS}/{path} /agentswe-assets/{asset}\n"
                             for asset, path in record["assets"].items())
                   + (f"COPY --from=tbench-assets {ASSETS}/wheelhouse/{record['abi']}/ /wheels/\n" if record["abi"] else ""))
        bases = self.pinned() | {image: item["stage"] for image, item in locked.items()}
        image = self.rewrite((record["dir"] / "Dockerfile").read_text(encoding="utf-8"), name, bases)
        fetch = ""
        if name in DEAD_DOWNLOADS:
            dead = DEAD_DOWNLOADS[name]
            if image.count(dead["line"]) != 1:
                raise RuntimeError(f"{name}: unexpected download in the stabilized Dockerfile")
            fetch = (f"FROM opt-python312-fetch AS tb-{name}-download\n"
                     f'RUN curl -fsSL --retry 5 --retry-all-errors --connect-timeout 30 -o /download "{dead["url"]}" \\\n'
                     f' && echo "{dead["sha256"]}  /download" | sha256sum -c -\n\n')
            image = image.replace(dead["line"], f"COPY --from=tb-{name}-download /download {dead['target']}\n")
        config = (f"FROM tb-{name} AS tb-{name}-config\n"
                  f"USER root\n"
                  f"RUN cat /proc/$$/environ > /agentswe-env && pwd > /agentswe-workdir\n")
        return context + "\n" + fetch + image + "\n" + config + "\n"

    @staticmethod
    def rewrite(dockerfile: str, name: str, bases: dict[str, str]) -> str:
        """The task's Dockerfile with its stages named tb-<name>-<stage> (the last one tb-<name>), its pinned and locked
        base images at their pins, its other Docker Hub images through the DOCKER_REGISTRY mirror (as the adapter's
        own images), and the sources of its COPY instructions in its context stage."""
        aliases = [match.group(1).lower() for match in re.finditer(r"(?mi)^\s*FROM\s+.*?\s+AS\s+(\S+)\s*$", dockerfile)]
        froms = len(re.findall(r"(?mi)^\s*FROM\s", dockerfile))
        seen = 0

        def stage(value: str) -> str:
            if value.lower() in aliases:
                return f"tb-{name}-{value.lower()}"
            if value in bases:
                return bases[value]
            registry, _, path = value.partition("/")
            if value == "scratch" or (path and ("." in registry or ":" in registry or registry == "localhost")):
                return value
            return f"${{DOCKER_REGISTRY}}/{value if path else 'library/' + value}"

        def instruction(match: re.Match) -> str:
            nonlocal seen
            line, keyword = match.group("line"), match.group("keyword").upper()
            if keyword == "FROM":
                seen += 1
                parts = line.split()
                options = [part for part in parts[1:] if part.startswith("--")]
                image = next(part for part in parts[1:] if not part.startswith("--"))
                alias = f"tb-{name}" if seen == froms else f"tb-{name}-{(parts[-1] if len(parts) > 2 and parts[-2].upper() == 'AS' else str(seen)).lower()}"
                return " ".join(["FROM", *options, stage(image), "AS", alias])
            if keyword == "COPY":
                if "[" in line.split(None, 1)[1].lstrip()[:1]:
                    raise RuntimeError(f"{name}: COPY in JSON form is not supported: {line}")
                parts = line.replace("\\\n", " ").split()
                options = [part for part in parts[1:] if part.startswith("--")]
                paths = [part for part in parts[1:] if not part.startswith("--")]
                if any(option.startswith("--from=") for option in options):
                    options = [f"--from={stage(option.split('=', 1)[1])}" if option.startswith("--from=") else option
                               for option in options]
                    return " ".join(["COPY", *options, *paths])
                sources = [context_path(path) for path in paths[:-1]]
                return " ".join(["COPY", *options, f"--from=tb-{name}-context", *sources, paths[-1]])
            return line

        return INSTRUCTION.sub(instruction, dockerfile)

    def native_final(self, hidden: bool) -> str:
        env = self.runner_env() | RUNNER_ENV
        copies = "".join(f"COPY --from=tb-{name} / {IMAGES_ROOT}/{name}/rootfs/\n"
                         f"COPY --from=tb-{name}-config /agentswe-env /agentswe-workdir {IMAGES_ROOT}/{name}/\n"
                         for name in self.native_tasks(hidden))
        return (super().native_final(hidden)
                + f"COPY --from=tbench-assets {ASSET_HOME} {ASSET_HOME}\n"
                + f"COPY --from=harbor-site {SITE_HARBOR} {SITE_HARBOR}\n"
                + copies
                + "COPY agentswe_editing /opt/agentswe-harbor/agentswe_editing\n"
                + "ENV " + " \\\n    ".join(f"{key}={value}" for key, value in env.items()) + "\n")

    def slot_services(self, prefix: str, context: str, adapter, slots: int, cpus: float, memory_mb: int) -> str:
        services = super().slot_services(prefix, context, adapter, slots, SLOT_CPUS, SLOT_MEMORY_MB)
        caps = "    cap_add:\n      - NET_ADMIN\n"
        if services.count(caps) != slots:
            raise RuntimeError("unexpected Optimization slot services")
        return services.replace(caps, caps + SLOT_SANDBOX)
