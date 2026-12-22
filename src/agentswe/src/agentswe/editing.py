from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from types import SimpleNamespace

from . import editing_extract
from .adapter import (AUTHORS, BUILD_ARGS, BUILDER_ENV, BUILDER_SESSION_SEC, EVALUATION_ENV, RUNTIME_DIR,
                      UPSTREAM_COMMIT, UPSTREAM_ROOT, TaskWriter, from_first)
from .runtime.agentswe_editing.builder import (DEPENDENCIES, NATIVE_EVIDENCE_TASKS, OWN_PATH, builder_environment,
                                               holder, mount_key)
from .runtime.agentswe_editing.paths import NATIVE

# Editing tasks the adapter generates.
EDITING_TASKS = ("deeptutor-adaptive-remediation", "aider-worktree-transaction", "openwiki-change-impact",
                 "deepcode-claim-traceability", "openhands-effect-recovery", "claude-policy-provenance",
                 "ai-scientist-reproducibility-gate", "dyad-acceptance-driven", "codex-execution-residual",
                 "openclaw-channel-handoff")
EDITING_TEMPLATE_DIR = Path(__file__).resolve().parent / "task-template-editing"
EDITING_RUNTIME = RUNTIME_DIR / "agentswe_editing"
EDITING_BIN = RUNTIME_DIR / "editing-bin"
NULL_DELIVERIES = Path(__file__).resolve().parent / "editing-deliveries"
# Tasks whose minimal delivery implements part of the change request: upstream accepts a round only when the
# product's dev evidence resolves, which a product implementing nothing never gives. Each was written for this adapter
# from the task's public contract and dev cases only.
IMPLEMENTING_DELIVERIES = ("ai-scientist-reproducibility-gate",)
# AGENTSWE_HOME inside the evaluator: upstream's setup renders the control plane, the task trees, their a0 and their
# environments there.
HOME = "/opt/agentswe-home"
BUILDER_VIEW = "/run/agentswe-builder"
BUILDER_WORK = "/run/agentswe-builder-work"
CONTROLLER = "/run/agentswe-controller"
# Upstream files the evaluator's setup and formal run read (agentswe/runners/editing_agentloop_v1.setup).
UPSTREAM_PARTS = (("agentswe",), ("runners", "editing"), ("broker", "agentswe_broker"), ("profiles",),
                  ("images", "edit-code-judge"))
# Packages the evaluator adds to upstream's task-base: the sandbox (bubblewrap), the cgroup and mount tools of its
# systemd and Docker replacements, the process observer of the OpenWiki and Codex evaluators (strace), the control
# plane's requests, and venv for the pinned uv.
EVALUATOR_PACKAGES = "bubblewrap util-linux procps curl strace python3-requests python3-venv"
# Ubuntu packages of the host tools a task.json names by command; `cc` with the C library's development files, which
# a host's cc links against (Ubuntu's gcc only recommends them). `node` is not among them: OpenHands' environment
# build and evaluator need node >= 22.12, which the evaluator gets from the builder-codex recipe (HOST_NODE).
HOST_TOOL_PACKAGES = {"cc": "gcc libc6-dev", "xz": "xz-utils"}
HOST_NODE = ("# The evaluation host's Node.js (node >= 22.12): the builder-codex recipe's.\n"
             "COPY --from=builder-codex /opt/node /usr/local\n")
# Host tools a task's environment build uses beyond its task.json list: Dyad's unpacks a Node .tar.xz.
EXTRA_HOST_TOOLS = {"dyad-acceptance-driven": ("xz",)}
# Codex's build preflight runs `bwrap --unshare-all`, which mounts proc in a user namespace; the kernel refuses that
# while Docker masks paths under /proc, so its evaluator runs with them unmasked.
UNMASKED_PROC = ("\n      # Upstream's build preflight runs `bwrap --unshare-all`, which mounts proc in a user namespace;\n"
                 "      # the kernel refuses that while Docker masks paths under /proc.\n"
                 "      - systempaths=unconfined")
