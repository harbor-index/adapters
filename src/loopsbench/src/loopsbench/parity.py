"""Prepare paired jobs for one agreed parity run without launching either harness."""

import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path
import re
import shutil
import tomllib
from urllib.parse import urlsplit

import yaml

from .adapter import harbor_id
from .main import PARITY_TASK_IDS
from .verifier_network import prepare_upstream

SMOKE_IDS = (
    "distributed-fs-chfs", "evosuite-test-generation", "navidrome-seg02",
    "numpy-dl-aics-style", "cocos2dx-physics2d-medium",
)


def native_prompts(checkout, directories, *, gemini=False, mini_swe_agent=False):
    commit = subprocess.check_output(["git", "-C", checkout, "rev-parse", "HEAD"], text=True).strip()
    if commit != "f44331c1b41a37a84e33c8f11bcc3648d96b12ed":
        raise ValueError("Expected upstream checkout f44331c")
    helper = Path(__file__).resolve().with_name("parity_prompts.py")
    flags = ["--gemini"] if gemini else ["--mini-swe-agent"] if mini_swe_agent else []
    result = subprocess.check_output([checkout.resolve() / ".venv/bin/python", "-I", helper,
                                      *flags, *directories], cwd=checkout)
    return json.loads(result)


def check_version(plan):
    job = yaml.safe_load((plan / "harbor.yaml").read_text())
    version = job["agents"][0]["kwargs"]["version"]
    binaries = set()
    for task in job["tasks"]:
        path = plan / Path(task["path"]).name / "run.yaml"
        cfg = yaml.safe_load(path.read_text())
        binaries.add(Path(cfg["agent_kwargs"]["codex_binary"]))
    if len(binaries) != 1:
        raise ValueError("The native jobs must share one Codex binary")
    binary = binaries.pop()
    with binary.open("rb") as stream:
        if stream.read(4) != b"\x7fELF":
            raise ValueError(f"{binary} must be a native Linux executable")
    actual = subprocess.check_output([binary, "--version"], text=True).strip()
    if actual != f"codex-cli {version}":
        raise ValueError(f"{binary} reports {actual!r}; plan requires {version}")


def freeze_task(task, frozen):
    shutil.copytree(task, frozen, symlinks=True)
    # Both sides build from this copy. Some minimal images omit Git.
    with (frozen / "environment/Dockerfile").open("a") as dockerfile:
        dockerfile.write("\nRUN command -v git || (apt-get update && apt-get install -y git)\n")
    with (frozen / "task.toml").open("a") as config:
        config.write("""
[environment.healthcheck]
timeout_sec = 180
command = '''
set -e
cd /workspace
if [ ! -e /tmp/loopsbench-git-ready ]; then
    rm -rf .git
    git init -q
    git config user.email agent@loopsbench.local
    git config user.name loopsbench-agent
    git config commit.gpgsign false
    git add -A
    git -c core.autocrlf=false commit -q --allow-empty -m 'round 0: initial workspace state'
    touch /tmp/loopsbench-git-ready
fi
'''
""")


