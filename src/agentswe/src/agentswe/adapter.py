from __future__ import annotations

import importlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

UPSTREAM_REPO = "https://github.com/VectorSpaceLab/AgentSWE.git"
UPSTREAM_COMMIT = "6643c7398b2d7dd58b32b6a3a829e564ab68a23f"
DEFAULT_PROFILE = "lite-v1.1"
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "harbor-agentswe"
TEMPLATE_DIR = Path(__file__).resolve().parent / "task-template"
RUNTIME_DIR = Path(__file__).resolve().parent / "runtime"
UPSTREAM_ROOT = "/opt/agentswe-upstream"
DEPS_ROOT = "/opt/agentswe-deps"

# Creation tasks the adapter generates. The README gives the reason for each excluded task.
SUPPORTED_TASKS = (
    "repository-bug-repair",
    "database-analytics",
    "scientific-pdf-translation",
    "evidence-grounded-document-qa",
    "schema-guided-web-extraction",
    "formal-theorem-proving",
    "authorized-vulnerability-validation",
    "web-research-report",
    "document-to-editable-pptx",
    "desktop-gui-automation",
)
# Optimization tasks the adapter generates (optimization.py).
OPTIMIZATION_TASKS = ("tau3-retail", "pinchbench-openclaw", "browsecomp", "osworld", "terminalbench")
# Tasks outside the dataset (reasons in the README's task coverage): generated only when --task-ids names them.
EXCLUDED_TASKS = ("openhands-effect-recovery", "codex-execution-residual", "openclaw-channel-handoff", "osworld",
                  "terminalbench")
# The parity subset. repository-bug-repair and authorized-vulnerability-validation sandbox per-case code with Landlock,
# which needs Linux 5.13+ on the Docker host.
PARITY_TASKS = ("database-analytics", "scientific-pdf-translation", "formal-theorem-proving",
                "schema-guided-web-extraction", "web-research-report")
AUTHORS = ("Jiahao Wang", "Hongjin Qian", "Yuyang Hu", "Jiajun Zhang", "Zheng Liu")
TRUSTED_BROWSER_FILES = ("runtime-dependencies.manifest.json", "fonts.manifest.json", "assemble.py")
EVALUATOR_PACKAGES = "curl strace nftables"
# Unpacking the Builder environment and the environment digests before the held-out cases.
VERIFIER_SETUP_SEC = 1800
# Builder session: 2 h, the longest agent budget of 78 of the 80 Harbor Index v1 tasks (leaderboard runs keep each
# task's timeout). Upstream's formal session is 8 h (task.json builder_session_sec): --agent-timeout-multiplier 4.
BUILDER_SESSION_SEC = 7200
# Memory the evaluator and the verifier keep for upstream's broker stack and phase driver next to their per-case slot.
BROKER_STACK_MB = 1024

