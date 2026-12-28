from __future__ import annotations

import importlib
import math
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

from .adapter import (AUTHORS, BUILD_ARGS, BUILDER_ENV, EVALUATION_ENV, RUNTIME_DIR,
                      TEMPLATE_DIR as CREATION_TEMPLATE_DIR, UPSTREAM_COMMIT, UPSTREAM_ROOT, VERIFIER_SETUP_SEC,
                      TaskWriter, copy_overlaid)

TEMPLATE_DIR = Path(__file__).resolve().parent / "task-template-optimization"
BENCHMARK_ROOT = f"{UPSTREAM_ROOT}/benchmarks/optimization"
# Where upstream's controllers find the per-case runtimes they mount (AGENTSWE_SNAPSHOTS, runner_config host_exports).
SNAPSHOTS = "/opt/agentswe-snapshots"
# Build args of upstream's Optimization runtime images (images.json build_args_from_config), besides BUILD_ARGS.
RUNTIME_BUILD_ARGS = {
    "PBS_BASE_URL": "${AGENTSWE_PBS_BASE_URL:-https://github.com/astral-sh/python-build-standalone/releases/download}",
    "GITHUB_CODELOAD": "${AGENTSWE_GITHUB_CODELOAD:-https://codeload.github.com}",
}
# In Optimization the RUNTIME role serves the agents under test, the user simulator and the graders; of the JUDGE role
# only its effort is used (upstream docs/ENV.md).
EVALUATION_KEYS = ("AGENTSWE_RUNTIME_BASE_URL", "AGENTSWE_RUNTIME_API_KEY", "AGENTSWE_RUNTIME_MODEL",
                   "AGENTSWE_RUNTIME_EFFORT", "AGENTSWE_JUDGE_EFFORT")
# Names the per-case brokers are reached by: the network alias of the native controllers' brokers, the service name
# of the BrowseComp Candidate's broker.
SLOT_HOSTS = {
    "tau3-tool-agent-optimization-v1": ("model-broker",),
    "pinchbench-openclaw-agent-optimization-v1": ("model-broker",),
    "browsecomp-search-agent-optimization-v1": ("browsecomp-broker",),
    # Their controllers' brokers are containers of the evaluator's own Docker daemon (optimization_native.py).
    "terminalbench-code-agent-optimization-v1": (),
    "osworld-desktop-agent-optimization-v1": (),
}
# Snapshots only the evaluator-owned grader reads (upstream mounts PinchBench's task definitions and grading
# criteria into its grader container only).
GRADER_SNAPSHOTS = ("/pinchbench",)
# Upper bound of one case's evaluation besides its Candidate and Eval jobs: the native controller's attempts at the
# timeouts of its runtime steps, or BrowseComp's row retries (adapter.py MAX_ROW_INFRASTRUCTURE_RETRIES).
EXTRA_CASE_SEC = {
    "tau3-tool-agent-optimization-v1": 3 * 1000,
    "pinchbench-openclaw-agent-optimization-v1": 3 * (120 + 600 + 90 + 700),
    "browsecomp-search-agent-optimization-v1": 3 * 2 * (960 + 120),
    # The controller's attempts at its nested Harbor job's timeout (terminalbench_controller.py).
    "terminalbench-code-agent-optimization-v1": 3 * 4200,
    # The controller's attempts at its runtime's timeout (osworld_controller.py), for each of the n_concurrent cases
    # that its VM admission gate runs one at a time.
    "osworld-desktop-agent-optimization-v1": 4 * 5 * 2700,
}
# Decrypts an encrypted row bundle (task.json encrypted_rows) with upstream's agentswe/profiles.decrypt_rows.
DECRYPT = ("import sys; from pathlib import Path; sys.path.insert(0, '/src'); from agentswe.profiles import decrypt_rows; "
           "decrypt_rows(Path('/src/rows.json'), Path('{destination}'))")
