"""Run pinned 01-01 smoke, replay and recording sessions on one L4. No deployed services."""

from pathlib import Path
import modal
import os
import shlex

app = modal.App("robowild-keychain")
assets = modal.Volume.from_name("robowild-assets-01-01")
rev = "46ecbc348ae44e5399480493577f460fafdc24a8"
base = (
    modal.Image.from_registry("nvidia/cuda:12.8.1-devel-ubuntu24.04", add_python="3.12")
    .env(
        {
            "NVIDIA_DRIVER_CAPABILITIES": "all",
            "CUDA_HOME": "/usr/local/cuda-12.8",
            "DEBIAN_FRONTEND": "noninteractive",
            "UV_HTTP_TIMEOUT": "300",
            "UV_NO_CACHE": "1",
            "ASSETS_DIR": "/data/assets",
            "OMNI_KIT_ALLOW_ROOT": "1",
            "ROBOWILD_CHECKOUT": "/opt/rw/robowild",
            "TORCH_CUDA_ARCH_LIST": "8.9",
            "CUROBO_SOURCE": "/opt/rw/robowild/robowild-harness/third_party/curobo",
        }
    )
    .run_commands(
        "apt-get update && apt-get install -y --no-install-recommends git git-lfs cmake build-essential pkg-config curl ca-certificates unzip ffmpeg libgl1 libegl1 libvulkan1 libx11-xcb1 libxtst6 libxss1 libglu1-mesa libgomp1 vulkan-tools libxext6 libxrandr2 libxfixes3 libxcb-glx0 libxrender1 sudo",
        "python -m pip install uv==0.11.7",
        f"mkdir -p /opt/rw && cd /opt/rw && git clone https://github.com/xlang-ai/RoboWild.git robowild && git -C robowild checkout {rev}",
    )
)


# Split the pinned installer into cached layers. Assets are mounted at runtime.
def stage(start, end):
    return (
        "cd /opt/rw && cd robowild/scripts && "
        f"sed -n '1,44p;59,67p;{start},{end}p' install_simulator.sh > stage.sh && "
        "bash stage.sh /opt/rw"
    )


image = base.run_commands(stage(45, 69).replace("59,67p;", ""))
for start, end in [(71, 74), (75, 77), (78, 82), (83, 85)]:
    image = image.run_commands(stage(start, end))

image = image.run_commands("export UV_COMPILE_BYTECODE=0 && " + stage(87, 93))

image = image.run_commands(
    "apt-get update && apt-get install -y --no-install-recommends python3.12-venv libxt6t64 libxi6 libxmu6 libxinerama1 libxcursor1 libxcomposite1 libxdamage1 libxkbcommon0"
).env({"PYTHONUNBUFFERED": "1"})
# The Modal Python build links libpython relative to its executable. RoboWild
# copies that executable into a new venv, so use Ubuntu Python for the worker.
image = image.run_commands(
    "uv venv --python /usr/bin/python3.12 --seed /opt/worker && uv pip install --python /opt/worker/bin/python -e /opt/rw/robowild/robowild-harness setuptools==81.0.0",
).env({"WORKER_PYTHON": "/opt/worker/bin/python"})
preflight = """
from pathlib import Path
import subprocess
from robowild_harness.runtime.workspace import LimitedWorkspace
w=LimitedWorkspace(Path('/tmp/probe-workspace'))
w.initialize()
blank=Path('/tmp/empty-assets')
blank.mkdir()
try:
    w.provision(Path('/opt/worker/bin/python'),blank,{})
except subprocess.CalledProcessError as e:
    print(e.stderr.decode()[-2500:])
    raise
print('Worker workspace verified')
"""
image = image.run_commands(
    "/opt/rw/.venv/bin/python -c " + shlex.quote("exec(" + repr(preflight) + ")")
)
root = Path(__file__).resolve().parent
image = image.add_local_file(
    root / "src/robowild/task-template/tests/pilot.py", "/opt/rw/pilot.py"
).add_local_file(
    root / "src/robowild/task-template/tests/asset-revision", "/opt/rw/asset-revision"
)