# Optional mirrors and proxy for image builds (upstream's image build args); unset, the public sources are used.
BUILD_ARGS = {
    "DOCKER_REGISTRY": "${AGENTSWE_DOCKER_REGISTRY:-docker.io}",
    "APT_MIRROR": "${AGENTSWE_APT_MIRROR:-}",
    "CONDA_FORGE_URL": "${AGENTSWE_CONDA_CHANNEL:-https://conda.anaconda.org/conda-forge}",
    "PIP_INDEX_URL": "${AGENTSWE_PIP_INDEX_URL:-https://pypi.org/simple}",
    "NODE_DIST_URL": "${AGENTSWE_NODE_DIST_URL:-https://nodejs.org/dist}",
    "NPM_REGISTRY": "${AGENTSWE_NPM_REGISTRY:-https://registry.npmjs.org}",
    "PLAYWRIGHT_DOWNLOAD_HOST": "${AGENTSWE_PLAYWRIGHT_DOWNLOAD_HOST:-}",
    "UBUNTU_ARCHIVE_URL": "${AGENTSWE_UBUNTU_MIRROR:-http://archive.ubuntu.com/ubuntu}",
    "CFT_BASE_URL": "${AGENTSWE_CFT_BASE_URL:-https://storage.googleapis.com/chrome-for-testing-public}",
    "http_proxy": "${AGENTSWE_BUILD_PROXY:-}",
    "https_proxy": "${AGENTSWE_BUILD_PROXY:-}",
}
# Origins of pinned downloads that have a mirror build arg (sha256-checked either way).
DOWNLOAD_MIRRORS = {
    "http://archive.ubuntu.com/ubuntu": "UBUNTU_ARCHIVE_URL",
    "https://conda.anaconda.org/conda-forge": "CONDA_FORGE_URL",
}
# Runtime model and Result judge of the evaluation (profile lite-v1.1 defaults); None marks a required value.
EVALUATION_ENV = {
    "AGENTSWE_RUNTIME_BASE_URL": "https://api.deepseek.com/v1",
    "AGENTSWE_RUNTIME_API_KEY": None,
    "AGENTSWE_RUNTIME_MODEL": "deepseek-flash",
    "AGENTSWE_RUNTIME_EFFORT": "high",
    "AGENTSWE_RUNTIME_MODEL_ALIASES": "deepseek-flash",
    "AGENTSWE_JUDGE_BASE_URL": "https://api.deepseek.com/v1",
    "AGENTSWE_JUDGE_API_KEY": None,
    "AGENTSWE_JUDGE_MODEL": "deepseek-flash",
    "AGENTSWE_JUDGE_EFFORT": "max",
}
# The Builder's model, reached only through the builder role broker in the evaluator.
BUILDER_ENV = {
    "AGENTSWE_BUILDER_BASE_URL": None,
    "AGENTSWE_BUILDER_API_KEY": None,
    "AGENTSWE_BUILDER_MODEL": None,
    "AGENTSWE_BUILDER_EFFORT": "xhigh",
}
# The search API of tasks with the search service (a Serper-compatible API), reached only through the search broker.
SEARCH_ENV = {
    "AGENTSWE_SEARCH_BASE_URL": "https://google.serper.dev",
    "AGENTSWE_SEARCH_API_KEY": None,
}
# Upstream's per-run search front answers to this name; in the evaluator images it is a loopback service (trial.py).
SEARCH_HOST = "search.example.com"
# Upstream's GUI evaluator passes random URL-safe tokens to its fixture and browser as separate arguments, and
# argparse rejects one that starts with "-" (one case in 32), which ends the case as an infrastructure error. As
# --option=value every token parses. (task, file, upstream text, replacement)
UPSTREAM_FIXES = (
    ("desktop-gui-automation", "adapter/task-template/environment/gui_sidecar.py",
     '"--evaluator-token", evaluator_token, "--browser-session", browser_session,',
     'f"--evaluator-token={evaluator_token}", f"--browser-session={browser_session}",'),
    ("desktop-gui-automation", "adapter/task-template/environment/gui_sidecar.py",
     '"--evidence", str(evidence / "browser"), "--browser-session", browser_session,',
     '"--evidence", str(evidence / "browser"), f"--browser-session={browser_session}",'),
    ("desktop-gui-automation", "benchmark/evaluator/harness/run_case.py",
     '"--evidence", str(evidence / "browser"),\n            "--browser-session", browser_session,',
     '"--evidence", str(evidence / "browser"),\n            f"--browser-session={browser_session}",'),
    ("desktop-gui-automation", "benchmark/evaluator/harness/run_case.py",
     '"--evaluator-token",\n            token,\n            "--browser-session",\n            browser_session,',
     'f"--evaluator-token={token}",\n            f"--browser-session={browser_session}",'),
)
# Candidate services that upstream runs in containers of their own run in slot containers (runtime slot.py), by kind
# with the names they are called by: the GUI Candidate, and its trusted GUI service with the model relay.
SLOT_TASKS = {"desktop-gui-automation": {"candidate": (), "gui": ("gui-control", "model-relay")}}


@dataclass(frozen=True)
class UpstreamTask:
    root: Path
    data: dict
    env: dict
    env_dir: Path

    @property
    def task_id(self) -> str:
        return self.data["id"]

    @property
    def family(self) -> str:
        return self.data["family"]

    @property
    def env_prefix(self) -> str:
        """Where upstream's env.Dockerfile builds the environment, and so where its scripts point."""
        return self.env["mount"]


def ensure_upstream(upstream_dir: Path | None, cache_dir: Path) -> Path:
    """Return an AgentSWE checkout at UPSTREAM_COMMIT, cloning it once if needed."""
    if upstream_dir is not None:
        head = subprocess.run(["git", "-C", str(upstream_dir), "rev-parse", "HEAD"],
                              check=True, capture_output=True, text=True).stdout.strip()
        if head != UPSTREAM_COMMIT:
            raise SystemExit(f"{upstream_dir} is at {head}; the adapter is pinned to {UPSTREAM_COMMIT}")
        return upstream_dir
    checkout = cache_dir / f"AgentSWE-{UPSTREAM_COMMIT[:12]}"
    if not (checkout / ".git").is_dir():
        checkout.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--filter=blob:none", UPSTREAM_REPO, str(checkout)], check=True)
    subprocess.run(["git", "-C", str(checkout), "checkout", "--quiet", UPSTREAM_COMMIT], check=True)
    return checkout


