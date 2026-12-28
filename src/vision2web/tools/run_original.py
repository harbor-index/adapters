"""Run one independent Vision2Web repetition with the pinned native inference and evaluator."""

import argparse
import asyncio
import contextlib
import fcntl
import hashlib
import json
import logging
import math
import os
import re
import runpy
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

ADAPTER = Path(__file__).resolve().parents[1]
PACKAGE = ADAPTER / "src/vision2web"
MANIFEST = PACKAGE / "data/parity_subset.json"
FRAMEWORK = "claude_code"
DEPLOY_TIMEOUT = "Service failed to start: port 3000 not available"
NO_START = "Agent completed but start.sh was not generated"
# Same coding-only overrides as run_vision2web_parity.yaml. The GUI judge keeps
# upstream's defaults even though it also invokes Claude Code.
CODING_ENV = {"API_TIMEOUT_MS": "720000", "CLAUDE_CODE_EFFORT_LEVEL": "low"}


def configure_coding_agent(adapter):
    build = adapter.build_claude_code_env

    def coding_env(**kwargs):
        return {**build(**kwargs), **CODING_ENV}

    adapter.build_claude_code_env = coding_env


def completed_session(events):
    results = [e for e in events if isinstance(e, dict) and e.get("type") == "result"]
    return (
        len(results) == 1
        and results[0].get("subtype") == "success"
        and results[0].get("is_error") is False
        and results[0].get("api_error_status") is None
        and results[0].get("terminal_reason") != "rapid_refill_breaker"
    )


def stopped_on_context_refill(result):
    """Recognize the Claude Code context guard independently of API or transport errors."""
    terminals = [
        e
        for e in result.get("conversation", [])
        if isinstance(e, dict) and e.get("type") == "result"
    ]
    if len(terminals) != 1:
        return False
    event = terminals[0]
    return (
        result.get("status") == "failed"
        and result.get("error") == "Claude Code exited with code 1"
        and event.get("subtype") == "success"
        and event.get("is_error") is True
        and event.get("terminal_reason") == "rapid_refill_breaker"
        and "api_error_status" in event
        and event["api_error_status"] is None
    )


class TrialFailure(RuntimeError):
    """Safe, public diagnostic describing an incomplete native trial."""

    def __init__(self, message, category="verifier_runtime"):
        super().__init__(message)
        self.category = category


def read_json(path):
    return json.loads(path.read_text())


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def task_selection(manifest, split, requested):
    groups = {
        "parity": [row["id"] for row in manifest["tasks"]],
        "historical-10": [row["id"] for row in manifest["tasks"]],
        "pilot": manifest["pilot_ids"],
        "references": manifest["reference_calibration_ids"],
    }
    group = groups[split]
    ids = requested or group
    if set(ids) - set(group) or len(ids) != len(set(ids)) or not ids:
        raise ValueError("Select distinct task IDs from the selected frozen split")
    for task_id in ids:
        if not re.fullmatch(r"(webpage|frontend|website)/[A-Za-z0-9_-]+", task_id):
            raise ValueError("Invalid task ID in manifest")
    return ids


def check_source(source, manifest):
    checks = read_json(PACKAGE / "data/upstream-files.json")
    if checks["revision"] != manifest["upstream_revision"]:
        raise ValueError("Source revision differs between manifests")
    for relative, expected in checks["files"].items():
        path = source / relative
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing pinned source file: {relative}")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"Changed pinned source file: {relative}")


def check_inputs(dataset_dir, ids):
    # Loading the adapter package here would shadow upstream's package of the same name.
    verify = runpy.run_path(str(PACKAGE / "input_files.py"))["verified_files"]
    for task_id in ids:
        verify(dataset_dir / task_id, task_id)


