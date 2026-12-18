"""Replay a Harbor submission using the pinned upstream TestPrism CLI."""

import errno
import json
import math
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

DATA = Path("/tests/data")
LOGS = Path("/logs/verifier")
TESTPRISM = Path("/opt/testprism")
DOCKER_DATA = Path("/var/lib/testprism-docker")
RUN_ID = "harbor-replay"
REWARD_FILES = ("reward.json", "reward.txt")
INFRASTRUCTURE_FAILURES = {
    "docker_build_error", "docker_startup_error", "docker_container_not_ready",
    "terminal_dependency_missing", "tmux_session_start_failed",
}


class InvalidSubmission(ValueError):
    pass


def stage_submission(workdir: Path, destination: Path) -> bool:
    source = workdir / "agent-tests"
    if source.is_symlink() or (source.exists() and not source.is_dir()):
        raise InvalidSubmission("agent-tests must be a directory")
    if not source.is_dir():
        return False
    source = source.resolve()
    for path in source.rglob("*"):
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            try:
                target = path.resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                raise InvalidSubmission(f"unresolvable submission link: {path.relative_to(source)}") from exc
            if path.readlink().is_absolute() or not target.is_relative_to(source):
                raise InvalidSubmission(f"submission link escapes agent-tests: {path.relative_to(source)}")
        elif not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
            raise InvalidSubmission(f"unsupported submission file type: {path.relative_to(source)}")
    if not (source / "run-tests.sh").is_file():
        return False
    shutil.copytree(source, destination, symlinks=True)
    return True


def task_relative_path(key: str) -> PurePosixPath:
    relative = PurePosixPath(key)
    if (relative.is_absolute() or len(relative.parts) != 2 or relative.as_posix() != key
            or ".." in relative.parts or "\\" in key or any(ord(char) < 32 for char in key)):
        raise ValueError(f"Invalid TestPrism key: {key!r}")
    return relative


def stage_task(key: str) -> tuple[Path, Path]:
    relative = task_relative_path(key)
    # Upstream testprism/harness/{gold,entry}_coverage_applicability.py resolves JSONL files here.
    dataset = TESTPRISM / "verified_tasks/test-hardest-500"
    task = dataset / relative
    if task.exists():
        shutil.rmtree(task)
    shutil.copytree(DATA / "tasks" / relative, task, symlinks=True)
    for path in (DATA / "coverage").glob("*.jsonl"):
        shutil.copyfile(path, dataset / path.name)
    return dataset, task


def prepare_cgroup_v2(root=Path("/sys/fs/cgroup"), membership=Path("/proc/self/cgroup")):
    controllers_path = root / "cgroup.controllers"
    if not controllers_path.is_file():
        raise RuntimeError("the verifier requires cgroup v2")

    group_type = root / "cgroup.type"
    if (not group_type.is_file() or group_type.read_text().strip() != "domain"
            or "0::/" not in membership.read_text().splitlines()):
        raise RuntimeError("the verifier requires a private cgroup v2 domain")
    controllers = controllers_path.read_text().split()
    if not controllers:
        raise RuntimeError("no cgroup v2 controllers were delegated to the verifier")

    # As in Moby's DinD wrapper, move control processes into a leaf so the
    # delegation root can enable controllers for the inner Docker containers.
    control_group = root / "testprism-control"
    control_group.mkdir(exist_ok=True)
    destination = control_group / "cgroup.procs"
    enable = " ".join(f"+{controller}" for controller in controllers)
    deadline = time.monotonic() + 5
    while True:
        for pid in (root / "cgroup.procs").read_text().split():
            try:
                destination.write_text(pid)
            except ProcessLookupError:
                continue
        try:
            (root / "cgroup.subtree_control").write_text(enable)
            return
        except OSError as exc:
            if exc.errno != errno.EBUSY or time.monotonic() >= deadline:
                raise RuntimeError("could not enable nested verifier cgroup v2 controllers") from exc
            time.sleep(0.05)