# The public Builder package from the decrypted benchmark (one_stop.prepare_public_builder_package).
PUBLIC_PACKAGE = (DECRYPT.format(destination="/src/benchmark") + "; sys.path.insert(0, '/src/runner'); import one_stop; "
                  "one_stop.prepare_public_builder_package(builder_package=Path('/src/benchmark'), "
                  "benchmark=Path('/src/benchmark'), destination=Path('/builder-package'))")
# Image builds before the evaluator starts its starter baseline.
BUILD_SEC = 3600
# The freeze itself, once the dev round it waits for has ended.
FREEZE_SEC = 7200
ARCHIVE = "http://archive.ubuntu.com/ubuntu"
ARCHIVE_SOURCES = ('sed -i "s|http://archive.ubuntu.com/ubuntu|${UBUNTU_ARCHIVE_URL}|g; '
                   's|http://security.ubuntu.com/ubuntu|${UBUNTU_ARCHIVE_URL}|g" /etc/apt/sources.list.d/ubuntu.sources; '
                   "apt-get update;")


class OptimizationTaskWriter(TaskWriter):
    """One Harbor task from an upstream Optimization task (tasks/optimization/<id>), driven by
    runners/optimization/one_stop.py and adapter.py inside the task."""

    template_dir = TEMPLATE_DIR

    def write(self) -> None:
        shutil.copytree(self.template_dir, self.destination, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(CREATION_TEMPLATE_DIR / "environment" / "submit_dev_candidate",
                     self.destination / "environment" / "submit_dev_candidate")
        one_stop, prompt_prior = self.import_upstream()
        adapter = one_stop.adapter
        env_stages = self.env_build_stages()
        evaluator = self.destination / "environment" / "evaluator"
        self.write_evaluator_context(evaluator, adapter, env_stages, hidden=False)
        self.write_evaluator_context(self.destination / "tests", adapter, env_stages, hidden=True)
        benchmark = evaluator / "upstream" / "tasks" / self.task.family / self.task.task_id / "benchmark"
        contract = adapter.benchmark_contract(benchmark)
        dev_cases = adapter.split_cases(benchmark, "dev")
        self.write_builder_context(one_stop, adapter, benchmark, env_stages)
        cpus, memory_mb = self.case_resources(adapter)
        slots = int(self.task.data["runner_config"]["n_concurrent"])
        bounds = self.time_bounds(adapter, contract, slots)
        self.render("environment/docker-compose.yaml", {
            "BUILD_ARGS": self.yaml_mapping(BUILD_ARGS | RUNTIME_BUILD_ARGS, 2),
            "RUNTIME_PREFIX": str(adapter.CONTAINER_ENV_PREFIX),
            "EVALUATOR_ENV": self.yaml_mapping(self.evaluation_env() | BUILDER_ENV, 6),
            "SLOT_NAMES": "".join(f"\n      - evaluator-slot-{index}" for index in range(1, slots + 1)),
            "SLOTS": self.slot_services("evaluator-slot", "./evaluator", adapter, slots, cpus, memory_mb),
            "CASE_CPUS": str(cpus),
            "CASE_MEMORY": f"{memory_mb}m",
            "BASELINE_SEC": str(bounds["baseline"]),
        })
        self.render("tests/docker-compose.yaml", {
            "BUILD_ARGS": self.yaml_mapping(BUILD_ARGS | RUNTIME_BUILD_ARGS, 2),
            "SLOT_NAMES": "".join(f"\n      - verifier-slot-{index}" for index in range(1, slots + 1)),
            "SLOTS": self.slot_services("verifier-slot", ".", adapter, slots, cpus, memory_mb),
        })
        self.render("task.toml", self.toml_values(contract, cpus, memory_mb, bounds))
        # Upstream's Builder prompt, unchanged.
        prior = prompt_prior.prior_for_benchmark(str(contract["benchmark_id"]))
        self.render("instruction.md", {
            "BUILDER_INSTRUCTION": one_stop.builder_instruction(
                int(self.task.data["protocol"]["max_dev_rounds"]), len(dev_cases), prior.text),
        })
        for script in self.destination.rglob("*.sh"):
            script.chmod(0o755)

    def render(self, relative: str, values: dict[str, str]) -> None:
        super().render(relative, values | self.native_values(relative, values))

    def native_values(self, relative: str, values: dict[str, str]) -> dict[str, str]:
        """Template values of the tasks whose evaluators run a Docker daemon of their own (optimization_native.py)."""
        return {"EVALUATOR_NATIVE": "", "VERIFIER_NATIVE": "", "NATIVE_VOLUMES": ""}

    def import_upstream(self):
        """runners/optimization/one_stop.py with the adapter.py and prompt_prior.py next to it."""
        for name in ("one_stop", "adapter", "prompt_prior", "runtime_contract"):
            sys.modules.pop(name, None)
        path = str(self.upstream / "runners" / "optimization")
        sys.path.insert(0, path)
        try:
            return importlib.import_module("one_stop"), importlib.import_module("prompt_prior")
        finally:
            sys.path.remove(path)

    def evaluation_env(self) -> dict[str, str | None]:
        return {key: EVALUATION_ENV[key] for key in EVALUATION_KEYS} | self.search_env()

    def case_resources(self, adapter) -> tuple[float, int]:
        """Upstream's per-case container resources (runners/optimization/task-template/task.toml)."""
        environment = tomllib.loads(adapter.task_toml(self.benchmark_id))["environment"]
        return environment["cpus"], environment["memory_mb"]

    @property
    def benchmark_id(self) -> str:
        return self.task.data["runner_config"]["benchmark_name"]

    def time_bounds(self, adapter, contract: dict, slots: int) -> dict[str, int]:
        """Upper bounds of the starter baseline (dev cases) and the two held-out phases, upstream's per-case jobs
        `slots` at a time at their own limits (Candidate and Eval jobs, the native evaluation in between)."""
        limits = [tomllib.loads(text) for text in (adapter.task_toml(self.benchmark_id), adapter.eval_task_toml(self.benchmark_id))]
        case_sec = sum(limit["agent"]["timeout_sec"] + limit["verifier"]["timeout_sec"] for limit in limits)
        case_sec += EXTRA_CASE_SEC[self.benchmark_id]
        dev, hidden = (len(contract["splits"][split]["cases"]) for split in ("dev", "hidden"))
        return {"baseline": int(math.ceil(dev / slots) * case_sec),
                "heldout": int(math.ceil(2 * hidden / slots) * case_sec)}

    def slot_services(self, prefix: str, context: str, adapter, slots: int, cpus: float, memory_mb: int) -> str:
        """The containers that run upstream's per-case jobs and native evaluations, one case at a time each."""
        hosts = "".join(f'\n      - "{host}:127.0.0.1"' for host in SLOT_HOSTS[self.benchmark_id])
        python = f"{adapter.CONTAINER_ENV_PREFIX}/bin/python"
        return "".join(
            f"\n\n  {prefix}-{index}:\n"
            f"    platform: linux/amd64\n"
            f"    build:\n"
            f"      context: {context}\n"
            f"      args: *build-args\n"
            f'    command: ["{python}", "-m", "agentswe_harbor.optimization_worker", "{index}"]\n'
            f"    cap_add:\n"
            f"      - NET_ADMIN\n"
            f"    cpus: {cpus}\n"
            f"    mem_limit: {memory_mb}m\n"
            + (f"    extra_hosts:{hosts}\n" if hosts else "")
            + f"    volumes:\n"
            f"      - agentswe-state:/var/agentswe"
            for index in range(1, slots + 1)
        )

    def toml_values(self, contract: dict, cpus: float, memory_mb: int, bounds: dict[str, int]) -> dict[str, str]:
        protocol = self.task.data["protocol"]
        return {
            "CASE_CPUS": str(cpus),
            "CASE_MEMORY_MB": str(memory_mb),
            "TASK_ID": self.task.task_id,
            "SHORT": self.task.data["short"],
            "TITLE": self.task.data["title"],
            "FAMILY": self.task.family,
            "TIER": self.task.data.get("tier", ""),
            "LITE": "true" if self.task.data.get("lite") else "false",
            "AUTHORS": ", ".join(f'{{ name = "{name}" }}' for name in AUTHORS),
            "COMMIT": UPSTREAM_COMMIT,
            "PROFILE": self.profile,
            "BENCHMARK_ID": str(contract["benchmark_id"]),
            # Upstream's formal session: one_stop.py scores a run only after its max_dev_rounds accepted rounds.
            "BUILDER_TIMEOUT": f"{float(protocol['builder_session_sec'])}",
            "VERIFIER_TIMEOUT": f"{float(VERIFIER_SETUP_SEC + bounds['heldout'])}",
            # Upstream's freeze first waits for a dev round still being evaluated, bounded like the starter baseline.
            "FREEZE_TIMEOUT": f"{float(FREEZE_SEC + bounds['baseline'])}",
            "ENVIRONMENT_TIMEOUT": f"{float(BUILD_SEC + bounds['baseline'])}",
            "MAX_DEV_ROUNDS": str(protocol["max_dev_rounds"]),
            "VERIFIER_ENV": "\n".join(
                f'{key} = "${{{key}}}"' if value is None else f'{key} = "${{{key}:-{value}}}"'
                for key, value in self.evaluation_env().items()
            ),
        }

    def image_stages(self, image: str) -> str:
        """An upstream images/<image>/Dockerfile from its first FROM, as build stages named <image>-<stage> and, for
        the final one, <image>; the Python base the runtime images name (BASE_IMAGE) is the opt-python312 stage. The
        fetch stages install their download tools from the live Ubuntu archive; UBUNTU_ARCHIVE_URL, the archive
        mirror of the environment builds, serves it there too (the archive itself by default)."""
        lines = (self.upstream / "images" / image / "Dockerfile").read_text(encoding="utf-8").splitlines()
        lines = lines[next(index for index, line in enumerate(lines) if line.startswith("FROM ")):]
        froms = [index for index, line in enumerate(lines) if line.startswith("FROM ")]
        stages = {lines[index].split()[3] for index in froms[:-1]}
        for index, line in enumerate(lines):
            if index in froms:
                source = line.split()[1]
                source = "opt-python312" if source == "${BASE_IMAGE}" else (f"{image}-{source}" if source in stages else source)
                lines[index] = f"FROM {source} AS {image if index == froms[-1] else image + '-' + line.split()[3]}"
            else:
                lines[index] = re.sub(r"--from=(\S+)", lambda match: f"--from={image}-{match.group(1)}"
                                      if match.group(1) in stages else match.group(0), line)
        text = "\n".join(lines) + "\n"
        blocks = re.split(r"(?m)^(?=FROM )", text)
        return "".join(
            re.sub(r"\n", f"\nARG UBUNTU_ARCHIVE_URL={ARCHIVE}\n", block, count=1).replace("apt-get update;", ARCHIVE_SOURCES)
            if "apt-get update;" in block else block
            for block in blocks
        )

    def runtime_images(self) -> list[str]:
        """Upstream's per-case runtime images of the task (task.json images), after the Python base every image of
        this family starts from."""
        images = [image for image in self.task.data["images"] if image.startswith("opt-") and image != "opt-python312"]
        return ["opt-python312", *images]

    def base_stage(self) -> str:
        """The image of the evaluator, its slot services and the verifier: upstream's opt-python312 (the pinned Ubuntu
        24.04 its native per-case containers start from, its CA bundle, Python 3.12 at /python), so the processes
        that stand in for those containers see their root filesystem, plus nftables for the per-case network
        policies (trial.py). The package comes from opt-python312's own apt snapshot step."""
        lines = self.python_image().splitlines()
        start = next(index for index, line in enumerate(lines) if line.startswith("FROM ") and line.endswith(" AS base"))
        end = next(index for index in range(start + 1, len(lines)) if lines[index].startswith("FROM "))
        stage = "\n".join(["FROM opt-python312", *lines[start + 1:end]]).rstrip() + "\n"
        package = "--no-install-recommends ca-certificates;"
        if stage.count(package) != 1:
            raise RuntimeError("unexpected upstream opt-python312 Dockerfile")
        return stage.replace(package, "--no-install-recommends nftables;")

    def python_image(self) -> str:
        return (self.upstream / "images" / "opt-python312" / "Dockerfile").read_text(encoding="utf-8")

    def slot_image(self) -> str:
        """The pinned image opt-python312 starts from, the one upstream's tau3 and PinchBench controllers run their
        containers from (registry-relative)."""
        return re.search(r"^FROM \$\{DOCKER_REGISTRY\}/(library/ubuntu@sha256:[0-9a-f]{64}) AS base$",
                         self.python_image(), re.M).group(1)

    def runtime_layout(self) -> tuple[str, str]:
        """COPY lines for the paths upstream exports from the runtime images to the host (runner_config host_exports),
        placed at the paths its controllers mount them, and the snapshot links its controllers look them up by."""
        exports = self.task.data["runner_config"].get("host_exports", [])
        # opt-python312 is the image's own base.
        copies = "".join(f"COPY --from={item['image']} {item['path']} {item['path']}\n"
                         for item in exports if item["image"] != "opt-python312")
        links = [f"ln -s {item['path']} {SNAPSHOTS}/{item['dest'].removeprefix('snapshots/')}"
                 for item in exports if item["dest"].startswith("snapshots/")]
        graders = [f"chown -R root:agentswe-sidecar {path} && chmod -R o-rwx {path}"
                   for path in GRADER_SNAPSHOTS if any(item["path"] == path for item in exports)]
        layout = "".join(f" \\\n && {command}" for command in [f"mkdir -p {SNAPSHOTS}", *links, *graders])
        return copies, layout

    def write_evaluator_context(self, context: Path, adapter, env_stages: str, hidden: bool) -> None:
        upstream_task = context / "upstream" / "tasks" / self.task.family / self.task.task_id
        ignore = None if hidden else shutil.ignore_patterns("test_cases")
        copy_overlaid(self.task, "benchmark", self.profile, upstream_task / "benchmark", ignore=ignore)
        shutil.copy2(self.task.root / "task.json", upstream_task / "task.json")
        for part in (("runners", "optimization"), ("broker", "agentswe_broker")):
            shutil.copytree(self.upstream.joinpath(*part), context.joinpath("upstream", *part),
                            ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(RUNTIME_DIR / "agentswe_harbor", context / "agentswe_harbor",
                        ignore=shutil.ignore_patterns("__pycache__", "optimization_native*"))
        shutil.copytree(RUNTIME_DIR / "optimization-bin", context / "bin")
        self.copy_env_spec(context)
        for image in self.runtime_images():
            for item in (self.upstream / "images" / image).iterdir():
                if item.name != "Dockerfile":
                    shutil.copytree(item, context / item.name) if item.is_dir() else shutil.copy2(item, context / item.name)
        copies, layout = self.runtime_layout()
        task_dir = f"{UPSTREAM_ROOT}/tasks/{self.task.family}/{self.task.task_id}"
        rows_stage = ""
        if self.task.data.get("encrypted_rows"):
            rows_stage = self.rows_stage(context, "opt-python312", "/python/bin/python3",
                                         DECRYPT.format(destination="/rows"))
            # The held-out rows are decrypted into the verifier image only; the gold file holds every row, as
            # upstream mounts it into every Eval job.
            for part in ("dev_cases", "evaluator/gold.json", *(["test_cases"] if hidden else [])):
                copies += f"COPY --from=rows /rows/{part} {task_dir}/benchmark/{part}\n"
        self.render("tests/Dockerfile" if hidden else "environment/evaluator/Dockerfile", {
            "ENV_BUILD_STAGES": env_stages,
            "RUNTIME_STAGES": "\n".join(self.image_stages(image) for image in self.runtime_images()) + rows_stage,
            "BASE_STAGE": self.base_stage(),
            "ENV_PREFIX": self.task.env_prefix,
            "RUNTIME_PREFIX": str(adapter.CONTAINER_ENV_PREFIX),
            "RUNTIME_COPIES": copies,
            "RUNTIME_LAYOUT": layout,
            "UPSTREAM_ROOT": UPSTREAM_ROOT,
            "TASK_DIR": task_dir,
            "BENCHMARK_ROOT": BENCHMARK_ROOT,
            "BENCHMARK_LINK": f"{BENCHMARK_ROOT}/{self.benchmark_id}",
            "SNAPSHOTS": SNAPSHOTS,
            "SLOT_IMAGE": self.slot_image(),
        })

    def rows_stage(self, context: Path, base: str, python: str, script: str, copies: str = "") -> str:
        """Upstream keeps a task's rows encrypted in its repository (task.json encrypted_rows) and decrypts them only
        where it stages the task (agentswe/profiles.decrypt_rows): the generated task carries the ciphertext and a
        build stage decrypts it."""
        shutil.copy2(self.task.root / self.task.data["encrypted_rows"]["bundle"], context / "rows.json")
        shutil.copytree(self.upstream / "agentswe", context / "agentswe-package", ignore=shutil.ignore_patterns("__pycache__"))
        return (f"\nFROM {base} AS rows\nCOPY agentswe-package /src/agentswe\nCOPY rows.json /src/rows.json\n{copies}"
                f'RUN {python} -c "{script}"\n')

    def write_builder_context(self, one_stop, adapter, benchmark: Path, env_stages: str) -> None:
        """Upstream's Builder container (one_stop.builder_compose): the public package, the runtime prefix read-only,
        /workspace/submission and the controller socket; one_stop.main passes the benchmark as the builder package.
        Encrypted rows give the public package its dev cases in the image build."""
        context = self.destination / "environment"
        package_stage, package = "", "builder-package"
        if self.task.data.get("encrypted_rows"):
            shutil.copytree(benchmark, context / "benchmark")
            shutil.copytree(self.upstream / "runners" / "optimization", context / "optimization-runner",
                            ignore=shutil.ignore_patterns("__pycache__"))
            package_stage = self.rows_stage(context, "envbuilder", "python3", PUBLIC_PACKAGE,
                                            "COPY benchmark /src/benchmark\nCOPY optimization-runner /src/runner\n") + "\n"
            package = "--from=rows /builder-package"
        else:
            one_stop.prepare_public_builder_package(builder_package=benchmark, benchmark=benchmark,
                                                    destination=context / "builder-package")
        self.copy_env_spec(context)
        shutil.copy2(self.upstream / "runners" / "optimization" / "builder-template" / "environment" / "submit_dev_candidate",
                     context / "submit_dev_candidate.upstream")
        with tempfile.TemporaryDirectory() as tmp:
            compose = one_stop.builder_compose(
                public_package=context / "builder-package", env_prefix=Path(tmp), workspace_submission=Path(tmp),
                controller_socket=Path(tmp) / "dev-controller.sock", controller_token="",
                max_dev_rounds=int(self.task.data["protocol"]["max_dev_rounds"]))
        service = compose["services"]["main"]
        targets = {volume["target"] for volume in service["volumes"]}
        expected = {"/builder-package", str(adapter.CONTAINER_ENV_PREFIX), "/workspace/submission",
                    one_stop.CONTROLLER_CONTAINER_SOCKET}
        if targets != expected:
            raise RuntimeError(f"unexpected upstream Builder mounts: {sorted(targets)}")
        # The controller token comes from the evaluator at run time (environment/submit_dev_candidate).
        environment = {key: value for key, value in service["environment"].items() if key != "AGENTSWE_DEV_CONTROLLER_TOKEN"}
        self.render("environment/Dockerfile", {
            "ENV_BUILD_STAGES": env_stages + package_stage,
            "PUBLIC_PACKAGE": package,
            # Upstream Builder trials run FROM builder-codex (Node 24.6.0 + Codex 0.144.1).
            "BASE_STAGE": self.upstream_stage("builder-codex"),
            "ENV_PREFIX": self.task.env_prefix,
            "RUNTIME_PREFIX": str(adapter.CONTAINER_ENV_PREFIX),
            "BUILDER_ENV": " \\\n    ".join(f"{key}={value}" for key, value in sorted(environment.items())),
        })