def native_config(args, ids, env):
    from vision2web.core.config import Config

    def required(name):
        if not env.get(name):
            raise ValueError(f"Missing environment setting: {name}")
        return env[name]

    if env.get("VISION2WEB_ENABLE_MODEL_GRADING") != "1":
        raise ValueError("Set VISION2WEB_ENABLE_MODEL_GRADING=1 to enable paid evaluation")
    config = Config()
    config.datasets_dir = args.dataset_dir.resolve()
    config.results_dir = args.output_dir.resolve() / "results"
    config.sandbox.image = args.runtime_image
    config.inference.model = env.get("ANTHROPIC_MODEL") or "deepseek-v4.1-flash"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", config.inference.model):
        raise ValueError("Use a gateway model ID without a provider or path prefix")
    config.inference.timeout = args.timeout
    config.inference.max_workers = 1
    if not args.candidate_dir:
        config.inference.api_key = required("ANTHROPIC_AUTH_TOKEN")
        config.inference.base_url = required("ANTHROPIC_BASE_URL")
    config.evaluation.api_key = required("VISION2WEB_VISUAL_API_KEY")
    config.evaluation.base_url = required("VISION2WEB_VISUAL_BASE_URL")
    config.evaluation.visual_model = env.get("VISION2WEB_VISUAL_MODEL") or "gemini-3.1-pro-preview"
    config.evaluation.functional_model = (
        env.get("VISION2WEB_FUNCTIONAL_MODEL") or "claude-sonnet-4-6"
    )
    if any(not task_id.startswith("webpage/") for task_id in ids):
        config.evaluation.functional_api_key = required("VISION2WEB_FUNCTIONAL_API_KEY")
        config.evaluation.functional_base_url = required("VISION2WEB_FUNCTIONAL_BASE_URL")
    return config


async def image_id(image):
    proc = await asyncio.create_subprocess_exec(
        "docker",
        "image",
        "inspect",
        "--format",
        "{{.Id}}",
        image,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    stdout, _ = await proc.communicate()
    digest = stdout.decode().strip()
    if proc.returncode or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise TrialFailure("Native runtime image is unavailable", "configuration")
    return digest


def set_limits(manager, memory_mb, cpus):
    # Native Docker already supports a memory/swap limit. Apply CPU limits before the
    # native start() to leave its Docker image, entry point, workspace and agent intact.
    manager.memory_limit = f"{memory_mb}m"
    native_start = manager.start_container

    async def start(workspace):
        container_id = manager.get_container_id(workspace)
        if not container_id:
            raise TrialFailure("Native container was not created")
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "update",
            "--cpus",
            str(cpus),
            container_id,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        if await proc.wait():
            raise TrialFailure("Could not apply native container CPU limit")
        if not await native_start(workspace):
            raise TrialFailure("Could not start native container")
        return True

    manager.start_container = start


# The native evaluator launches "bash start.sh" as root in /workspace. A one-shot
# launcher inside its disposable evaluation container restores the exact submitted
# file before starting it. Both the agent's workspace and the host export stay intact.
PREPARE_EVALUATION = """set -eu
if ! id website >/dev/null 2>&1; then useradd --create-home --uid 1000 website; fi
test "$(id -u website)" = 1000
test "$(getent passwd website | cut -d: -f6)" = /home/website
cd /workspace
test -f start.sh
chown -hR website:website .
chown root:root .
chmod 1777 .
rm -rf -- test_results .playwright-cli
install -d -m 0700 test_results .playwright-cli /run/vision2web-launch /logs/verifier/qa
mv -- start.sh /run/vision2web-launch/start.sh
cat >start.sh <<'LAUNCH'
set -eu
mv -f -- /run/vision2web-launch/start.sh /workspace/start.sh
exec runuser -u website -- env -i HOME=/home/website \
    NPM_CONFIG_PREFIX=/home/website/.local \
    PATH=/home/website/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    LANG=en_US.UTF-8 TZ=UTC bash start.sh
LAUNCH
chmod 0700 start.sh
"""


async def bounded_readiness(container_id, port=3000, timeout=600):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while (remaining := deadline - loop.time()) > 0:
        probe_timeout = max(0.001, min(5, remaining))
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "exec",
            container_id,
            "curl",
            "-s",
            "--noproxy",
            "*",
            "--max-time",
            f"{probe_timeout:.3f}",
            f"http://localhost:{port}",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), probe_timeout + 1)
        except TimeoutError:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            raise TrialFailure("Readiness probe could not finish", "workflow_runner") from None
        if proc.returncode == 0 and stdout.strip():
            return True
        if proc.returncode in (125, 126, 127):
            raise TrialFailure("Could not run the readiness probe", "workflow_runner")
        await asyncio.sleep(max(0, min(3, deadline - loop.time())))
    return False


