from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from types import SimpleNamespace

from . import editing_extract
from .adapter import (AUTHORS, BUILD_ARGS, BUILDER_ENV, BUILDER_SESSION_SEC, EVALUATION_ENV, RUNTIME_DIR,
                      UPSTREAM_COMMIT, UPSTREAM_ROOT, TaskWriter)
from .runtime.agentswe_editing.builder import OWN_PATH, mount_key

# Editing tasks the adapter generates. The README gives the reason for each excluded task.
EDITING_TASKS = ("deeptutor-adaptive-remediation",)
EDITING_TEMPLATE_DIR = Path(__file__).resolve().parent / "task-template-editing"
EDITING_RUNTIME = RUNTIME_DIR / "agentswe_editing"
EDITING_BIN = RUNTIME_DIR / "editing-bin"
# AGENTSWE_HOME inside the evaluator: upstream's setup renders the control plane, the task trees, their a0 and their
# environments there.
HOME = "/opt/agentswe-home"
BUILDER_VIEW = "/run/agentswe-builder"
BUILDER_WORK = "/run/agentswe-builder-work"
# Upstream files the evaluator's setup and formal run read (agentswe/runners/editing_agentloop_v1.setup).
UPSTREAM_PARTS = (("agentswe",), ("runners", "editing"), ("broker", "agentswe_broker"), ("profiles",),
                  ("images", "edit-code-judge"))
# Packages the evaluator adds to upstream's task-base: the sandbox (bubblewrap), the cgroup and mount tools of its
# systemd and Docker replacements, the control plane's requests, and venv for the pinned uv.
EVALUATOR_PACKAGES = "bubblewrap util-linux procps curl python3-requests python3-venv"
# Optional settings of upstream's Editing setup (docs/ENV.md): a0 source, release assets, Python and Node downloads.
SETUP_ARGS = {
    "AGENTSWE_A0_SOURCE": "${AGENTSWE_A0_SOURCE:-}",
    "AGENTSWE_A0_GIT_TIMEOUT": "${AGENTSWE_A0_GIT_TIMEOUT:-}",
    "AGENTSWE_GITHUB_CODELOAD": "${AGENTSWE_GITHUB_CODELOAD:-}",
    "AGENTSWE_UV_PYTHON_INSTALL_MIRROR": "${AGENTSWE_UV_PYTHON_INSTALL_MIRROR:-}",
    "AGENTSWE_RELEASE_ASSETS_URL": "${AGENTSWE_RELEASE_ASSETS_URL:-https://github.com/VectorSpaceLab/AgentSWE/releases/download/assets-v1}",
}
UV_VERSION = "0.12.3"  # upstream editing_agentloop_v1.ensure_uv
# The task brokers send the lower agent's and the Result judge's requests to the official DeepSeek API, a constant in
# their source; upstream's broker/README.md has these constants point at the role brokers, which hold the provider
# settings (AGENTSWE_RUNTIME_*, AGENTSWE_JUDGE_*). Each entry is replaced exactly once in the evaluator's copy.
DEEPSEEK_RESPONSES = "https://api.deepseek.com/v1/responses"
ROLE_PORTS = {"runtime": 18081, "judge": 18082}
PROVIDER_RETARGETS = {
    "runners/editing/control/judge_broker_runtime.py": [(f"DEFAULT_UPSTREAM = '{DEEPSEEK_RESPONSES}'", "judge")],
    "tasks/editing/deeptutor-adaptive-remediation/tree/agentloop/broker.py": [
        (f"DEFAULT_UPSTREAM='{DEEPSEEK_RESPONSES}'", "runtime")],
}
# Builder mounts of the one-stops' generated Builder task that belong to their Codex harness: its Codex home.
HARNESS_TARGETS = ("/tmp/codex-home",)
UPSTREAM_PACKAGE = "agentswe_upstream"
# The held-out phase after the freeze: every case at its upstream deadline, each with up to two Result-judge requests
# (the early-stop resample) at the judge broker's absolute deadline, plus brokers, freeze and finalizer.
JUDGE_DEADLINE_SEC = 900
JUDGE_REQUESTS_PER_CASE = 2
HIDDEN_SETUP_SEC = 1800
VERIFIER_TIMEOUT_SEC = 600.0


