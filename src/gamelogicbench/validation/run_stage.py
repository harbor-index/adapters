"""Paired stage runner for the local Colima profile described in paired-run.md."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from threading import Event

import yaml

from gamelogicbench.paired import (
    SIDES, STAGES, collect, digest, read, require, save,
)

ADAPTER = Path(__file__).resolve().parents[1]
IMAGE = "glb-review:codex-0.144.1"
MODEL = "gpt-5-mini"
BASE_URL = "https://app.ppapi.ai/v1"
FILES = ("validation/run_stage.py", "validation/paired_native.py", "validation/check_rollouts.py",
         "validation/parity-codex.toml", "run_gamelogicbench_parity.yaml")


def image_id():
    return subprocess.check_output(
        ["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"], text=True
    ).strip()


def config():
    bundle = "".join(digest(ADAPTER / f) for f in FILES)
    return dict(codex="0.144.1", model=MODEL, endpoint_host="app.ppapi.ai",
                harbor_commit="956fcb575dcc0cc21810c18445f68f38a4efb22a",
                adapter_commit="f7986621d2d5d43377412d495587ea9b42b4fd65",
                image_digest=image_id(), driver_sha256=sha256(bundle.encode()).hexdigest())


def original(work, stage, task, log, key, env):
    provider = dict(id=MODEL, api_type="openai-responses", base_url=BASE_URL,
                    wire_api="responses", api_key=key, context_window=400000)
    registry = {"models": {MODEL: {"scaffolds": {"codex": provider}}}}
    args = ["python3", str(ADAPTER / "validation/paired_native.py"), "command=run",
            "solution=" + MODEL, "scaffold=codex", "effort=high", "task=" + task,
            "image=" + IMAGE, "solve.concurrency=1", "judge.concurrency=2",
            f"result_dir={stage}/original"]
    cmd = ["colima", "-p", "glb-review", "ssh", "--", "sudo", "env",
           f"PYTHONPATH={work}/linux-deps:{work}/upstream", "bash", "-c",
           "cd " + shlex.quote(str(work / "upstream")) + " && " + shlex.join(args)]
    subprocess.run(cmd, input=json.dumps(registry).encode(), env=env,
                   stdout=log, stderr=subprocess.STDOUT, check=True)


def harbor(work, stage, task, log, key, env):
    job = yaml.safe_load((ADAPTER / "run_gamelogicbench_parity.yaml").read_text())
    job["jobs_dir"] = str(stage / "harbor")
    agent, = job["agents"]
    agent["kwargs"]["config"] = str(ADAPTER / "validation/parity-codex.toml")
    agent["base_url"] = BASE_URL
    job["datasets"] = [dict(path=str(work / "paired-tasks"), task_names=[task])]
    job["orchestrator"]["n_concurrent_trials"] = 1
    path = stage / f"{task}.yaml"
    with path.open("x") as out:
        yaml.safe_dump(job, out)
    subprocess.run([str(work / "runtime/bin/harbor"), "run", "-c", str(path),
                    "--job-name", task], stdout=log, stderr=subprocess.STDOUT, check=True,
                   env=dict(env, OPENAI_API_KEY=key, OPENAI_BASE_URL=BASE_URL))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("stage", choices=list(STAGES)[1:])
    parser.add_argument("--execute", action="store_true", help="Start billable agents")
    args = parser.parse_args()
    work = args.work.resolve()
    run = work / "formal"
    dataset = work / "paired-tasks"
    stage = run / args.stage
    require(os.environ.get("DOCKER_HOST", "").endswith("/glb-review/docker.sock"),
            "Select the isolated glb-review VM")
    cfg = config()
    require((work / "runtime/bin/harbor").is_file(), "Missing Harbor")
    require((work / "upstream/geb/cli.py").is_file(), "Missing original harness")
    if not args.execute:
        print(json.dumps(cfg, indent=2))
        return

    key = os.environ["OPENAI_API_KEY"]
    require(bool(key), "Empty model credential")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("OPENAI_", "CODEX_", "PYTHONPATH"))}
    run.mkdir(exist_ok=True, mode=0o700)
    if not (run / "config.json").exists():
        save(run / "config.json", cfg)
    require(read(run / "config.json") == cfg, "Changed launch configuration")
    checker = [sys.executable, "-m", "gamelogicbench.paired"]
    inputs = [str(dataset), "--run", str(run), "--stage", args.stage,
              "--checked-pilot", str(work / "experiment/pilot")]
    subprocess.run(checker + ["begin"] + inputs, check=True, env=env)
    lock = read(stage / "start.json")["lock"]
    halt = Event()

    def trial(task, side):
        require(shutil.disk_usage(work).free > 4 * 1024**3, "Low disk space")
        require(image_id() == cfg["image_digest"], "Runtime image changed")
        runner = original if side == "original" else harbor
        with (stage / f"{task}.{side}.log").open("x") as log:
            runner(work, stage, task, log, key, env)
        cells = read(dataset / task / "tests/private/evaluation.json")["cells"]
        record = collect(stage, task, side, cells, lock)
        print(args.stage, task, side, record["reward"], flush=True)

    def pair(task):
        if halt.is_set():
            return
        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(trial, task, side) for side in SIDES]
            for f in as_completed(futures):
                if f.exception():
                    halt.set()
                f.result()

    with ThreadPoolExecutor(7) as pool:
        list(pool.map(pair, STAGES[args.stage]))
    subprocess.run(checker + ["check"] + inputs, check=True, env=env)
    subprocess.run([sys.executable, str(ADAPTER / "validation/check_rollouts.py"),
                    str(stage)], check=True, env=env)


if __name__ == "__main__":
    main()