def match_website_deployment(evaluator):
    manager = evaluator.sandbox_manager
    native_start = manager.start_container

    async def start(workspace):
        if not await native_start(workspace):
            raise TrialFailure("Could not start native evaluation container", "workspace_transfer")
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "exec",
            "-i",
            manager.get_container_id(workspace),
            "sh",
            "-s",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.communicate(PREPARE_EVALUATION.encode())
        if proc.returncode:
            raise TrialFailure("Could not isolate the native website process", "workspace_transfer")
        return True

    manager.start_container = start
    evaluator._wait_for_port = bounded_readiness


@contextlib.contextmanager
def judge_working_directory(tester_module):
    """Match Harbor's neutral judge cwd without changing the agent, prompt or output paths."""
    original = tester_module.asyncio

    async def invoke(*command, **kwargs):
        if command[:2] == ("docker", "exec"):
            if command[2:4] != ("-w", "/workspace"):
                raise TrialFailure("Unexpected upstream judge command", "workflow_runner")
            command = (*command[:3], "/logs/verifier/qa", *command[4:])
            if command[-3:-1] == ("bash", "-c") and "playwright-cli screenshot " in command[-1]:
                # Separate per-page capture failure from a browser setup failure.
                # No change to the upstream commands, prompts or collected files.
                command = (*command[:-1], command[-1].replace(" || rc=1", " || rc=42"))
        return await original.create_subprocess_exec(*command, **kwargs)

    # Scope the substitution to the pinned FunctionalTester, never the shared event loop.
    tester_module.asyncio = SimpleNamespace(
        create_subprocess_exec=invoke, subprocess=original.subprocess
    )
    try:
        yield
    finally:
        tester_module.asyncio = original


class WorkflowErrors(logging.Handler):
    """Upstream catches evaluator exceptions inside the workflow loop; retain only their category."""

    def __init__(self):
        super().__init__()
        self.failed = False

    def emit(self, record):
        if record.getMessage().startswith("Screenshot-only run exited with code 42;"):
            return
        if record.getMessage().startswith(
            (
                "Error in workflow ",
                "Claude Code exited with non-zero code ",
                "Failed to copy test_results from container:",
                "Screenshot-only run exited with code ",
                "Failed to process prototype ",
                "Prototype not found:",
            )
        ):
            self.failed = True


def redact_native_traces(inference, evaluator, secrets):
    # The original inference engine writes the CLI transcript and stderr as well as its result.
    # Retain these native artifacts, scrubbing the supplied credentials before persistence.
    original_logs, original_result = inference._save_logs, inference._save_result
    original_evaluation = evaluator._save_evaluation_result

    def clean(value):
        if isinstance(value, str):
            for secret in secrets:
                value = value.replace(secret, "[redacted]")
        elif isinstance(value, list):
            return [clean(item) for item in value]
        elif isinstance(value, dict):
            return {key: clean(item) for key, item in value.items()}
        return value

    inference._save_logs = lambda workspace, logs: original_logs(workspace, clean(logs))
    inference._save_result = lambda workspace, result: original_result(workspace, clean(result))
    evaluator._save_evaluation_result = lambda result: original_evaluation(clean(result))


def copy_candidate(source, destination):
    if not (source / "start.sh").is_file():
        raise ValueError(f"Candidate has no start.sh: {source}")
    for path in source.rglob("*"):
        if path.is_symlink() and (
            path.readlink().is_absolute() or not path.resolve().is_relative_to(source.resolve())
        ):
            raise ValueError(f"Candidate contains an external symlink: {path.relative_to(source)}")

    def ignore(directory, names):
        if Path(directory) == source:
            return set(names) & {"test_results", "evaluation_result.json", ".playwright-cli"}
        return set()

    shutil.copytree(source, destination, dirs_exist_ok=True, symlinks=True, ignore=ignore)


def checked_json(path, category):
    try:
        return read_json(path)
    except (OSError, ValueError):
        raise TrialFailure(f"Missing or unreadable judge artifact: {path.name}", category) from None