def env_spec_dir(upstream: Path, name: str) -> Path:
    """The directory of the environment spec named `name`, found as upstream's setup finds it (Setup.find_env_spec):
    the Optimization tasks share one spec."""
    for path in sorted(upstream.glob("tasks/*/*/env/env.json")):
        meta = json.loads(path.read_text(encoding="utf-8"))
        if name == meta.get("name") or name in meta.get("aliases", []):
            return path.parent
    raise SystemExit(f"no environment spec named {name!r} under tasks/*/*/env")


def copy_overlaid(task: UpstreamTask, sub: str, profile: str, destination: Path, ignore=None) -> None:
    """tasks/<family>/<id>/<sub> as the profile sees it (agentswe/profiles.py: overlay files replace base files)."""
    shutil.copytree(task.root / sub, destination, symlinks=True, ignore=ignore)
    overlay = task.root / "profiles" / profile / sub
    if overlay.is_dir():
        shutil.copytree(overlay, destination, symlinks=True, dirs_exist_ok=True)


def from_first(lines: list[str], prefix: str) -> int:
    return next(index for index, line in enumerate(lines) if line.startswith(prefix))


class AgentSWEAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        profile: str = DEFAULT_PROFILE,
        upstream_dir: Path | None = None,
        cache_dir: Path = DEFAULT_CACHE_DIR,
        **kwargs,
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.profile = profile
        self.upstream_dir = upstream_dir
        self.cache_dir = cache_dir

    def select_tasks(self, upstream: Path) -> list[UpstreamTask]:
        from .editing import EDITING_TASKS
        tasks = []
        paths = [path for family in ("creation", "editing", "optimization")
                 for path in sorted((upstream / "tasks" / family).glob("*/task.json"))]
        for path in paths:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["id"] not in SUPPORTED_TASKS + EDITING_TASKS + OPTIMIZATION_TASKS:
                continue
            if self.split == "lite" and not data.get("lite"):
                continue
            if self.split == "parity" and data["id"] not in PARITY_TASKS:
                continue
            named = bool(self.task_ids) and (data["id"] in self.task_ids or data["short"] in self.task_ids)
            if not named and (self.task_ids or data["id"] in EXCLUDED_TASKS):
                continue
            env_dir = env_spec_dir(upstream, data["envs"][0])
            env = json.loads((env_dir / "env.json").read_text(encoding="utf-8"))
            tasks.append(UpstreamTask(path.parent, data, env, env_dir))
        return tasks[: self.limit] if self.limit else tasks

    def run(self) -> None:
        from .editing import EditingTaskWriter
        from .optimization_native import optimization_writer

        upstream = ensure_upstream(self.upstream_dir, self.cache_dir)
        tasks = self.select_tasks(upstream)
        if not tasks:
            raise SystemExit("no AgentSWE tasks selected")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for task in tasks:
            destination = self.output_dir / task.task_id
            if destination.exists():
                if not self.overwrite:
                    print(f"skip {task.task_id}: exists (use --overwrite)")
                    continue
                shutil.rmtree(destination)
            if task.family == "editing":
                writer = EditingTaskWriter
            elif task.family == "optimization":
                writer = optimization_writer(task)
            else:
                writer = TaskWriter
            writer(upstream, task, self.profile, destination).write()
            print(f"wrote {destination}")