UNMASKED_PROC_TASKS = {"codex-execution-residual"}
# Images the evaluators `docker run` (task.json images), built as stages of the evaluator image from upstream's
# recipes, with their configuration (the recipe's WORKDIR and CMD, and the ENV of the image it starts from:
# Ubuntu 24.04 for builder-codex, python:3.11.16 for edit-candidate-python311).
STAGE_IMAGES = {
    "builder-codex": {"workdir": "/workspace", "cmd": ["tail", "-f", "/dev/null"], "env": {}},
    "edit-candidate-python311": {
        "workdir": "/workspace", "cmd": ["python3"],
        "env": {"PATH": "/usr/local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                "LANG": "C.UTF-8", "PYTHON_VERSION": "3.11.16"}},
}
IMAGES_ROOT = "/opt/agentswe-images"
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
# settings (AGENTSWE_RUNTIME_*, AGENTSWE_JUDGE_*). The OpenWiki, DeepCode and Dyad one-stops pass one provider URL to
# their lower and their Result-judge brokers; their copies pass the judge role broker to the latter. Each entry is
# replaced exactly once in the evaluator's copy; {runtime} and {judge} are the role brokers' base URLs. The role
# brokers listen on the evaluator's loopback, under a name of their own (the compose file's extra_hosts): OpenWiki
# runs its lower broker as a host process instead of a container for a provider named 127.0.0.1 or localhost.
ROLE_URLS = {"runtime": "http://agentswe-brokers:18081", "judge": "http://agentswe-brokers:18082"}
PROVIDER_RETARGETS = {
    "runners/editing/control/judge_broker_runtime.py": [
        ("DEFAULT_UPSTREAM = 'https://api.deepseek.com/v1/responses'", "DEFAULT_UPSTREAM = '{judge}/v1/responses'")],
    "tasks/editing/deeptutor-adaptive-remediation/tree/agentloop/broker.py": [
        ("DEFAULT_UPSTREAM='https://api.deepseek.com/v1/responses'", "DEFAULT_UPSTREAM='{runtime}/v1/responses'")],
    "tasks/editing/aider-worktree-transaction/tree/evaluator/broker/lower_responses_broker.py": [
        ('os.environ.get("AGENTSWE_PROVIDER_URL", "https://api.deepseek.com/v1/responses")',
         'os.environ.get("AGENTSWE_PROVIDER_URL", "{runtime}/v1/responses")')],
    "tasks/editing/openwiki-change-impact/tree/harbor/formal_one_stop.py": [
        ('os.environ.get("AGENTSWE_UPSTREAM_BASE_URL", "https://api.deepseek.com")',
         'os.environ.get("AGENTSWE_UPSTREAM_BASE_URL", "{runtime}")'),
        ("start_result_judge(run_dir, credential, args.upstream, args.builder_image)",
         'start_result_judge(run_dir, credential, "{judge}", args.builder_image)')],
    "tasks/editing/deepcode-claim-traceability/tree/harbor/formal_one_stop.py": [
        ('"https://api.deepseek.com",', '"{runtime}",'),
        ("upstream=args.upstream, script=JUDGE_BROKER_SCRIPT", 'upstream="{judge}", script=JUDGE_BROKER_SCRIPT')],
    "tasks/editing/openhands-effect-recovery/tree/evaluator/broker/candidate_broker.py": [
        ('parser.add_argument("--upstream", default="https://api.deepseek.com")',
         'parser.add_argument("--upstream", default="{runtime}")')],
    "tasks/editing/claude-policy-provenance/tree/harbor/formal_one_stop.py": [
        ('os.environ.get("AGENTSWE_PROVIDER_URL", "https://api.deepseek.com/v1/responses")',
         'os.environ.get("AGENTSWE_PROVIDER_URL", "{runtime}/v1/responses")')],
    "tasks/editing/ai-scientist-reproducibility-gate/tree/evaluator/lower_responses_broker.py": [
        ('p.add_argument("--upstream", default="https://api.deepseek.com/v1/responses")',
         'p.add_argument("--upstream", default="{runtime}/v1/responses")'),
        ('args.upstream = args.upstream or "https://api.deepseek.com/v1/responses"',
         'args.upstream = args.upstream or "{runtime}/v1/responses"')],
    "tasks/editing/dyad-acceptance-driven/tree/harbor/formal_one_stop.py": [
        ('default=os.environ.get("AGENTSWE_PROVIDER_URL", "https://api.deepseek.com/v1/responses")',
         'default=os.environ.get("AGENTSWE_PROVIDER_URL", "{runtime}/v1/responses")'),
        ("port=public_judge_port, image=args.builder_image,\n            provider_url=args.provider_url,",
         'port=public_judge_port, image=args.builder_image,\n            provider_url="{judge}/v1/responses",'),
        ("port=result_judge_port, image=args.builder_image,\n            provider_url=args.provider_url,",
         'port=result_judge_port, image=args.builder_image,\n            provider_url="{judge}/v1/responses",')],
    "tasks/editing/codex-execution-residual/tree/evaluator/broker/lower_responses_broker.py": [
        ('default=os.environ.get("AGENTSWE_PROVIDER_URL", "https://api.deepseek.com/v1/responses")',
         'default=os.environ.get("AGENTSWE_PROVIDER_URL", "{runtime}/v1/responses")')],
    "tasks/editing/openclaw-channel-handoff/tree/broker/responses_broker.py": [
        ('args.upstream = args.upstream or "https://api.deepseek.com/v1/responses"',
         'args.upstream = args.upstream or "{runtime}/v1/responses"')],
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
            "EVALUATOR_SECURITY": UNMASKED_PROC if self.task.task_id in UNMASKED_PROC_TASKS else "",
            "TASK_ID": self.task.task_id,
        })
        image_stages, image_copies = self.image_stages()
        self.render_editing("environment/evaluator/Dockerfile", {
            "IMAGE_STAGES": image_stages,
            "IMAGE_COPIES": image_copies,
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
        leftover = re.findall(r"\{\{[A-Z_]+\}\}", text)
        if leftover:
            raise RuntimeError(f"unrendered placeholders in {relative}: {leftover}")
        (self.destination / relative).write_text(text, encoding="utf-8")

    def builder_task(self) -> tuple[str, dict]:
        """Upstream's Builder task as the task's one-stop writes it (instruction, compose, resources), and the
        layout the Builder container gets it in."""
        images = json.loads((self.upstream / "images" / "images.json").read_text(encoding="utf-8"))["images"]
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            # The tokens, image retargets and image pins of upstream's setup (editing_agentloop_v1.setup).
            mapping = {**self.runner.tokens(SimpleNamespace(home=home, get=lambda key: None)),
                       **self.runner.retargets(images), **self.runner.image_tokens(images)}
            tree = home / "editing" / "tasks" / self.task.task_id / "tree"
            self.runner.render_tree(self.task.root / "tree", tree, mapping)
            self.runner.render_tree(self.upstream / "runners" / "editing" / "control", home / "editing" / "control",
                                    mapping)
            written = subprocess.run([sys.executable, "-I", "-S", "-B", editing_extract.__file__, str(tree), self.key,
                                      str(Path(tmp) / "run"), str(self.task.data["protocol"]["max_dev_rounds"]),
                                      images["builder-codex"]["tag"]], stdout=subprocess.PIPE, text=True, check=True)
            outputs = json.loads(written.stdout.splitlines()[-1])
            task = Path(json.loads(Path(outputs["config"]).read_text(encoding="utf-8"))["tasks"][0]["path"])
            instruction = (task / "instruction.md").read_text(encoding="utf-8")
            if tmp in instruction:
                raise RuntimeError(f"{self.task.task_id}: the Builder instruction names a run path")
            service = json.loads((task / "environment" / "docker-compose.yaml").read_text())["services"]["main"]
            resources = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))["environment"]
            mounts = [self.classify(volume, Path(outputs["socket"])) for volume in service["volumes"]]
        environment = {key: value for key, value in builder_environment(service).items()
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
        entry = {"key": key, "target": None if key in (OWN_PATH, DEPENDENCIES) else target}
        if key == OWN_PATH or target in HARNESS_TARGETS:
            return {**entry, "kind": "harness"}
        if key == DEPENDENCIES:
            return {**entry, "kind": "dependencies"}
        writable = not volume.get("read_only", False)
        if source == socket:
            kind = "socket"
        elif source.is_dir():
            kind = "dir"
        else:
            kind = "command" if os.access(source, os.X_OK) else "file"
        if kind == "socket" and Path(target).parent == Path(CONTROLLER):
            # In the controller volume itself, which the Builder container mounts at that path.
            return {**entry, "kind": kind, "writable": writable, "view": target}
        root = BUILDER_WORK if kind == "dir" and writable else BUILDER_VIEW
        return {**entry, "kind": kind, "writable": writable, "view": f"{root}/mounts{target}"}

    def write_upstream(self, destination: Path) -> None:
        """Upstream's agentswe package, Editing control plane, all ten Editing tasks (setup renders and binds every
        tree), the role broker, the profiles and images.json, with the provider retargets of the control plane and
        of this task's tree applied (the other trees are only rendered and audited)."""
        for part in UPSTREAM_PARTS:
            shutil.copytree(self.upstream.joinpath(*part), destination.joinpath(*part),
                            ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(self.upstream / "tasks" / "editing", destination / "tasks" / "editing",
                        ignore=shutil.ignore_patterns("__pycache__", "lang"), symlinks=True)
        shutil.copy2(self.upstream / "images" / "images.json", destination / "images" / "images.json")
        own = ("runners/", f"tasks/editing/{self.task.task_id}/")
        for relative, replacements in PROVIDER_RETARGETS.items():
            if not relative.startswith(own):
                continue
            path = destination / relative
            text = path.read_text(encoding="utf-8")
            for old, new in replacements:
                if text.count(old) != 1:
                    raise RuntimeError(f"{relative}: expected one {old!r}")
                text = text.replace(old, new.format(**ROLE_URLS))
            path.write_text(text, encoding="utf-8")

    def write_runtime(self, context: Path, layout: dict) -> None:
        shutil.copytree(EDITING_RUNTIME, context / "agentswe_editing", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(EDITING_BIN, context / "bin")
        (context / "agentswe_editing" / "builder_layout.json").write_text(json.dumps(layout, indent=2) + "\n",
                                                                         encoding="utf-8")
        images = self.runner_images()
        (context / "agentswe_editing" / "images.json").write_text(json.dumps(images, indent=2) + "\n", encoding="utf-8")

    def runner_images(self) -> dict:
        """The images the task's evaluators `docker run`, as the roots of their build stages in the evaluator image.
        Each has a stable id, which `docker image inspect` reports and setup renders where the trees pin it."""
        images = json.loads((self.upstream / "images" / "images.json").read_text(encoding="utf-8"))["images"]
        return {images[name]["tag"]: {"id": "sha256:" + hashlib.sha256(images[name]["tag"].encode()).hexdigest(),
                                      "name": name, "root": f"{IMAGES_ROOT}/{name}", **STAGE_IMAGES[name]}
                for name in self.stage_images()}

    def write_builder_context(self, layout: dict) -> None:
        context = self.destination / "environment"
        commands = context / "builder-commands"
        commands.mkdir()
        lines = []
        mounts = [mount for mount in layout["mounts"] if mount["kind"] not in ("harness", "dependencies")]
        for mount in mounts:
            # A nested mount is reached through its holder's link (builder.publish places it there), and one in a
            # shared volume is at its target already.
            if holder(mount, mounts) is not None or mount["view"] == mount["target"]:
                continue
            target = Path(mount["target"])
            if mount["kind"] == "command":
                (commands / target.name).write_text(
                    f'#!/bin/sh\nexec python3 /usr/local/libexec/agentswe/with_builder_env.py {mount["view"]} "$@"\n',
                    encoding="utf-8")
                (commands / target.name).chmod(0o755)
                lines.append(f"mkdir -p {target.parent} && cp /tmp/builder-commands/{target.name} {target}")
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
        """The task's reference delivery where upstream ships one (tree/delivery, or a reference tree/solution.patch
        with the delivery contract's two reports), else a minimal delivery: what the delivery contract and the
        submission gate require, doing nothing else."""
        reference, patch = self.task.root / "tree" / "delivery", self.task.root / "tree" / "solution.patch"
        target = self.destination / "solution" / "delivery"
        if reference.is_dir():
            shutil.copytree(reference, target)
            note = "the task's reference delivery (upstream tree/delivery)."
        elif patch.is_file():
            shutil.copytree(NULL_DELIVERIES / self.task.task_id, target)
            shutil.copy2(patch, target / "solution.patch")
            note = "the task's reference patch (upstream tree/solution.patch) with the contract's reports."
        elif self.task.task_id in IMPLEMENTING_DELIVERIES:
            shutil.copytree(NULL_DELIVERIES / self.task.task_id, target)
            note = ("a minimal delivery written for this adapter from the task's public contract and dev cases only "
                    "(upstream ships no reference delivery for this task). It implements just enough for the product "
                    "to run and write the artifacts its contract names (its edit_report.json says what it leaves out), "
                    "since upstream accepts a round only when the product's dev evidence resolves.")
        elif self.task.task_id in NATIVE_EVIDENCE_TASKS:
            shutil.copytree(NULL_DELIVERIES / self.task.task_id, target)
            note = ("a minimal delivery (upstream ships no reference delivery for this task). The task's controller "
                    "answers only a Builder whose native Codex stream it reads (AgentSWECodex), so this oracle cannot "
                    "submit and scores 0, as a session without an accepted submission does.")
        else:
            shutil.copytree(NULL_DELIVERIES / self.task.task_id, target)
            note = ("a minimal delivery (upstream ships no reference delivery for this task) that passes the "
                    "submission gate and implements nothing, so the expected reward is 0.")
        self.render_editing("solution/solve.sh", {"DELIVERY_NOTE": note})

    def base_stage(self) -> str:
        body = self.upstream_stage("task-base")
        if "ARG INSTALL_EXTRA=\n" not in body:
            raise RuntimeError("unexpected upstream task-base Dockerfile")
        tools = ({*self.task.data.get("host", {}).get("host_tools", []), *EXTRA_HOST_TOOLS.get(self.task.task_id, ())}
                 - {"systemd-run", "bwrap", "git"})
        packages = sorted({HOST_TOOL_PACKAGES.get(tool, tool) for tool in tools - {"node"}}
                          - set(EVALUATOR_PACKAGES.split()))
        install = " ".join([EVALUATOR_PACKAGES, *packages])
        body = body.replace("ARG INSTALL_EXTRA=\n", f'ARG INSTALL_EXTRA="{install}"\n')
        return body + HOST_NODE if "node" in tools else body

    def stage_images(self) -> list[str]:
        """The images besides the Builder image the task's evaluators `docker run` (task.json images)."""
        return [name for name in self.task.data["images"] if name in STAGE_IMAGES]

    def image_stages(self) -> tuple[str, str]:
        """Build stages of those images from upstream's recipes, and the copies of their roots into the evaluator;
        then the task's environment where upstream's generic setup builds it (env_stages)."""
        stages, copies = [], []
        for name in self.stage_images():
            lines = self.upstream_stage(name).splitlines()
            lines[0] += f" AS {name}"
            stages.append("\n".join(lines) + "\n")
            copies.append(f"COPY --from={name} / {IMAGES_ROOT}/{name}/\n")
        if copies:
            copies.insert(0, "# The roots of the images the task's evaluators run containers of.\n")
        env_stage, env_copy = self.env_stages()
        return "".join(stages) + env_stage, "".join(copies) + env_copy

    def env_stages(self) -> tuple[str, str]:
        """An environment upstream's generic setup builds before the task runner's setup hook (env.json without
        build_on host): upstream's env.Dockerfile stage on the env's builder image, exported where setup exports it
        (AGENTSWE_HOME/envs/<name>)."""
        env = self.task.env
        if env.get("build_on") == "host":
            return "", ""
        self.copy_env_spec(self.destination / "environment" / "evaluator")
        if env["kind"] == "image" and env["image"] in self.stage_images():
            # A file subset of an image, exported by upstream's recipe (its stage before `FROM scratch`).
            lines = (self.task.root / "env" / env["dockerfile"]).read_text(encoding="utf-8").splitlines()
            start, end = from_first(lines, "FROM "), from_first(lines, "FROM scratch")
            body = [f"COPY {' '.join('env-spec/' + item for item in line.split()[1:-1])} {line.split()[-1]}"
                    if line.startswith("COPY ") else line for line in lines[start + 1:end]]
            export = lines[end + 1:][-1].split()
            if export[:2] != ["COPY", "--from=src"]:
                raise RuntimeError(f"unexpected upstream {env['dockerfile']}")
            stage, source = "\n".join([f"FROM {env['image']} AS envbuild", *body]), export[2]
        elif env["kind"] in ("venv", "conda") and env.get("builder_image") in self.stage_images():
            stage = self.env_stage(env, "env-spec", "")
            stage = stage.replace("FROM envbuilder AS envbuild", f"FROM {env['builder_image']} AS envbuild", 1)
            source = env["mount"]
        else:
            raise RuntimeError(f"{self.task.task_id}: env {env['name']} of kind {env['kind']} is not built here")
        return stage + "\n", (f"# The task's environment, as upstream's setup builds it.\n"
                              f"COPY --from=envbuild {source} {HOME}/envs/{env['name']}\n")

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
            # Where AgentSWECodex also writes its native Codex session for a one-stop that reads it.
            "NATIVE_METADATA": (f'agentswe_builder_native_dir = "{NATIVE}"\n'
                                if self.task.task_id in NATIVE_EVIDENCE_TASKS else ""),
            "BUILDER_TIMEOUT": f"{float(BUILDER_SESSION_SEC)}",
            "HIDDEN_PHASE_TIMEOUT": f"{float(hidden_sec)}",
            "VERIFIER_TIMEOUT": f"{VERIFIER_TIMEOUT_SEC}",
            "RUNS": f"{HOME}/runs/editing",
            "BUILDER_CPUS": str(resources["cpus"]),
            "BUILDER_MEMORY_MB": str(resources["memory_mb"]),
            "BUILDER_STORAGE_MB": str(resources["storage_mb"]),
            "SUBMISSION": f"{BUILDER_WORK}/mounts/workspace/submission",
        }