def observe_visual(evaluator, observations):
    original = evaluator.visual_scorer.score_all_prototypes

    async def score(**kwargs):
        returned = await original(**kwargs)
        observations[kwargs["workflow_idx"]] = (
            {k for k, buf in kwargs["actual_pages"].items() if buf},
            returned,
        )
        return returned

    evaluator.visual_scorer.score_all_prototypes = score


def validate_scores(workspace, workflows, observations):
    root = workspace / "test_results"
    events = []
    for index, workflow in enumerate(workflows):
        if index not in observations:
            raise TrialFailure("Workflow scoring was not invoked", "workflow_runner")
        seen, returned = observations[index]
        missing, blocked = [], []
        for i in range(len(workflow.get("content", []))):
            case = root / f"workflow_{index}/test_case_{i}/result.json"
            try:
                case.stat()
            except FileNotFoundError:
                blocked.append(i)
                continue
            data = checked_json(case, "functional_evidence")
            if not isinstance(data, dict) or data.get("result") not in ("Pass", "Fail", "Blocked"):
                raise TrialFailure("Invalid GUI judge result", "functional_evidence")
        names = workflow.get("prototype", {})
        for name in names:
            image = root / "prototypes" / f"{name}_actual.png"
            if name not in seen:
                if name in returned or (root / "prototypes" / f"{name}_scores.json").exists():
                    raise TrialFailure("Score without captured checkpoint", "visual_evidence")
                missing.append(name)
                continue
            if not image.is_file() or not image.stat().st_size:
                raise TrialFailure("Lost checkpoint screenshot", "missing_screenshot")
            items = checked_json(root / "prototypes" / f"{name}_scores.json", "visual_evidence")
            if not isinstance(items, list) or not items or items != returned.get(name):
                raise TrialFailure("Incomplete visual judge output", "visual_evidence")
            for item in items:
                value = item.get("score") if isinstance(item, dict) else None
                if (
                    type(value) not in (int, float)
                    or not 0 <= value <= 1
                    or not math.isfinite(value)
                ):
                    raise TrialFailure("Invalid visual component score", "visual_evidence")
        events.append(
            {
                "workflow": index,
                "captured": sorted(seen),
                "scored": sorted(returned),
                "missing_captures": sorted(missing),
                "missing_verdicts_blocked": blocked,
            }
        )
    return events


async def generate_project(inference, project):
    # The pinned engine logs success even when its final copy returns False.
    # Require positive confirmation before grading the exported workspace.
    manager = inference.sandbox_manager
    copy = manager.copy_from_container
    transfers = []

    async def checked_copy(*args, **kwargs):
        ok = await copy(*args, **kwargs)
        if kwargs.get("container_path") == "/workspace":
            transfers.append(ok is True)
        return ok

    manager.copy_from_container = checked_copy
    try:
        result = await inference.run_single_project(project)
    finally:
        manager.copy_from_container = copy
    if transfers != [True]:
        raise TrialFailure("Unconfirmed native workspace transfer", "workspace_transfer")
    return result