class TaskWriter:
    template_dir = TEMPLATE_DIR

    def __init__(self, upstream: Path, task: UpstreamTask, profile: str, destination: Path) -> None:
        self.upstream = upstream
        self.task = task
        self.profile = profile
        self.destination = destination

    def write(self) -> None:
        shutil.copytree(self.template_dir, self.destination, ignore=shutil.ignore_patterns("__pycache__"))
        one_stop, runtime_contract = self.import_upstream()
        env_stages = self.env_build_stages()
        evaluator = self.destination / "environment" / "evaluator"
        self.write_evaluator_context(evaluator, env_stages, hidden=False)
        self.write_evaluator_context(self.destination / "tests", env_stages, hidden=True)
        staged = evaluator / "upstream" / "tasks" / self.task.family / self.task.task_id
        self.write_builder_context(one_stop, runtime_contract, staged, env_stages)
        cpus, memory_mb = self.case_resources(one_stop)
        self.render("environment/docker-compose.yaml", {
            "BUILD_ARGS": self.yaml_mapping(BUILD_ARGS, 2),
            "ENV_PREFIX": self.task.env_prefix,
            "EVALUATOR_OPTIONS": self.evaluator_options(),
            "EVALUATOR_ENV": self.yaml_mapping(EVALUATION_ENV | BUILDER_ENV | self.search_env(), 6),
            "CASE_CPUS": str(cpus),
            "CASE_MEMORY": f"{memory_mb}m",
            "EVALUATOR_MEMORY": f"{memory_mb + BROKER_STACK_MB}m",
            **self.slots({"evaluator": "evaluator", "worker": "evaluator-worker"},
                         "      context: ./evaluator\n      args: *build-args",
                         ("agentswe-state:/var/agentswe", "agentswe-env:/var/agentswe/builder-env:ro")),
        })
        slots = self.slots({"verifier": "main"}, "      context: .\n      args:\n" + self.yaml_mapping(BUILD_ARGS, 8),
                           ("agentswe-state:/var/agentswe",))
        if slots["SLOT_SERVICES"]:
            # The verifier's state lives in a volume that its slot containers share.
            slots["SLOT_SERVICES"] = "\n    volumes:\n      - agentswe-state:/var/agentswe" + slots["SLOT_SERVICES"]
            slots["SLOT_NETWORKS"] += "\n\nvolumes:\n  agentswe-state:"
        self.render("tests/docker-compose.yaml", {
            "BUILD_ARGS": self.yaml_mapping(BUILD_ARGS, 8),
            "EVALUATOR_OPTIONS": self.evaluator_options(),
            **slots,
        })
        self.render("task.toml", self.toml_values(one_stop))
        # Upstream's Builder prompt, unchanged.
        self.render("instruction.md", {
            "BUILDER_INSTRUCTION": one_stop.builder_instruction(int(self.task.data["protocol"]["max_dev_rounds"])),
        })
        for script in self.destination.rglob("*.sh"):
            script.chmod(0o755)

    def import_upstream(self):
        """The task's one_stop.py (with its adapter.py) and runners/creation/runtime_contract.py."""
        for name in ("one_stop", "adapter", "runtime_contract"):
            sys.modules.pop(name, None)
        paths = [str(self.task.root / "adapter"), str(self.upstream / "runners" / "creation")]
        sys.path[:0] = paths
        try:
            return importlib.import_module("one_stop"), importlib.import_module("runtime_contract")
        finally:
            for path in paths:
                sys.path.remove(path)

    def render(self, relative: str, values: dict[str, str]) -> None:
        text = (self.template_dir / relative).read_text(encoding="utf-8")
        for key, value in values.items():
            text = text.replace("{{" + key + "}}", value)
        leftover = re.findall(r"\{\{[A-Z_]+\}\}", text)
        if leftover:
            raise RuntimeError(f"unrendered placeholders in {relative}: {leftover}")
        (self.destination / relative).write_text(text, encoding="utf-8")

    @staticmethod
    def yaml_mapping(values: dict[str, str | None], indent: int) -> str:
        """Compose entries that read each value from the environment of `harbor run`, with its default."""
        return "\n".join(
            " " * indent + f"{key}: " + (value if value is not None and value.startswith("${")
                                         else "${" + f"{key}:-{value or ''}" + "}")
            for key, value in values.items()
        )

    def toml_values(self, one_stop) -> dict[str, str]:
        protocol = self.task.data["protocol"]
        adapter = one_stop.adapter
        case = protocol["heldout_cases"][0]
        candidate = tomllib.loads(adapter.candidate_task_toml(case))
        evaluation = tomllib.loads(adapter.eval_task_toml(case))
        # Every held-out case, one at a time, at upstream's per-job limits (including the Eval retries of tasks
        # that have them), after unpacking the Builder environment.
        candidate_sec = candidate["agent"]["timeout_sec"] + candidate["verifier"]["timeout_sec"]
        eval_sec = (evaluation["agent"]["timeout_sec"] + evaluation["verifier"]["timeout_sec"]) * (
            1 + getattr(adapter, "DEFAULT_EVAL_INFRASTRUCTURE_RETRIES", 0))
        verifier_timeout = VERIFIER_SETUP_SEC + len(protocol["heldout_cases"]) * (candidate_sec + eval_sec)
        cpus, memory_mb = self.case_resources(one_stop)
        return {
            "CASE_CPUS": str(cpus),
            "VERIFIER_MEMORY_MB": str(memory_mb + BROKER_STACK_MB),
            "TASK_ID": self.task.task_id,
            "SHORT": self.task.data["short"],
            "TITLE": self.task.data["title"],
            "FAMILY": self.task.family,
            "TIER": self.task.data.get("tier", ""),
            "LITE": "true" if self.task.data.get("lite") else "false",
            "AUTHORS": ", ".join(f'{{ name = "{name}" }}' for name in AUTHORS),
            "COMMIT": UPSTREAM_COMMIT,
            "PROFILE": self.profile,
            "BUILDER_TIMEOUT": f"{float(BUILDER_SESSION_SEC)}",
            "VERIFIER_TIMEOUT": f"{float(verifier_timeout)}",
            "MAX_DEV_ROUNDS": str(protocol["max_dev_rounds"]),
            "VERIFIER_ENV": "\n".join(
                f'{key} = "${{{key}}}"' if value is None else f'{key} = "${{{key}:-{value}}}"'
                for key, value in (EVALUATION_ENV | self.search_env()).items()
            ),
        }

    def env_build_stages(self) -> str:
        """Upstream's environment build: images/env-builder/Dockerfile plus the build stage of the task's env."""
        builder = (self.upstream / "images" / "env-builder" / "Dockerfile").read_text(encoding="utf-8").splitlines()
        builder[from_first(builder, "FROM ")] += " AS envbuilder"
        return "\n".join(builder) + "\n\n" + self.env_stage(self.task.env, "env-spec", "") + "\n"

    def env_stage(self, env: dict, spec: str, suffix: str) -> str:
        """The build stage of images/env-builder/env.Dockerfile, which runs agentswe-build-env on an env spec, as stage
        envbuild<suffix>. Release assets that upstream's setup fetches on the host (env.json "downloads") are handed
        over at setup's file:///spec/downloads/<name> paths."""
        if env["mount"] != f"/opt/agentswe/benchmark/envs/{env['name']}":
            raise RuntimeError(f"{self.task.task_id}: env mount {env['mount']} is not the env.Dockerfile path")
        downloads = env.get("downloads", [])
        env_lines = (self.upstream / "images" / "env-builder" / "env.Dockerfile").read_text(encoding="utf-8").splitlines()
        stage = "\n".join(env_lines[from_first(env_lines, "FROM "):from_first(env_lines, "FROM scratch")])
        copy = f"COPY {spec} /spec" + (f"\nCOPY --from=envdownloads{suffix} /downloads /spec/downloads" if downloads else "")
        replacements = [
            ("FROM ${ENV_BUILDER} AS build", f"FROM envbuilder AS envbuild{suffix}"),
            ("ARG ENV_NAME\n", f"ARG ENV_NAME={env['name']}\n"),
            ("COPY --from=spec . /spec", copy),
        ] + [(f"ARG {item['build_arg']}=\n", f"ARG {item['build_arg']}=file:///spec/downloads/{item['name']}\n")
             for item in downloads if item.get("build_arg")]
        for old, new in replacements:
            if old not in stage:
                raise RuntimeError(f"unexpected upstream env.Dockerfile: {old!r} not found")
            stage = stage.replace(old, new, 1)
        return self.fetch_stage(f"envdownloads{suffix}", downloads) + stage

    @staticmethod
    def fetch_stage(name: str, downloads: list[dict]) -> str:
        """Release assets that upstream's setup fetches on the host, fetched in a stage of their own, resumably like
        setup (up to 30 resumptions on a partial file, timeout or reset), and checked against their pinned sha256.
        Assets from the Ubuntu archive and conda-forge come through the mirror build args of the environment builds."""
        if not downloads:
            return ""
        urls = [item["url"] for item in downloads]
        args = ""
        for origin, arg in DOWNLOAD_MIRRORS.items():
            if any(url.startswith(origin + "/") for url in urls):
                args += f"\nARG {arg}={origin}"
                urls = [url.replace(origin + "/", f"${{{arg}}}/", 1) for url in urls]
        fetch = "".join(
            f"\nRUN for attempt in $(seq 30); do \\\n"
            f"      curl -fL -C - --retry 5 --retry-all-errors --connect-timeout 30 -sS"
            f" -o /downloads/{item['name']} {url} && break; \\\n"
            f"      case $? in 18|28|56|92) ;; *) exit 1 ;; esac; \\\n"
            f"    done \\\n"
            f" && echo \"{item['sha256']}  /downloads/{item['name']}\" | sha256sum -c -"
            for item, url in zip(downloads, urls)
        )
        return f"FROM envbuilder AS {name}{args}\nRUN mkdir /downloads{fetch}\n\n"

    def extra_envs(self) -> list[tuple[Path, dict]]:
        """The task's further envs (task.json "envs"), each with the spec of the task that owns it:
        web-research-report's trusted source fetcher reads PDFs with the evidence-grounded-document-qa env."""
        specs = {}
        for path in (self.upstream / "tasks" / "creation").glob("*/env/env.json"):
            env = json.loads(path.read_text(encoding="utf-8"))
            specs[env["name"]] = (path.parent, env)
        return [specs[name] for name in self.task.data["envs"][1:]]

    def runner_env(self) -> dict[str, str]:
        """task.json runner_config.env (task-specific evaluator paths), with upstream's $AGENTSWE_HOME/envs and
        $AGENTSWE_HOME/deps at their places in the evaluator images."""
        places = {f"$AGENTSWE_HOME/envs/{env['name']}": env["mount"] for _, env in self.extra_envs()}
        places["$AGENTSWE_HOME/deps"] = DEPS_ROOT
        values = {}
        for key, value in (self.task.data["runner_config"].get("env") or {}).items():
            for old, new in places.items():
                value = value.replace(old, new)
            if "$AGENTSWE_HOME" in value:
                raise RuntimeError(f"{self.task.task_id}: no image path for {key}={value}")
            values[key] = value
        return values

    def libreoffice(self) -> tuple[str, str]:
        """Upstream images/pptx-libreoffice/Dockerfile (the pptx renderer's LibreOffice root) as stages, and the root
        where setup exports it ($AGENTSWE_HOME/deps/libreoffice/root)."""
        if "pptx-libreoffice" not in self.task.data["images"]:
            return "", ""
        image = json.loads((self.upstream / "images" / "images.json").read_text(encoding="utf-8"))["images"]["pptx-libreoffice"]
        lines = (self.upstream / "images" / "pptx-libreoffice" / "Dockerfile").read_text(encoding="utf-8").splitlines()
        stage = "\n".join(lines[from_first(lines, "FROM "):from_first(lines, "FROM scratch")])
        for old, new in (("AS unpack", "AS libreoffice"),
                         ("COPY downloads/ /downloads/", "COPY --from=libreoffice-downloads /downloads /downloads/")):
            if old not in stage:
                raise RuntimeError(f"unexpected upstream pptx-libreoffice Dockerfile: {old!r} not found")
            stage = stage.replace(old, new, 1)
        if image["exports"] != {"libreoffice-root": "$AGENTSWE_HOME/deps/libreoffice/root"}:
            raise RuntimeError(f"unexpected pptx-libreoffice exports: {image['exports']}")
        return (self.fetch_stage("libreoffice-downloads", image["downloads"]) + stage + "\n",
                f"COPY --from=libreoffice /root-out {DEPS_ROOT}/libreoffice/root\n")

    def upstream_stage(self, image: str) -> str:
        """An upstream images/<image>/Dockerfile from its FROM line (Ubuntu digest, apt snapshot, pins)."""
        lines = (self.upstream / "images" / image / "Dockerfile").read_text(encoding="utf-8").splitlines()
        return "\n".join(lines[from_first(lines, "FROM "):]) + "\n"

    def base_stage(self) -> str:
        """Upstream task-base (the image of upstream's per-case jobs) with the evaluator's extra packages."""
        body = self.upstream_stage("task-base")
        if "ARG INSTALL_EXTRA=\n" not in body:
            raise RuntimeError("unexpected upstream task-base Dockerfile")
        return body.replace("ARG INSTALL_EXTRA=\n", f'ARG INSTALL_EXTRA="{EVALUATOR_PACKAGES}"\n')

    def trusted_browser(self, context: Path) -> tuple[str, str]:
        """Upstream images/trusted-browser/Dockerfile build stages, as `agentswe setup` exports them."""
        if "trusted-browser" not in self.task.data.get("images", []):
            return "", ""
        source = self.upstream / "images" / "trusted-browser"
        for name in TRUSTED_BROWSER_FILES:
            shutil.copy2(source / name, context / name)
        lines = (source / "Dockerfile").read_text(encoding="utf-8").splitlines()
        last = max(index for index, line in enumerate(lines) if line.startswith("FROM scratch"))
        # These stages pin exact package versions of their apt snapshot, which a live mirror does not serve; keep
        # them on the snapshot even when APT_MIRROR is set for the other stages.
        stages = ("\n".join(lines[from_first(lines, "FROM "):last]) + "\n").replace("APT_MIRROR", "TRUSTED_BROWSER_APT_MIRROR")
        final = (
            f"COPY --from=assemble /out/trusted-browser-v1 {DEPS_ROOT}/trusted-browser-v1\n"
            f"COPY --from=assemble /out/runtime-dependencies-v1 {DEPS_ROOT}/runtime-dependencies-v1\n"
            f"ENV AGENTSWE_TRUSTED_BROWSER_BUNDLE={DEPS_ROOT}/trusted-browser-v1 \\\n"
            f"    AGENTSWE_PPTX_RENDERER_LIBS={DEPS_ROOT}/runtime-dependencies-v1/pptx/lib\n"
        )
        return stages, final

    def copy_env_spec(self, context: Path) -> None:
        shutil.copytree(self.task.env_dir, context / "env-spec")
        shutil.copy2(self.upstream / "images" / "env-builder" / "agentswe-build-env", context / "agentswe-build-env")

    def has_fontconfig(self) -> bool:
        return "/fontconfig-" in (self.task.env_dir / "conda-explicit.txt").read_text(encoding="utf-8")

    def has_browsers(self) -> bool:
        """The env's post-build installs Playwright browsers into its browsers/ (desktop-gui-automation)."""
        post_build = self.task.root / "env" / "post-build.sh"
        return post_build.is_file() and 'PLAYWRIGHT_BROWSERS_PATH="$PREFIX/browsers"' in post_build.read_text(
            encoding="utf-8")

    def builder_service(self, one_stop, runtime_contract, public: Path) -> dict:
        """Upstream's Builder service (one_stop.builder_compose, then runtime_contract.prepare_compose), computed
        against a probe that has what prepare_compose reads from the environment: bin/pip's shebang, lib/,
        browsers/ and etc/fonts/fonts.conf. The Builder image asserts the real environment matches it."""
        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / "environment"
            (probe / "bin").mkdir(parents=True)
            (probe / "lib").mkdir()
            (probe / "bin" / "pip").write_text(f"#!{self.task.env_prefix}/bin/python\n", encoding="utf-8")
            if self.has_browsers():
                (probe / "browsers").mkdir()
            if self.has_fontconfig():
                (probe / "etc" / "fonts").mkdir(parents=True)
                (probe / "etc" / "fonts" / "fonts.conf").write_text("", encoding="utf-8")
            compose = one_stop.builder_compose(public_package=public, env_prefix=probe,
                                               workspace_submission=Path(tmp) / "submission",
                                               controller_socket=Path(tmp) / "controller.sock", controller_token="")
            service = runtime_contract.prepare_compose(Path(tmp) / "docker-compose.yaml", compose)["services"]["main"]
            service["aliases"] = sorted(volume["target"] for volume in service["volumes"]
                                        if Path(volume["source"]) == probe.resolve())
        return service

    def write_builder_context(self, one_stop, runtime_contract, staged: Path, env_stages: str) -> None:
        context = self.destination / "environment"
        public = context / "builder-package"
        one_stop.prepare_public_builder_package(
            builder_package=staged / "builder_package", benchmark=staged / "benchmark", destination=public)
        self.copy_env_spec(context)
        shutil.copy2(self.task.root / "adapter" / "builder-template" / "environment" / "submit_dev_candidate",
                     context / "submit_dev_candidate.upstream")
        service = self.builder_service(one_stop, runtime_contract, public)
        prefix = self.task.env_prefix
        checks = [f"test -d {prefix}/lib", f"test {'-d' if self.has_browsers() else '! -e'} {prefix}/browsers",
                  f"test {'-f' if self.has_fontconfig() else '! -e'} {prefix}/etc/fonts/fonts.conf"]
        links = [f"mkdir -p {Path(alias).parent} && ln -s {prefix} {alias}"
                 for alias in service["aliases"] if alias != prefix]
        # The controller token comes from the evaluator at run time (environment/submit_dev_candidate).
        environment = {key: value for key, value in service["environment"].items()
                       if key != "AGENTSWE_DEV_CONTROLLER_TOKEN" and not key.lower().endswith("_proxy")}
        self.render("environment/Dockerfile", {
            "ENV_BUILD_STAGES": env_stages,
            # Upstream Builder trials run FROM builder-codex (Node 24.6.0 + Codex 0.144.1).
            "BASE_STAGE": self.upstream_stage("builder-codex"),
            "ENV_PREFIX": prefix,
            "ENV_LAYOUT": " \\\n && ".join(checks + links),
            "BUILDER_ENV": " \\\n    ".join(f"{key}={value}" for key, value in sorted(environment.items())),
        })

    def case_resources(self, one_stop) -> tuple[float, int]:
        """Upstream's per-case container resources: every Candidate and Eval job runs in a container of its own."""
        case = self.task.data["protocol"]["heldout_cases"][0]
        environment = tomllib.loads(one_stop.adapter.candidate_task_toml(case))["environment"]
        return environment["cpus"], environment["memory_mb"]

    def slots(self, owners: dict[str, str], build: str, volumes: tuple[str, ...]) -> dict[str, str]:
        """Compose services of the slot containers: one per kind for each container that runs per-case jobs (owner,
        and the service it depends on), from the evaluator image, each owner's on an internal network of its own."""
        kinds = SLOT_TASKS.get(self.task.task_id)
        if not kinds:
            return {"SLOT_SERVICES": "", "SLOT_NETWORKS": ""}
        services, networks = "", ""
        for owner, depends in owners.items():
            network = f"slots-{owner}"
            networks += f"\n  {network}:\n    internal: true"
            for kind, aliases in kinds.items():
                attach = (f"\n      {network}:\n        aliases:" + "".join(f"\n          - {alias}" for alias in aliases)
                          if aliases else f"\n      - {network}")
                services += (
                    f"\n\n  {owner}-{kind}:\n    platform: linux/amd64\n    build:\n{build}"
                    f'\n    command: ["python3", "-m", "agentswe_harbor.slot", "{owner}-{kind}"]'
                    f"\n    init: true\n    pids_limit: 512\n    depends_on:\n      - {depends}\n    networks:{attach}"
                    "\n    volumes:" + "".join(f"\n      - {volume}" for volume in volumes)
                )
        return {"SLOT_SERVICES": services, "SLOT_NETWORKS": "\n\nnetworks:" + networks}

    def search_env(self) -> dict[str, str | None]:
        return SEARCH_ENV if "search" in self.task.data.get("services", []) else {}

    def evaluator_options(self) -> str:
        """NET_ADMIN for the per-case network policies (trial.py); upstream's Candidate verifier traces the repair
        worker (strace) only where task.json asks for it; the search front's name for tasks with search."""
        caps = ["NET_ADMIN"]
        if "strace" in self.task.data.get("host", {}).get("host_tools", []):
            caps.append("SYS_PTRACE")
        options = "\n    cap_add:" + "".join(f"\n      - {cap}" for cap in caps)
        if self.search_env():
            options += f'\n    extra_hosts:\n      - "{SEARCH_HOST}:127.0.0.1"'
        return options

    def write_evaluator_context(self, context: Path, env_stages: str, hidden: bool) -> None:
        upstream_task = context / "upstream" / "tasks" / self.task.family / self.task.task_id
        ignore = None if hidden else shutil.ignore_patterns("test_cases")
        copy_overlaid(self.task, "benchmark", self.profile, upstream_task / "benchmark", ignore=ignore)
        copy_overlaid(self.task, "builder_package", self.profile, upstream_task / "builder_package")
        shutil.copytree(self.task.root / "adapter", upstream_task / "adapter", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(self.task.root / "env", upstream_task / "env")
        shutil.copy2(self.task.root / "task.json", upstream_task / "task.json")
        for task_id, relative, old, new in UPSTREAM_FIXES:
            if task_id == self.task.task_id:
                path = upstream_task / relative
                text = path.read_text(encoding="utf-8")
                if text.count(old) != 1:
                    raise RuntimeError(f"unexpected upstream {relative}: {old!r} not found once")
                path.write_text(text.replace(old, new), encoding="utf-8")
        for part in (("runners", "creation"), ("broker", "agentswe_broker")):
            shutil.copytree(self.upstream.joinpath(*part), context.joinpath("upstream", *part),
                            ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(RUNTIME_DIR / "agentswe_harbor", context / "agentswe_harbor",
                        ignore=shutil.ignore_patterns("__pycache__", "optimization*"))
        shutil.copytree(RUNTIME_DIR / "bin", context / "bin")
        shutil.copytree(RUNTIME_DIR / "shims", context / "shims")
        self.copy_env_spec(context)
        trusted_stages, trusted_final = self.trusted_browser(context)
        office_stages, office_final = self.libreoffice()
        env_stages_extra, env_final = "", ""
        for spec, env in self.extra_envs():
            shutil.copytree(spec, context / f"env-spec-{env['name']}")
            env_stages_extra += self.env_stage(env, f"env-spec-{env['name']}", f"-{env['name']}") + "\n\n"
            env_final += f"COPY --from=envbuild-{env['name']} {env['mount']} {env['mount']}\n"
        runner = self.runner_env()
        runner_final = "ENV " + " \\\n    ".join(f"{key}={value}" for key, value in runner.items()) + "\n" if runner else ""
        self.render("tests/Dockerfile" if hidden else "environment/evaluator/Dockerfile", {
            "ENV_BUILD_STAGES": env_stages,
            "EXTRA_STAGES": trusted_stages + env_stages_extra + office_stages,
            "EXTRA_FINAL": trusted_final + env_final + office_final + runner_final,
            "BASE_STAGE": self.base_stage(),
            "ENV_PREFIX": self.task.env_prefix,
            "TASK_DIR": f"{UPSTREAM_ROOT}/tasks/{self.task.family}/{self.task.task_id}",
            "UPSTREAM_ROOT": UPSTREAM_ROOT,
        })
