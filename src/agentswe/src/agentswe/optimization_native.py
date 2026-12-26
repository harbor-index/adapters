from __future__ import annotations

import json
import shutil
from pathlib import Path

from .adapter import RUNTIME_DIR, UpstreamTask
from .optimization import OptimizationTaskWriter

NATIVE_BIN = RUNTIME_DIR / "optimization-native-bin"
# Where these images keep what upstream's setup places under $AGENTSWE_HOME (assets, environments, tools).
ASSET_HOME = "/opt/agentswe-home"
# The image of upstream's per-case Optimization jobs (runners/optimization/*-template) and of the brokers that the
# OSWorld and TerminalBench controllers start, whose root filesystem the slot services give them.
CASE_IMAGE = "library/ubuntu@sha256:561618e2c15bf2397621dd04f96926663a3b5616c189cf7e38db7e82f5c538ea"
# Upstream's setup (agentswe/runners/optimization_assets.py) in a build stage, as `agentswe setup` runs it on the host:
# each runner_config asset fetched by sha256 (resumable, through the build proxy) into a download cache that outlives
# a failed build, then placed or unpacked under the asset home.
SETUP = ("import json, sys; sys.path.insert(0, '/src'); from agentswe.config import load; "
         "from agentswe.runners import optimization_assets as setup; "
         "spec = json.load(open('/src/task.json'))['runner_config']; cfg = load(); {calls}")


def optimization_writer(task: UpstreamTask) -> type[OptimizationTaskWriter]:
    from .optimization_osworld import OsworldTaskWriter
    from .optimization_tbench import TbenchTaskWriter

    return {"osworld": OsworldTaskWriter, "terminalbench": TbenchTaskWriter}.get(task.task_id, OptimizationTaskWriter)


class NativeTaskWriter(OptimizationTaskWriter):
    """An Optimization task whose native evaluations start containers of their own (OSWorld, TerminalBench): their
    controllers' docker commands run them in slot services, as for tau3 and PinchBench, with the docker commands they
    use besides those (optimization_native_docker.py)."""

    # runner_config config_env that reaches the controllers, with the values upstream resolves for the profile.
    config_env: dict[str, str] = {}

    def base_stage(self) -> str:
        """The evaluator image on the case image instead of opt-python312's Ubuntu, with opt-python312's Python and
        CA bundle: the slots give the controllers' brokers and the per-case jobs the root of the image upstream runs
        them from."""
        stage = super().base_stage()
        for old, new in (("FROM opt-python312\n", f"FROM ${{DOCKER_REGISTRY}}/{CASE_IMAGE}\n"
                                                  "COPY --from=opt-python312 /python /python\n"
                                                  "ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt\n"),
                         ("--no-install-recommends nftables;", "--no-install-recommends ca-certificates nftables;")):
            if stage.count(old) != 1:
                raise RuntimeError(f"unexpected Optimization base stage: {old!r}")
            stage = stage.replace(old, new)
        return stage

    def slot_image(self) -> str:
        return CASE_IMAGE

    def native(self, hidden: bool) -> dict:
        """native.json of the evaluator image, or with `hidden` of the verifier image: the images of the controllers'
        containers, with the identity they check."""
        return {"images": {}}

    def write_evaluator_context(self, context: Path, adapter, env_stages: str, hidden: bool) -> None:
        self.runtime_python = f"{adapter.CONTAINER_ENV_PREFIX}/bin/python"
        super().write_evaluator_context(context, adapter, env_stages, hidden)
        for module in (RUNTIME_DIR / "agentswe_harbor").glob("optimization_native*.py"):
            shutil.copy2(module, context / "agentswe_harbor" / module.name)
        shutil.rmtree(context / "bin")
        shutil.copytree(NATIVE_BIN, context / "bin")
        (context / "native.json").write_text(json.dumps(self.native(hidden), indent=2) + "\n", encoding="utf-8")
        setup = context / "native-setup"
        shutil.copytree(self.upstream / "agentswe", setup / "agentswe", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(self.task.root / "task.json", setup / "task.json")
        self.write_native_context(context, setup, env_stages, hidden)

    def write_native_context(self, context: Path, setup: Path, env_stages: str, hidden: bool) -> None:
        """Task-specific files of the evaluator and verifier contexts."""

    def native_stages(self, hidden: bool) -> str:
        """Build stages of the evaluator image, or with `hidden` of the verifier image."""
        return ""

    def native_final(self, hidden: bool) -> str:
        """Final-stage lines of the evaluator or verifier image, after the Optimization runtime."""
        return "COPY native.json /opt/agentswe-harbor/native.json\n"

    def evaluation_env(self) -> dict[str, str | None]:
        return super().evaluation_env() | self.config_env

    def runner_env(self) -> dict[str, str]:
        """runner_config.env (the controllers' host locations), at their places in these images."""
        return {key: value.format(home=ASSET_HOME) for key, value in self.task.data["runner_config"]["env"].items()}

    @staticmethod
    def setup_stage(name: str, calls: str, env: str = "") -> str:
        """A stage that runs upstream's setup calls; `env` prefixes variables of their own to the command."""
        return (f"FROM opt-python312-fetch AS {name}\n"
                f"ARG PIP_INDEX_URL=https://pypi.org/simple\n"
                f"COPY native-setup /src\n"
                f"RUN --mount=type=cache,id=agentswe-{name},target={ASSET_HOME}/cache,sharing=locked \\\n"
                f"    mkdir -p {ASSET_HOME}/tools && ln -sfn /python {ASSET_HOME}/tools/cpython-3.12 \\\n"
                f' && {env}AGENTSWE_HOME={ASSET_HOME} AGENTSWE_PIP_INDEX_URL="$PIP_INDEX_URL" /python/bin/python3 -c "'
                + SETUP.format(calls=calls) + '"\n\n')

    def controller_service(self, verifier: bool) -> str:
        """Compose entries of the container that runs the controllers (the evaluator, the verifier's main)."""
        return ""

    def native_values(self, relative: str, values: dict[str, str]) -> dict[str, str]:
        """The controllers' docker commands find the slot services by their names (AGENTSWE_SLOT_SERVICE)."""
        native = super().native_values(relative, values)
        if relative == "environment/docker-compose.yaml":
            return native | {"EVALUATOR_ENV": values["EVALUATOR_ENV"] + "\n      AGENTSWE_SLOT_SERVICE: evaluator-slot",
                             "EVALUATOR_NATIVE": self.controller_service(verifier=False)}
        if relative == "tests/docker-compose.yaml":
            return native | {"VERIFIER_NATIVE": "\n    environment:\n      AGENTSWE_SLOT_SERVICE: verifier-slot"
                                                + self.controller_service(verifier=True)}
        if relative in ("environment/evaluator/Dockerfile", "tests/Dockerfile"):
            hidden = relative == "tests/Dockerfile"
            return native | {"RUNTIME_STAGES": values["RUNTIME_STAGES"] + self.native_stages(hidden),
                             "RUNTIME_COPIES": values["RUNTIME_COPIES"] + self.native_final(hidden)}
        return native