async def run_task(
    task_id, project, config, inference, evaluator, analyzer, args, errors, observed
):
    level, name = task_id.split("/")
    observed.clear()
    workspace = inference._get_project_workspace(project)
    deadline = None
    stopped = False
    if args.candidate_dir:
        inference._copy_project_files(project, workspace)
        copy_candidate(args.candidate_dir.resolve() / task_id, workspace)
    else:
        result = await generate_project(inference, project)
        stopped = stopped_on_context_refill(result)
        if result.get("status") == "timeout":
            # The native evaluation CLI discovers projects by their exported files.
            # Its coding deadline is terminal and does not discard the workspace.
            check = runpy.run_path(str(PACKAGE / "generation_timeout.py"))["native_deadline"]
            try:
                deadline = check(result, args.timeout)
            except ValueError as exc:
                raise TrialFailure("Invalid generation timeout", "workflow_runner") from exc
        elif not stopped and (
            not completed_session(result.get("conversation", []))
            or (
                result.get("status") != "success"
                and (result.get("status") != "failed" or result.get("error") != NO_START)
            )
        ):
            raise TrialFailure("Native generation did not complete", "workflow_runner")
        if result.get("status") == "success" and not (workspace / "start.sh").is_file():
            raise TrialFailure("Native workspace transfer lost start.sh", "workspace_transfer")
    deployment = "missing_start_script"
    if (workspace / "start.sh").is_file():
        # Agent-created or previously collected grading outputs must never become judge evidence.
        for filename in ("test_results", "evaluation_result.json", ".playwright-cli"):
            path = workspace / filename
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif path.is_dir():
                shutil.rmtree(path)
        discovered = evaluator.discover_result_projects(
            config.results_dir, level, FRAMEWORK, config.inference.model
        )
        current = [row for row in discovered if row["name"] == name]
        if len(current) != 1:
            raise TrialFailure(
                "Native evaluator skipped the candidate (requires prototypes/ and start.sh)",
                "workspace_transfer",
            )
        errors.failed = False
        async with asyncio.timeout(args.timeout):
            evaluation = await evaluator.evaluate_single_project(current[0], project)
        if evaluation.get("status") == "success" and not errors.failed:
            deployment = "ready"
        elif evaluation.get("error") == DEPLOY_TIMEOUT:
            deployment = "service_not_ready"
        else:
            raise TrialFailure("Native evaluator or judge did not complete", "workflow_runner")
    success = deployment == "ready"
    events = (
        validate_scores(workspace, read_json(project.workflow_path), observed) if success else []
    )
    status = "graded" if success else "deployment_failed"
    metric_args = (workspace, level, name, success, config.datasets_dir)
    record = {
        "id": task_id,
        "level": level,
        "status": status,
        "success": success,
        "deployment": deployment,
        "workflow_events": events,
        "prototypes": analyzer._get_prototype_scores(*metric_args),
        "function": analyzer._get_function_scores(*metric_args),
        "judge_models": {
            "VISUAL_MODEL": config.evaluation.visual_model,
            "FUNCTIONAL_MODEL": config.evaluation.functional_model,
        },
    }
    if deadline is not None:
        record["agent_termination"] = "agent_timeout"
        record["native_deadline"] = deadline
    elif stopped:
        # Upstream evaluates the final project even after a coding-agent stop.
        # In particular, an existing start.sh must go through normal deployment.
        record["agent_termination"] = "rapid_refill_breaker"
    return record