def prepare(source: Path, harbor: Path, output: Path, *, split: str, model: str,
            base_url: str, version: str | None, binary: Path | None, checkout: Path) -> None:
    gemini = model == "gemini-3.8-flash"
    mini = model.startswith("gemini/") and bool(model.removeprefix("gemini/").strip())
    endpoint = urlsplit(base_url)
    if (endpoint.scheme != "https" or not endpoint.hostname or endpoint.username is not None
            or endpoint.password is not None or endpoint.query or endpoint.fragment):
        raise ValueError("Supply a container-reachable HTTPS base URL without credentials")
    if not gemini and not re.fullmatch(r"\d+\.\d+\.\d+(?:-[\w.-]+)?", version or ""):
        raise ValueError("Supply an exact agent CLI release")
    if not gemini and not mini and (not model.startswith("openai/") or not model.removeprefix("openai/").strip()):
        raise ValueError("Supply the agreed openai/MODEL or gemini/MODEL name")
    if not gemini and not mini and binary is None:
        raise ValueError("Supply a Codex executable")
    tasks = {"pilot": ("numpy-dl-aics-style",), "smoke": SMOKE_IDS, "full": PARITY_TASK_IDS}[split]
    output = output.resolve()
    if any(output.is_relative_to(path.resolve()) for path in (source, harbor)):
        raise ValueError("Use a new output directory outside the inputs")
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    try:
        harbor_tasks = []
        staged_sources = []
        for task_id in tasks:
            task = (harbor / task_id).resolve()
            meta = tomllib.loads((task / "task.toml").read_text())["metadata"]
            upstream_id = meta["upstream_task_id"]
            if meta["upstream_bundle"] != "c47e13a" or (
                Path(upstream_id).name != upstream_id or harbor_id(upstream_id) != task_id
            ):
                raise ValueError(f"{task}: unexpected source metadata")
            frozen = output / "harbor-tasks" / task_id
            freeze_task(task, frozen)
            path = prepare_upstream(source / upstream_id, frozen, output / task_id,
                                    model_host=endpoint.hostname)
            native = yaml.safe_load(path.read_text())
            native.update(model=model, n_attempts=1, n_concurrent_trials=1, global_timeout_multiplier=1.0)
            if gemini:
                native.pop("agent")
                native["agent_import_path"] = "native_agent:GeminiTerminal"
                native["agent_kwargs"] = {"outer_loop_count": 1}
                native["network"]["agent"] = {"network_mode": "no-network"}
            elif mini:
                native["agent"] = "mini-swe-agent"
                native["agent_kwargs"] = {"outer_loop_count": 1}
            else:
                native["agent"] = "codex"
                native["agent_kwargs"] = {
                    "base_url": base_url, "api_key_env": "OPENAI_API_KEY",
                    "codex_binary": str(binary.resolve()), "outer_loop_count": 1,
                }
            path.write_text(yaml.safe_dump(native, sort_keys=False))
            staged_sources.append(Path(native["dataset_path"]) / upstream_id)
            harbor_tasks.append({"path": str(frozen)})
        prompts = native_prompts(checkout, staged_sources, gemini=gemini, mini_swe_agent=mini)
        for entry, prompt in zip(harbor_tasks, prompts, strict=True):
            (Path(entry["path"]) / "instruction.md").write_bytes(prompt.encode("utf-8"))
        job = {
            "jobs_dir": str(output / "harbor-results"), "n_attempts": 1,
            "n_concurrent_trials": 1, "timeout_multiplier": 1.0, "retry": {"max_retries": 0},
            "environment": {"type": "docker", "force_build": True, "delete": True},
            "tasks": harbor_tasks,
        }
        if gemini:
            job["agents"] = [{"import_path": "harbor_agent:GeminiTerminal", "model_name": model}]
        elif mini:
            job["agents"] = [{
                "name": "mini-swe-agent", "model_name": model,
                "extra_allowed_hosts": [endpoint.hostname],
                "kwargs": {
                    "version": version,
                    "cost_limit": "0",
                    "config": {"agent": {"agent_class": "default"}},
                },
            }]
        else:
            job["agents"] = [{
                "name": "codex", "model_name": model, "base_url": base_url,
                "model_api_key_name": "OPENAI_API_KEY", "extra_allowed_hosts": [endpoint.hostname],
                "kwargs": {"version": version, "web_search": "disabled",
                           "config": {"features": {"goals": True}}},
            }]
        runtime = {"host": platform.node(), "kernel": platform.release(),
                   "wire_api": "generateContent" if (gemini or mini) else "responses"}
        if shutil.which("docker"):
            info = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"],
                                  capture_output=True, text=True, timeout=15)
            runtime["docker"] = info.stdout.strip() or None
        (output / "runtime.json").write_text(json.dumps(runtime, indent=2))
        (output / "harbor.yaml").write_text(yaml.safe_dump(job, sort_keys=False))
    except BaseException:
        shutil.rmtree(output)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    if sys.argv[1:2] == ["check-version"]:
        parser.add_argument("plan", type=Path)
        check_version(parser.parse_args(sys.argv[2:]).plan)
        return
    for name in ("source", "harbor", "output", "checkout"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--split", choices=("pilot", "smoke", "full"), required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url")
    parser.add_argument("--version")
    parser.add_argument("--binary", type=Path)
    args = parser.parse_args()
    if args.model == "gemini-3.8-flash":
        args.base_url = "https://generativelanguage.googleapis.com/v1beta"
    elif args.model.startswith("gemini/"):
        args.base_url = args.base_url or "https://generativelanguage.googleapis.com/v1beta"
        args.version = args.version or "2.2.8"
    elif not all((args.binary, args.version, args.base_url)):
        parser.error("Codex requires --binary, --version and --base-url")
    prepare(**vars(args))


if __name__ == "__main__":
    main()
