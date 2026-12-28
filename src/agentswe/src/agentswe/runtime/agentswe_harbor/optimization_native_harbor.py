from __future__ import annotations

import base64
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

from . import harbor, optimization, optimization_docker as docker, optimization_harbor, settings
from . import optimization_native_docker as cli

# Harbor 0.20.0 with upstream's site patch profile, installed in the TerminalBench images (optimization_tbench.py).
SITE_HARBOR = "/opt/agentswe-harbor-site/bin/harbor"
SITE_PYTHON = "/opt/agentswe-harbor-site/bin/python"
# The nested jobs' environment: the task's container in the case's slot (optimization_native_sandbox.py), as a
# container of the Editing family's docker replacement, whose image table is IMAGES and whose writable layers are on
# the state volume (overlayfs takes it as an upper layer).
SANDBOX = "agentswe_harbor.optimization_native_sandbox:SandboxEnvironment"
IMAGES = Path("/run/agentswe-docker-images.json")
LAYERS = settings.STATE_DIR / "sandbox-layers"
# Docker's predefined build arguments, which a build step's environment holds but its image does not.
BUILD_ARGUMENTS = {name for base in ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY")
                   for name in (base, base.lower())}


def nested_job(argv: list[str]) -> bool:
    """`harbor run` of a nested job of upstream's TerminalBench controller, with its own agent, rather than one of
    adapter.py's per-case jobs, whose agent is Harbor's oracle."""
    if argv[:2] != ["run", "--config"]:
        return False
    config = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
    return any("import_path" in agent for agent in config["agents"])


def dispatch(config_path: Path) -> int:
    """The nested job, with the sandbox environment, in the slot that runs the caller's case: where its broker runs
    and its task's container is to run. Docker publishes the broker's port on the host's loopback, which the job's
    agent reaches: the slot gets it on its loopback too."""
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["environment"] = {key: value for key, value in config["environment"].items() if key != "type"} | {
        "import_path": SANDBOX}
    sandbox_config = config_path.with_name(f"{config_path.stem}.sandbox.json")
    sandbox_config.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    slot = docker.owner_slot(docker.caller())
    with docker.state() as data:
        ports = [[binding["HostIp"], int(binding["HostPort"]), int(port.split("/")[0])]
                 for container in data["containers"].values() if container["slot"] == slot
                 for port, bindings in container.get("ports", {}).items() for binding in bindings]
    spec = {"name": f"agentswe-harbor-{secrets.token_hex(6)}", "id": secrets.token_hex(32), "detach": False,
            "remove": True, "mounts": [], "env": dict(os.environ), "user": "root", "loopback": False, "aliases": [],
            "command": [sys.executable, "-m", "agentswe_harbor.optimization_native_harbor", "--nested",
                        json.dumps(ports), "run", "--config", str(sandbox_config)]}
    response = optimization.request(slot, {"kind": "run", "spec": spec})
    sys.stdout.buffer.write(base64.b64decode(response["stdout"]))
    sys.stderr.buffer.write(base64.b64decode(response["stderr"]))
    return response["exit_code"]


def image(task: dict) -> dict:
    """A TerminalBench task's image for the docker replacement: its root filesystem, a writable layer per container,
    and the environment and working directory its build recorded."""
    config = Path(task["config"])
    env = dict(item.split("=", 1) for item in (config / "agentswe-env").read_text(encoding="utf-8").split("\0") if item)
    return {"id": f"sha256:{task['digest']}", "root": task["root"], "layer": str(LAYERS), "scratch": [],
            "workdir": (config / "agentswe-workdir").read_text(encoding="utf-8").strip(),
            "env": {key: value for key, value in env.items() if key not in BUILD_ARGUMENTS}}


def remove_sandboxes() -> None:
    """The slot's task containers: a case's are gone before the next case's job starts, as its slot is reset."""
    command = [SITE_PYTHON, "-m", "agentswe_editing.docker"]
    containers = subprocess.run([*command, "ps", "-aq"], capture_output=True, text=True, check=True).stdout.split()
    if containers:
        subprocess.run([*command, "rm", "-f", *containers], stdout=subprocess.DEVNULL, check=True)


def nested(ports: list[list], argv: list[str]) -> int:
    """In the slot, as root: the nested job, with the published ports of the case's containers on this loopback (as
    on the controller's) and the task images of the docker replacement, in a delegated cgroup subtree."""
    # The TerminalBench images hold the Editing family's runtime; the OSWorld ones, which use this module too, do not.
    from agentswe_editing import cgroups

    IMAGES.write_text(json.dumps({name: image(task) for name, task in cli.NATIVE["tasks"].items()}), encoding="utf-8")
    os.environ["AGENTSWE_DOCKER_IMAGES"] = str(IMAGES)
    cgroups.delegate()
    remove_sandboxes()
    relays = [subprocess.Popen([sys.executable, "-m", "agentswe_harbor.optimization_native_relay", f"{host}:{port}",
                                f"127.0.0.1:{target}"], stdout=subprocess.PIPE) for host, port, target in ports]
    if not all(relay.stdout.readline() for relay in relays):
        raise RuntimeError(f"the case's published ports did not get their loopback relays: {ports}")
    code = subprocess.run([SITE_HARBOR, *argv]).returncode
    remove_sandboxes()
    for relay in relays:
        relay.terminate()
    return code


def main() -> int:
    argv = sys.argv[1:]
    if argv[:1] == ["--nested"]:
        return nested(json.loads(argv[1]), argv[2:])
    if argv[:1] == ["task"]:
        os.execv(SITE_HARBOR, [SITE_HARBOR, *argv])
    if nested_job(argv):
        return dispatch(Path(argv[2]))
    return harbor.main(optimization_harbor.slots)


if __name__ == "__main__":
    raise SystemExit(main())