async def run(args):
    manifest = read_json(MANIFEST)
    ids = task_selection(manifest, args.split, args.task_id)
    check_source(args.upstream_dir, manifest)
    check_inputs(args.dataset_dir, ids)
    # The adapter and upstream both use the top-level package name "vision2web".
    sys.path.insert(0, str(args.upstream_dir.resolve()))
    from vision2web.analyze.analyzer import ResultAnalyzer
    from vision2web.evaluation import functional_tester
    from vision2web.evaluation.engine import EvaluationEngine
    from vision2web.inference.adapters import claude_code
    from vision2web.inference.engine import InferenceEngine

    if not args.candidate_dir:
        configure_coding_agent(claude_code)
    config = native_config(args, ids, os.environ)
    if args.output_dir.exists():
        raise FileExistsError(f"Use a new output directory for each repetition: {args.output_dir}")
    config.sandbox.image = await image_id(args.runtime_image)
    inference, evaluator = InferenceEngine(config), EvaluationEngine(config)
    for engine in (inference, evaluator):
        set_limits(engine.sandbox_manager, args.memory_mb, args.cpus)
    match_website_deployment(evaluator)
    projects = {f"{p.task_type}/{p.name}": p for p in inference.dataset_manager.discover_projects()}
    if set(ids) - projects.keys():
        raise ValueError("Selected projects missing from native dataset discovery")
    if args.candidate_dir and any(not (args.candidate_dir / i / "start.sh").is_file() for i in ids):
        raise ValueError(
            "Candidate root must contain <level>/<name>/start.sh for every selected task"
        )
    redact_native_traces(
        inference,
        evaluator,
        [
            v
            for v in (
                config.inference.api_key,
                config.evaluation.api_key,
                config.evaluation.functional_api_key,
            )
            if v
        ],
    )
    args.output_dir.mkdir(parents=True, exist_ok=False)
    config.results_dir.mkdir()
    receipt = {
        "run_id": str(uuid4()),
        "mode": "frozen_candidate" if args.candidate_dir else "generation",
        "upstream_revision": manifest["upstream_revision"],
        "dataset_revision": manifest["dataset_revision"],
        "task_ids": ids,
        "runtime_image": args.runtime_image,
        "runtime_image_id": config.sandbox.image,
        "coding_model": config.inference.model,
        "coding_env_overrides": {} if args.candidate_dir else CODING_ENV,
        "visual_model": config.evaluation.visual_model,
        "functional_model": config.evaluation.functional_model,
        "memory_mb": args.memory_mb,
        "cpus": args.cpus,
        "timeout_sec": args.timeout,
        "website_user": "website (uid 1000)",
        "judge_working_directory": "/logs/verifier/qa",
        "readiness": {"deadline_sec": 600, "curl_max_sec": 5, "poll_sec": 3},
    }
    write_json(args.output_dir / "run.json", receipt)
    errors = WorkflowErrors()
    # Subprocess output and upstream exception strings may include arbitrary site/model content.
    # Emit only task IDs/statuses; native transcripts are stored privately for local inspection.
    logging.basicConfig(level=logging.INFO, handlers=[errors], force=True)
    analyzer = ResultAnalyzer()
    observed = {}
    observe_visual(evaluator, observed)
    # Pinned native copy-back interpolates its host path into a shell command without
    # quoting. A private, shell-safe alias also supports spaces in the user's output path.
    with (
        judge_working_directory(functional_tester),
        tempfile.TemporaryDirectory(prefix="vision2web-", dir="/tmp") as directory,
    ):
        alias = Path(directory) / "results"
        alias.symlink_to(config.results_dir, target_is_directory=True)
        config.results_dir = alias
        await run_selected(
            ids,
            projects,
            config,
            inference,
            evaluator,
            analyzer,
            args,
            errors,
            observed,
            receipt["run_id"],
        )


async def run_selected(
    ids, projects, config, inference, evaluator, analyzer, args, errors, observed, run_id
):
    for task_id in ids:
        target = args.output_dir / "metrics" / task_id
        try:
            record = await run_task(
                task_id,
                projects[task_id],
                config,
                inference,
                evaluator,
                analyzer,
                args,
                errors,
                observed,
            )
        except Exception as exc:  # noqa: BLE001 - native provider errors can contain credentials
            cause = str(exc) if isinstance(exc, TrialFailure) else type(exc).__name__
            write_json(
                target / "failure.json",
                {
                    "id": task_id,
                    "status": "infrastructure_error",
                    "category": exc.category
                    if isinstance(exc, TrialFailure)
                    else "verifier_runtime",
                    "reason": cause,
                },
            )
            raise TrialFailure(f"{task_id}: {cause}") from None
        write_json(target / "metrics.json", {**record, "run_id": run_id})
        print(f"{task_id}: {record['status']}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("upstream-dir", "dataset-dir", "output-dir"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--runtime-image", required=True)
    parser.add_argument("--candidate-dir", type=Path, help="Replay sources under <level>/<name>")
    parser.add_argument(
        "--split", choices=("pilot", "parity", "historical-10", "references"), default="pilot"
    )
    parser.add_argument(
        "--task-id", action="append", help="One or more IDs within the chosen split"
    )
    parser.add_argument("--cpus", type=float, default=2.0)
    parser.add_argument("--memory-mb", type=int, default=8192)
    parser.add_argument("--timeout", type=int, default=36000)
    args = parser.parse_args()
    if not math.isfinite(args.cpus) or min(args.cpus, args.memory_mb, args.timeout) <= 0:
        parser.error("Resource limits must be positive and finite")
    os.umask(0o077)
    # Native Docker container names are deterministic. Serialize runners using the same checkout.
    with contextlib.ExitStack() as stack:
        fd = os.open(args.upstream_dir, os.O_RDONLY)
        stack.callback(os.close, fd)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.exit(1, "Another native run is using this checkout\n")
        try:
            asyncio.run(run(args))
        except (TrialFailure, ValueError, FileExistsError) as exc:
            parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