@app.function(
    image=image.add_local_file(root / "src/robowild/tasks.json", "/opt/rw/tasks.json"),
    volumes={"/data": assets},
    gpu="L4",
    cpu=6,
    memory=32768,
    timeout=3650,
    scaledown_window=2,
    retries=0,
    max_containers=1,
)
def smoke(
    trajectory: bytes = b"", task: str = "01-01", robot: str = "Dexmate", *, eula: str
):
    import subprocess
    from pathlib import Path

    import json

    index = json.loads(Path("/opt/rw/tasks.json").read_text())
    setup = dict(task=task, robot=robot, limit=index[task]["limit"])
    Path("/opt/rw/setup.json").write_text(json.dumps(setup))
    if not Path(f"/data/assets/scenes/scene{task[:2]}/scene_split.yaml").is_file():
        raise FileNotFoundError(task)
    if eula != "YES":
        raise RuntimeError("Explicit NVIDIA license acceptance required on host")
    os.environ["OMNI_KIT_ACCEPT_EULA"] = eula
    subprocess.run(["vulkaninfo", "--summary"], check=True)
    os.environ["PATH"] = "/opt/rw/.venv/bin:" + os.environ["PATH"]
    run = Path("/tmp/keychain")
    args = ["smoke", str(run)]
    if trajectory:
        source = Path("/tmp/candidate.json")
        source.write_bytes(trajectory)
        args = ["replay", str(run), "--trajectory", str(source)]
    failed = None
    try:
        subprocess.run(
            ["/opt/rw/.venv/bin/python", "pilot.py", *args],
            cwd="/opt/rw",
            timeout=3500 if trajectory else 780,
            check=True,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        failed = type(exc).__name__
    finally:
        if not (run / "score.txt").exists():
            for log in (run / "evaluation/batch.json", run / "evaluation/report.json"):
                if log.exists():
                    print(log.read_text(errors="replace")[-4000:])
            for log in Path("/root/.nvidia-omniverse/logs").rglob("kit*.log"):
                print(log.read_text(errors="replace")[-1800:])
        for log in run.rglob("*.stderr.log"):
            print(log.read_text(errors="replace")[-2000:])
    files = [
        *run.glob("*.png"),
        *(
            run / "evaluation" / name
            for name in ("report.json", "manifest.json", "batch.json")
        ),
        run / "asset-revision",
        run / "score.txt",
        *run.glob("evaluation/runs/**/videos/*.mp4"),
    ]
    if failed:
        # Return diagnostics before raising locally. Never issue a score for
        # a partial motion even if the remote harness wrote one.
        evidence = {
            p.name: p.read_bytes()
            for p in files
            if p.is_file() and p.name != "score.txt"
        }
        evidence["failure.txt"] = failed.encode()
        for i, log in enumerate(run.rglob("*.stderr.log")):
            evidence[f"worker-{i}.txt"] = log.read_bytes()[-4000:]
        return evidence
    if not trajectory and not list(run.glob("after-*.png")):
        raise RuntimeError("Missing post-action frames")
    return {p.name: p.read_bytes() for p in files}


@app.local_entrypoint()
def main(
    out: str = "keychain-check",
    trajectory: str = "",
    task: str = "01-01",
    robot: str = "Dexmate",
):
    if os.environ.get("OMNI_KIT_ACCEPT_EULA") != "YES":
        raise SystemExit("Confirm the NVIDIA license before running")
    import json

    index = json.loads((root / "src/robowild/tasks.json").read_text())
    if task not in index or robot not in index[task]["robots"]:
        raise ValueError("Unknown RoboWild setup")
    candidate = Path(trajectory).read_bytes() if trajectory else b""
    if trajectory and not candidate:
        raise ValueError("Empty trajectory")
    if candidate and json.loads(candidate)["spec"] != dict(
        task=task, robot=robot, mode=index[task]["robots"][robot], seed=0, version=1
    ):
        raise ValueError("Candidate task mismatch")
    dest = Path(out)
    dest.mkdir(parents=True, exist_ok=False)
    import time

    ledger = dest / "attempt.json"
    info = {
        "task": task,
        "robot": robot,
        "mode": "replay" if candidate else "hold-smoke",
        "revision": rev,
        "asset_revision": (root / "src/robowild/task-template/tests/asset-revision")
        .read_text()
        .strip(),
        "start": time.time(),
        "status": "running",
    }
    if candidate:
        import hashlib

        info["trajectory_sha256"] = hashlib.sha256(candidate).hexdigest()
    ledger.write_text(json.dumps(info, indent=2))
    try:
        if candidate:
            (dest / "trajectory.json").write_bytes(candidate)
        for name, data in smoke.remote(
            candidate, task, robot, eula=os.environ["OMNI_KIT_ACCEPT_EULA"]
        ).items():
            (dest / Path(name).name).write_bytes(data)
        if (dest / "failure.txt").exists() or not (dest / "score.txt").exists():
            raise RuntimeError(f"Incomplete replay. Inspect diagnostics in {dest}")
        info["status"] = "completed"
    except BaseException as exc:
        info.update(status="incomplete", error=type(exc).__name__)
        raise
    finally:
        info["end"] = time.time()
        ledger.write_text(json.dumps(info, indent=2))


# This session starts only when the operator explicitly selects ::record.
@app.function(
    image=image.add_local_file(root / "manual.py", "/opt/rw/manual.py"),
    volumes={"/data": assets},
    gpu="L4",
    cpu=6,
    memory=32768,
    timeout=3600,
    scaledown_window=2,
    retries=0,
    max_containers=1,
)
def session(requests, replies, setup=None, *, eula: str):
    import json
    import subprocess
    import time
    import runpy

    transport = runpy.run_path("/opt/rw/manual.py")
    Session = transport["Session"]
    if eula != "YES":
        raise RuntimeError("Explicit NVIDIA license acceptance required on host")
    os.environ["OMNI_KIT_ACCEPT_EULA"] = eula
    os.environ["PATH"] = "/opt/rw/.venv/bin:" + os.environ["PATH"]
    if setup is not None:
        Path("/opt/rw/setup.json").write_text(json.dumps(setup))
    run = Path("/tmp/session")
    proc = subprocess.Popen(
        ["/opt/rw/.venv/bin/python", "pilot.py", "record", str(run)], cwd="/opt/rw"
    )
    try:
        while not (run / "scene.json").exists():
            if proc.poll() is not None:
                raise RuntimeError("Recorder stopped during initialization")
            time.sleep(1)
        s = Session(run)
        # The Modal entrypoint itself runs outside the harness virtualenv.
        subprocess.run(
            [
                "/opt/rw/.venv/bin/python",
                "-c",
                "import sys; from manual import export_prompts; export_prompts(sys.argv[1], int(sys.argv[2]))",
                str(run / "prompts.json"),
                str(len(s.scene["images"])),
            ],
            cwd="/opt/rw",
            check=True,
            timeout=90,
        )

        def send(result):
            frames = {}
            if not (run / "finished").exists() and s.scene:
                for key, prefix in (("images", "camera"), ("depth_frames", "depth")):
                    for i, frame in enumerate(s.scene.get(key, [])):
                        path = (s.workspace / frame["path"]).resolve()
                        if not path.is_relative_to(s.workspace.resolve()):
                            raise ValueError("Camera path outside robot workspace")
                        frames[f"{prefix}-{i}{path.suffix}"] = path.read_bytes()
                if "api" in result:
                    frames["prompts.json"] = (run / "prompts.json").read_bytes()
                    frames["public.tar.gz"] = transport["public_workspace"](s.workspace)
                    for filename in ("TASK.md", "AGENTS.md"):
                        source = s.workspace / filename
                        if source.is_file():
                            frames[source.name] = source.read_bytes()
            if (run / "trajectory.json").exists():
                frames["trajectory.json"] = (run / "trajectory.json").read_bytes()
            if isinstance(result, dict) and "reward" in result:
                frames["asset-revision"] = (run / "asset-revision").read_bytes()
                for name in ("manifest.json", "batch.json", "report.json"):
                    frames[name] = (run / "evaluation" / name).read_bytes()
            transport["send_packet"](replies, result, frames)

        send({"scene": s.scene, "api": (s.workspace / "API.md").read_text()})
        while True:
            (tool, kwargs), _ = transport["receive_packet"](requests, 300)
            result = s.call(tool, **kwargs)
            if tool in ("done", "agent_exit"):
                if proc.wait(timeout=180):
                    raise RuntimeError("Recording failed")
                send({"reward": int((run / "score.txt").read_text())})
                return
            send(result)
    finally:
        if proc.poll() is None:
            proc.terminate()


@app.local_entrypoint()
def record(
    out: str,
    check: bool = False,
    setup_name: str = "01-01-dexmate",
    bridge: bool = False,
):
    """Explicitly launch one live manual session with a five-minute idle timeout."""
    import code
    import queue
    from manual import receive_packet, send_packet

    if os.environ.get("OMNI_KIT_ACCEPT_EULA") != "YES":
        raise SystemExit("Confirm the NVIDIA license before running")
    dest = Path(out)
    dest.mkdir(parents=True, exist_ok=False)
    with modal.Queue.ephemeral() as requests, modal.Queue.ephemeral() as replies:
        import json

        catalog = json.loads(
            (Path(__file__).parent / "src/robowild/tasks.json").read_text()
        )
        setups = {
            task + "-" + robot.lower().replace("_", "-"): dict(
                task=task, robot=robot, limit=item["limit"]
            )
            for task, item in catalog.items()
            for robot in item["robots"]
        }
        job = session.spawn(
            requests,
            replies,
            setups[setup_name],
            eula=os.environ["OMNI_KIT_ACCEPT_EULA"],
        )

        def receive():
            while True:
                try:
                    result, files = receive_packet(replies, 5)
                    for name, data in files.items():
                        (dest / Path(name).name).write_bytes(data)
                    return result
                except queue.Empty:
                    try:
                        job.get(timeout=0)
                    except TimeoutError:
                        continue
                    raise RuntimeError("Session ended")

        finished = False

        def call(tool, **kwargs):
            nonlocal finished
            if finished:
                raise RuntimeError("Session ended")
            send_packet(requests, (tool, kwargs))
            result = receive()
            if tool in ("done", "agent_exit"):
                finished = True
                (dest / "reward.txt").write_text(str(result["reward"]))
            return result

        try:
            first = receive()
            (dest / "API.md").write_text(first["api"])
            (dest / "initial-scene.json").write_text(
                json.dumps(first["scene"], indent=2)
            )
            if bridge:
                from manual import serve

                serve(dest, call)
                return
            if check:
                hold = first["scene"]["hold_action"]
                result = call("step", actions=[hold])
                assert result["executed_steps"] == 1
                print("Recorder check", call("done"))
                assert json.loads((dest / "trajectory.json").read_text())[
                    "batches"
                ] == [[hold]]
                return
            code.interact(
                banner=f"Camera files and API.md in {dest}. Use scene, call('get_scene_state'), call('done').",
                local={"call": call, "scene": first["scene"]},
            )
        finally:
            if not finished:
                job.cancel(terminate_containers=True)


@app.function(
    image=image.add_local_file(
        root / "src/robowild/tasks.json", "/opt/rw/tasks.json"
    ).add_local_file(root / "offline/batch.py", "/opt/rw/batch.py"),
    volumes={"/data": assets},
    gpu="L40S",
    cpu=6,
    memory=32768,
    timeout=1550,
    scaledown_window=2,
    retries=0,
    max_containers=1,
)
def vector(files: dict, lanes: int, *, eula: str):
    import subprocess

    if eula != "YES":
        raise RuntimeError("Explicit NVIDIA license acceptance required on host")
    os.environ["OMNI_KIT_ACCEPT_EULA"] = eula
    os.environ["PATH"] = "/opt/rw/.venv/bin:" + os.environ["PATH"]
    run = Path("/tmp/shared")
    # Use the simulator's interpreter to run the same controller as on a GPU host.

    inputs = Path("/tmp/recordings")
    inputs.mkdir()
    for i, data in enumerate(files.values()):
        (inputs / f"{i}.json").write_bytes(data)
    subprocess.run(
        [
            "/opt/rw/.venv/bin/python",
            "batch.py",
            str(run),
            *map(str, sorted(inputs.glob("*.json"))),
            "--lanes",
            str(lanes),
            "--index",
            "/opt/rw/tasks.json",
            "--pilot",
            "/opt/rw/pilot.py",
        ],
        cwd="/opt/rw",
        check=True,
        timeout=1450,
    )
    return {
        p.name: p.read_bytes()
        for p in [
            run / "scores.json",
            *(
                run / "evaluation" / k
                for k in ("batch.json", "report.json", "manifest.json")
            ),
        ]
    }


@app.local_entrypoint()
def shared(recordings: str, out: str, lanes: int = 2):
    import json

    if os.environ.get("OMNI_KIT_ACCEPT_EULA") != "YES":
        raise SystemExit("Confirm the NVIDIA license before running")
    candidates = {}
    index = json.loads((root / "src/robowild/tasks.json").read_text())
    import runpy

    validate = runpy.run_path(str(root / "src/robowild/task-template/tests/pilot.py"))[
        "validate"
    ]
    groups = set()
    for f in sorted(Path(recordings).glob("*.json")):
        data = json.loads(f.read_text())
        task = data["spec"]["task"]
        robot = data["spec"]["robot"]
        entry = index[task]
        validate(
            data,
            dict(
                task=task, robot=robot, mode=entry["robots"][robot], seed=0, version=1
            ),
            entry["limit"],
        )
        if task in candidates:
            raise ValueError("Duplicate task")
        groups.add((robot, entry["limit"]))
        candidates[task] = f.read_bytes()
    if len(groups) != 1 or not 1 <= lanes <= len(candidates):
        raise ValueError(
            "Choose one robot and call budget, with at least one input per lane"
        )
    dest = Path(out)
    dest.mkdir(parents=True, exist_ok=False)
    for task, data in candidates.items():
        (dest / f"{task}.json").write_bytes(data)
    for name, data in vector.remote(
        candidates, lanes, eula=os.environ["OMNI_KIT_ACCEPT_EULA"]
    ).items():
        (dest / Path(name).name).write_bytes(data)
    print((dest / "scores.json").read_text())