@contextmanager
def docker_daemon(runtime):
    outer_socket = Path("/var/run/docker.sock")
    if outer_socket.exists() or outer_socket.is_symlink():
        raise RuntimeError("unexpected Docker socket in verifier environment")
    prepare_cgroup_v2()

    for name in ("DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "BUILDX_BUILDER"):
        os.environ.pop(name, None)
    cli_config = runtime / "docker-config"
    cli_config.mkdir()
    os.environ["DOCKER_CONFIG"] = str(cli_config)
    os.environ["DOCKER_HOST"] = f"unix://{runtime / 'docker.sock'}"
    config = runtime / "daemon.json"
    daemon_config: dict[str, object] = {}
    registry = os.environ.get("TESTPRISM_PREBUILT_IMAGE_REGISTRY", "").strip().rstrip("/")
    if registry and os.environ.get("TESTPRISM_PREBUILT_IMAGE_INSECURE", "").strip().lower() in {"1", "true", "yes"}:
        daemon_config["insecure-registries"] = [registry.split("/", 1)[0]]
    config.write_text(json.dumps(daemon_config) + "\n", encoding="utf-8")

    with (tempfile.TemporaryDirectory(prefix="run-", dir=DOCKER_DATA) as storage,
          (LOGS / "dockerd.log").open("wb") as log):
        daemon = subprocess.Popen(
            [
                "dockerd",
                f"--config-file={config}",
                f"--host={os.environ['DOCKER_HOST']}",
                "--group=root",
                f"--data-root={storage}",
                f"--exec-root={runtime / 'exec'}",
                f"--pidfile={runtime / 'docker.pid'}",
                "--storage-driver=overlay2",
                "--shutdown-timeout=15",
            ],
            env={**os.environ, "container": "docker"},
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if daemon.poll() is not None:
                    raise RuntimeError(f"private Docker daemon exited with status {daemon.returncode}")
                try:
                    probe = subprocess.run(
                        ["docker", "info"], stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, timeout=3, check=False,
                    )
                    if probe.returncode == 0:
                        break
                except subprocess.TimeoutExpired:
                    pass
                time.sleep(0.25)
            else:
                raise RuntimeError("private Docker daemon did not become ready")
            yield
        finally:
            if daemon.poll() is None:
                daemon.terminate()
                try:
                    daemon.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    daemon.kill()
                    daemon.wait()


def load_prebuilt_image(image_name: str) -> bool:
    registry = os.environ.get("TESTPRISM_PREBUILT_IMAGE_REGISTRY", "").strip().rstrip("/")
    if not registry:
        return False
    remote = f"{registry}/{image_name}:latest"
    pull = subprocess.run(["docker", "pull", remote], check=False)
    if pull.returncode != 0:
        return False
    subprocess.run(["docker", "tag", remote, f"{image_name}:latest"], check=True)
    subprocess.run(
        ["docker", "rmi", remote],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    )
    return True


def build_task_image(task, key, workdir, scratch):
    from testprism.handlers.trial_handler import TrialHandler
    from testprism.terminal.docker_compose_manager import DockerComposeManager

    trial = TrialHandler("harbor-image", task, task_id=key)
    if PurePosixPath(trial.task.workdir or "/app") != PurePosixPath(workdir):
        raise ValueError(f"work directory disagrees with upstream TestPrism task {key}")
    if load_prebuilt_image(trial.client_image_name):
        print(f"TestPrism verifier: loaded prebuilt image {trial.client_image_name}", flush=True)
        return
    scratch.mkdir()
    # Native replay skips the regular agent build; use the same image name and Compose config.
    manager = DockerComposeManager(
        client_container_name=trial.client_container_name,
        client_image_name=trial.client_image_name,
        server_image_name=trial.server_image_name,
        docker_image_name_prefix=trial.docker_image_name_prefix,
        docker_compose_path=trial.task_paths.docker_compose_path,
        sessions_logs_path=scratch,
        agent_logs_path=scratch,
    )
    try:
        manager.build()
    finally:
        manager._cleanup_temp_files()


def run_testprism(dataset, key, submission, output):
    command = [
        str(TESTPRISM / ".venv/bin/tb"), "testbench", "run",
        "--dataset-path", str(dataset),
        "--task-id", key,
        "--patch-set-path", str(DATA / "patch_sets"),
        "--agent-tests-path", str(submission),
        "--output-path", str(output),
        "--run-id", RUN_ID,
        "--agent", "nop",
        "--n-concurrent", "1", "--n-attempts", "1",
        "--patch-concurrency", "1", "--no-rebuild",
    ]
    with (LOGS / "replay.log").open("wb") as log:
        process = subprocess.Popen(
            command, cwd=TESTPRISM, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            return process.wait()
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()


def preserve_trial(run: Path, key: str) -> dict:
    if (run / "run.log").is_file():
        shutil.copyfile(run / "run.log", LOGS / "testprism.log")
    results = list((run / task_relative_path(key)).glob("*/results.json"))
    if len(results) == 1:
        shutil.copyfile(results[0], LOGS / "trial.json")
        trial = json.loads(results[0].read_bytes())
    else:
        summary = run / "results.json"
        results = json.loads(summary.read_bytes())["results"] if not results and summary.is_file() else []
        if len(results) != 1:
            raise ValueError(f"Expected one upstream trial for {key}")
        trial = results[0]
        write_json(LOGS / "trial.json", trial)
    if trial["task_id"] != key:
        raise ValueError(f"Unexpected upstream trial for {trial['task_id']}")
    return trial


def _matches(patch: dict, status: str) -> bool:
    return patch.get("failure_mode") == "none" and patch.get("observed_status") == status


def compute_rewards(trial: dict) -> dict[str, float | int]:
    jsf = float(trial.get("is_resolved") is True)
    patches = trial.get("patch_results") or []
    gold_passed = any(p.get("patch_id") == "gold" and _matches(p, "passed") for p in patches)
    rewards = {"reward": jsf, "jsf": jsf, "rar": float(trial.get("baseline_detected") is True and gold_passed)}
    for metric, label, status in (("var", "oracle_valid", "passed"), ("irr", "oracle_invalid", "failed")):
        candidates = [p for p in patches if p.get("label") == label
                      and (metric == "irr" or p.get("patch_id") != "gold")]
        if candidates:
            rewards[metric] = sum(_matches(p, status) for p in candidates) / len(candidates)
    if "var" in rewards and "irr" in rewards:
        var, irr = rewards["var"], rewards["irr"]
        rewards["h"] = 2 * var * irr / (var + irr) if var + irr else 0.0

    for field, metric in (("gold_patch_coverage", "change_coverage"), ("entry_coverage", "entry_coverage")):
        coverage = trial.get(field)
        if not isinstance(coverage, dict) or coverage.get("status") != "collected":
            continue
        ratio = coverage.get("ratio")
        if type(ratio) in (int, float):
            try:
                number = float(ratio)
            except OverflowError:
                continue
            if math.isfinite(number):
                rewards[metric] = number
    return rewards


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def record_trial_result(trial: dict, status: str = "scored", **details) -> None:
    if status in {"missing_submission", "invalid_submission"}:
        rewards = dict.fromkeys(("reward", "jsf", "rar", "var", "irr", "h"), 0.0)
    else:
        failures = {trial.get("failure_mode")}
        failures.update(patch.get("failure_mode") for patch in trial.get("patch_results") or [])
        if infrastructure := failures & INFRASTRUCTURE_FAILURES:
            raise RuntimeError(f"Upstream replay infrastructure failure: {', '.join(sorted(infrastructure))}")
        if type(trial.get("is_resolved")) is not bool:
            raise RuntimeError(f"Upstream replay lacks a boolean verdict ({trial.get('failure_mode')})")
        rewards = compute_rewards(trial)
    write_json(LOGS / "diagnostic.json", {"status": status, **details})
    write_json(LOGS / "reward.json", rewards)
    (LOGS / "reward.txt").write_text(f"{int(rewards['jsf'])}\n", encoding="utf-8")
    print(f"TestPrism verifier: {status} (reward={rewards['reward']})", flush=True)


def replay() -> None:
    key = (DATA / "task_key").read_text(encoding="utf-8").removesuffix("\n")
    task_relative_path(key)
    workdir = Path((DATA / "workdir").read_text(encoding="utf-8").removesuffix("\n"))
    if not workdir.is_absolute() or ".." in workdir.parts:
        raise ValueError("Expected an absolute TestPrism workdir")
    with tempfile.TemporaryDirectory(prefix="testprism-") as temporary:
        scratch = Path(temporary)
        submission = scratch / "submission"
        try:
            staged = stage_submission(workdir, submission / "agent-tests")
        except InvalidSubmission as exc:
            record_trial_result({}, "invalid_submission", task_key=key, detail=str(exc))
            return
        if not staged:
            record_trial_result({}, "missing_submission", task_key=key,
                                detail=f"Missing {workdir / 'agent-tests/run-tests.sh'}")
            return

        dataset, task = stage_task(key)
        with (tempfile.TemporaryDirectory(prefix="testprism-", dir="/run") as runtime,
              docker_daemon(Path(runtime))):
            print(f"TestPrism verifier: building the upstream image for {key}", flush=True)
            build_task_image(task, key, workdir, scratch / "build-logs")
            output = scratch / "replay"
            exit_code = run_testprism(dataset, key, submission, output)
            trial = preserve_trial(output / RUN_ID, key)
    record_trial_result(trial, task_key=key, replay_exit_code=exit_code,
                        failure_mode=trial.get("failure_mode"), n_patch_errors=trial.get("n_patch_errors"))


def interrupted(signum, _frame):
    raise RuntimeError(f"Verifier interrupted by signal {signum}")


def main() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    for name in (*REWARD_FILES, "trial.json", "diagnostic.json",
                 "dockerd.log", "replay.log", "testprism.log"):
        (LOGS / name).unlink(missing_ok=True)
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        replay()
    except Exception as exc:
        for name in REWARD_FILES:
            (LOGS / name).unlink(missing_ok=True)
        write_json(LOGS / "diagnostic.json", {"status": "infrastructure_error", "detail": str(exc)})
        traceback.print_exc()
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