def upstream_runner(upstream: Path):
    """Upstream's Editing runner (agentswe/runners/editing_agentloop_v1.py), whose package shares this adapter's
    name: it is loaded as agentswe_upstream (upstream's package imports itself only relatively)."""
    if UPSTREAM_PACKAGE not in sys.modules:
        spec = importlib.util.spec_from_file_location(UPSTREAM_PACKAGE, upstream / "agentswe" / "__init__.py",
                                                      submodule_search_locations=[str(upstream / "agentswe")])
        sys.modules[UPSTREAM_PACKAGE] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[UPSTREAM_PACKAGE])
    return importlib.import_module(f"{UPSTREAM_PACKAGE}.runners.editing_agentloop_v1")


class EditingTaskWriter(TaskWriter):
    """One Harbor task per AgentSWE Editing task: upstream's formal run in the evaluator sidecar, its Builder as the
    trial's agent in main, and a verifier that reads the run's published Result."""

    def write(self) -> None:
        shutil.copytree(EDITING_TEMPLATE_DIR, self.destination, ignore=shutil.ignore_patterns("__pycache__"))
        self.runner = upstream_runner(self.upstream)
        self.key = self.runner.TASK_KEYS[self.task.task_id]
        instruction, layout = self.builder_task()
        evaluator = self.destination / "environment" / "evaluator"
        self.write_upstream(evaluator / "upstream")
        self.write_runtime(evaluator, layout)
        self.write_builder_context(layout)
        self.write_verifier()
        self.write_solution()
        self.render_editing("instruction.md", {"BUILDER_INSTRUCTION": instruction})
        self.render_editing("environment/docker-compose.yaml", {
            "BUILD_ARGS": self.yaml_mapping(BUILD_ARGS | SETUP_ARGS, 2),
            "BUILDER_ENV": self.yaml_mapping(layout["static_environment"], 6),
            "EVALUATOR_ENV": self.yaml_mapping(EVALUATION_ENV | BUILDER_ENV, 6),
            "TASK_ID": self.task.task_id,
        })
        self.render_editing("environment/evaluator/Dockerfile", {
            "BASE_STAGE": self.base_stage(),
            "HOME": HOME,
            "UPSTREAM_ROOT": UPSTREAM_ROOT,
            "UV_VERSION": UV_VERSION,
            "TASK_ID": self.task.task_id,
            "PROFILE": self.profile,
            "SETUP_ARGS": "\n".join(f"ARG {name}" for name in SETUP_ARGS),
            "HARBOR_BIN": f"{HOME}/harbor/venv-site/bin/harbor",
        })
        self.render_editing("tests/Dockerfile", {
            "BASE_STAGE": self.upstream_stage("task-base"), "HOME": HOME, "UPSTREAM_ROOT": UPSTREAM_ROOT,
            "TASK_ID": self.task.task_id})
        self.render_editing("tests/docker-compose.yaml", {"BUILD_ARGS": self.yaml_mapping(BUILD_ARGS, 8)})
        self.render_editing("task.toml", self.editing_toml_values(layout))
        for script in self.destination.rglob("*.sh"):
            script.chmod(0o755)

    def render_editing(self, relative: str, values: dict[str, str]) -> None:
        text = (EDITING_TEMPLATE_DIR / relative).read_text(encoding="utf-8")
        for key, value in values.items():
            text = text.replace("{{" + key + "}}", value)
        if "{{" in text:
            raise RuntimeError(f"unrendered placeholders in {relative}")
        (self.destination / relative).write_text(text, encoding="utf-8")

    def builder_task(self) -> tuple[str, dict]:
        """Upstream's Builder task as the task's one-stop writes it (instruction, compose, resources), and the
        layout the Builder container gets it in."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            mapping = self.runner.tokens(SimpleNamespace(home=home, get=lambda key: None))
            tree = home / "editing" / "tasks" / self.task.task_id / "tree"
            self.runner.render_tree(self.task.root / "tree", tree, mapping)
            self.runner.render_tree(self.upstream / "runners" / "editing" / "control", home / "editing" / "control",
                                    mapping)
            written = subprocess.run([sys.executable, "-I", "-S", "-B", editing_extract.__file__, str(tree), self.key,
                                      str(Path(tmp) / "run")], stdout=subprocess.PIPE, text=True, check=True)
            outputs = json.loads(written.stdout.splitlines()[-1])
            task = Path(json.loads(Path(outputs["config"]).read_text(encoding="utf-8"))["tasks"][0]["path"])
            instruction = (task / "instruction.md").read_text(encoding="utf-8")
            if tmp in instruction:
                raise RuntimeError(f"{self.task.task_id}: the Builder instruction names a run path")
            service = json.loads((task / "environment" / "docker-compose.yaml").read_text())["services"]["main"]
            resources = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))["environment"]
            mounts = [self.classify(volume, Path(outputs["socket"])) for volume in service["volumes"]]
        environment = {key: value for key, value in service.get("environment", {}).items()
                       if value not in (editing_extract.STAND_IN_TOKEN, editing_extract.STAND_IN_SESSION)}
        layout = {"instruction_sha256": hashlib.sha256(instruction.encode()).hexdigest(), "mounts": mounts,
                  "static_environment": environment,
                  "resources": {key: resources[key] for key in ("cpus", "memory_mb", "storage_mb")}}
        return instruction, layout

    @staticmethod
    def classify(volume: dict, socket: Path) -> dict:
        """Where a Builder mount goes in the Builder container: harness mounts are the Harbor agent's own business;
        the controller socket is relayed; directories and files are shared through the two Builder volumes."""
        key, target, source = mount_key(volume), volume["target"], Path(volume["source"])
        entry = {"key": key, "target": None if key == OWN_PATH else target}
        if key == OWN_PATH or target in HARNESS_TARGETS:
            return {**entry, "kind": "harness"}
        writable = not volume.get("read_only", False)
        if source == socket:
            kind = "socket"
        elif source.is_dir():
            kind = "dir"
        else:
            kind = "command" if os.access(source, os.X_OK) else "file"
        root = BUILDER_WORK if kind == "dir" and writable else BUILDER_VIEW
        return {**entry, "kind": kind, "writable": writable, "view": f"{root}/mounts{target}"}

    def write_upstream(self, destination: Path) -> None:
        """Upstream's agentswe package, Editing control plane, all ten Editing tasks (setup renders and binds every
        tree), the role broker, the profiles and images.json, with the provider retargets applied."""
        for part in UPSTREAM_PARTS:
            shutil.copytree(self.upstream.joinpath(*part), destination.joinpath(*part),
                            ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(self.upstream / "tasks" / "editing", destination / "tasks" / "editing",
                        ignore=shutil.ignore_patterns("__pycache__", "lang"), symlinks=True)
        shutil.copy2(self.upstream / "images" / "images.json", destination / "images" / "images.json")
        for relative, replacements in PROVIDER_RETARGETS.items():
            path = destination / relative
            text = path.read_text(encoding="utf-8")
            for old, role in replacements:
                if text.count(old) != 1:
                    raise RuntimeError(f"{relative}: expected one {old!r}")
                text = text.replace(old, old.replace(DEEPSEEK_RESPONSES,
                                                     f"http://127.0.0.1:{ROLE_PORTS[role]}/v1/responses"))
            path.write_text(text, encoding="utf-8")

    def write_runtime(self, context: Path, layout: dict) -> None:
        shutil.copytree(EDITING_RUNTIME, context / "agentswe_editing", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(EDITING_BIN, context / "bin")
        (context / "agentswe_editing" / "builder_layout.json").write_text(json.dumps(layout, indent=2) + "\n",
                                                                         encoding="utf-8")
        images = self.runner_images()
        (context / "agentswe_editing" / "images.json").write_text(json.dumps(images, indent=2) + "\n", encoding="utf-8")

    def runner_images(self) -> dict:
        """The images the task's evaluators `docker run`, as root filesystems of the evaluator: the Builder image
        (where upstream runs its brokers) is the evaluator's own Ubuntu 24.04 root with python3."""
        images = json.loads((self.upstream / "images" / "images.json").read_text(encoding="utf-8"))["images"]
        host_root = {"root": "/", "top": ["usr", "bin", "sbin", "lib", "lib64", "etc"], "workdir": "/workspace",
                     "cmd": ["tail", "-f", "/dev/null"]}
        return {images["builder-codex"]["tag"]: host_root}

    def write_builder_context(self, layout: dict) -> None:
        context = self.destination / "environment"
        commands = context / "builder-commands"
        commands.mkdir()
        lines = []
        for mount in layout["mounts"]:
            if mount["kind"] == "harness":
                continue
            target = Path(mount["target"])
            if mount["kind"] == "command":
                (commands / target.name).write_text(
                    f'#!/bin/sh\nexec python3 /usr/local/libexec/agentswe/with_builder_env.py {mount["view"]} "$@"\n',
                    encoding="utf-8")
                (commands / target.name).chmod(0o755)
                lines.append(f"cp /tmp/builder-commands/{target.name} {target}")
            else:
                lines.append(f"mkdir -p {target.parent} && ln -sfn {mount['view']} {target}")
        self.render_editing("environment/Dockerfile", {
            "BASE_STAGE": self.upstream_stage("builder-codex"),
            "BUILDER_LAYOUT": " \\\n && ".join(lines),
            "WORKDIR": "/workspace",
        })

    def write_verifier(self) -> None:
        tests = self.destination / "tests"
        shutil.copytree(self.upstream / "agentswe", tests / "upstream" / "agentswe",
                        ignore=shutil.ignore_patterns("__pycache__"))
        task_dir = tests / "upstream" / "tasks" / "editing" / self.task.task_id
        task_dir.mkdir(parents=True)
        shutil.copy2(self.task.root / "task.json", task_dir / "task.json")
        shutil.copytree(EDITING_RUNTIME, tests / "agentswe_editing", ignore=shutil.ignore_patterns("__pycache__"))

    def write_solution(self) -> None:
        delivery = self.task.root / "tree" / "delivery"
        shutil.copytree(delivery, self.destination / "solution" / "delivery")
        self.render_editing("solution/solve.sh", {
            "DELIVERY_NOTE": "the task's reference delivery (upstream tree/delivery).",
            "DELIVERY": "mkdir -p /workspace/submission && cp /solution/delivery/* /workspace/submission/",
        })

    def base_stage(self) -> str:
        body = self.upstream_stage("task-base")
        if "ARG INSTALL_EXTRA=\n" not in body:
            raise RuntimeError("unexpected upstream task-base Dockerfile")
        tools = sorted(set(self.task.data.get("host", {}).get("host_tools", [])) - {"systemd-run", "bwrap", "git"})
        return body.replace("ARG INSTALL_EXTRA=\n", f'ARG INSTALL_EXTRA="{" ".join([EVALUATOR_PACKAGES, *tools])}"\n')

    def editing_toml_values(self, layout: dict) -> dict[str, str]:
        protocol = self.task.data["protocol"]
        cases = len(protocol["heldout_cases"])
        hidden_sec = HIDDEN_SETUP_SEC + cases * (protocol["case_timeout_sec"] + JUDGE_REQUESTS_PER_CASE * JUDGE_DEADLINE_SEC)
        resources = layout["resources"]
        return {
            "TASK_ID": self.task.task_id,
            "SHORT": self.task.data["short"],
            "TITLE": self.task.data["title"],
            "TIER": self.task.data.get("tier", ""),
            "LITE": "true" if self.task.data.get("lite") else "false",
            "AUTHORS": ", ".join(f'{{ name = "{name}" }}' for name in AUTHORS),
            "COMMIT": UPSTREAM_COMMIT,
            "PROFILE": self.profile,
            "MAX_DEV_ROUNDS": str(protocol["max_dev_rounds"]),
            "BUILDER_TIMEOUT": f"{float(BUILDER_SESSION_SEC)}",
            "HIDDEN_PHASE_TIMEOUT": f"{float(hidden_sec)}",
            "VERIFIER_TIMEOUT": f"{VERIFIER_TIMEOUT_SEC}",
            "RUNS": f"{HOME}/runs/editing",
            "BUILDER_CPUS": str(resources["cpus"]),
            "BUILDER_MEMORY_MB": str(resources["memory_mb"]),
            "BUILDER_STORAGE_MB": str(resources["storage_mb"]),
            "SUBMISSION": f"{BUILDER_WORK}/mounts/workspace/submission",
        }
