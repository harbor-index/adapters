"""Draft verifier: clean deployment, unchanged upstream GUI/VLM prompts and scoring.

Capture-only mode never writes a reward. Model calls require explicit enablement
and separate judge credentials. Reference sites receive no judge environment.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import os
import pwd
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from metrics import task_reward

ROOT = Path(__file__).parent
WORKSPACE = Path("/workspace")
LOGS = Path("/logs/verifier")
RESULTS = LOGS / "evaluation"
QA = LOGS / "qa"
URL = "http://localhost:3000"


class VerificationError(RuntimeError):
    def __init__(self, category, message):
        super().__init__(message)
        self.category = category


def publish(path, text):
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temporary:
        temporary.write(text)
    os.replace(temporary.name, path)


def child_environment():
    names = (
        "HOME",
        "PATH",
        "LANG",
        "LC_ALL",
        "TZ",
        "TMPDIR",
        "PLAYWRIGHT_BROWSERS_PATH",
        "PLAYWRIGHT_MCP_SANDBOX",
        "SSL_CERT_FILE",
        "NODE_EXTRA_CA_CERTS",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "no_proxy",
    )
    return {name: os.environ[name] for name in names if name in os.environ}


def settings(task: dict) -> dict:
    if os.environ.get("VISION2WEB_ENABLE_MODEL_GRADING") != "1":
        raise VerificationError(
            "configuration",
            "Model grading is disabled. Coordinate judge access/oracle acceptance; "
            "set VISION2WEB_ENABLE_MODEL_GRADING=1 only for approved runs.",
        )
    result = {
        name: os.environ.get("VISION2WEB_" + name, "")
        for name in [
            "VISUAL_MODEL",
            "VISUAL_API_KEY",
            "VISUAL_BASE_URL",
            "FUNCTIONAL_MODEL",
            "FUNCTIONAL_API_KEY",
            "FUNCTIONAL_BASE_URL",
        ]
    }
    result["VISUAL_MODEL"] = result["VISUAL_MODEL"] or "gemini-3-pro-preview"
    result["FUNCTIONAL_MODEL"] = result["FUNCTIONAL_MODEL"] or "claude-sonnet-4-5-20250929"
    if not result["VISUAL_API_KEY"] or not result["VISUAL_BASE_URL"]:
        raise VerificationError(
            "configuration", "Set the visual judge key and OpenAI-compatible base URL explicitly"
        )
    if task["level"] != "webpage" and not result["FUNCTIONAL_API_KEY"]:
        raise VerificationError("configuration", "Set the functional judge key for L2/L3")
    return result


def clear_outputs():
    LOGS.mkdir(parents=True, exist_ok=True)
    LOGS.chmod(0o700)
    for name in (
        "reward.txt",
        "reward.json",
        "metrics.json",
        "failure.json",
        "capture.json",
        "deploy.log",
    ):
        (LOGS / name).unlink(missing_ok=True)
    for pattern in (
        "functional-*.stdout",
        "functional-*.stderr",
        "screenshot-*.stdout",
        "screenshot-*.stderr",
        "workflow-*-prompt.txt",
    ):
        for path in LOGS.glob(pattern):
            path.unlink()
    for name in ("evaluation", "qa"):
        path = LOGS / name
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.exists():
            shutil.rmtree(path)


def deploy() -> tuple[subprocess.Popen, object]:
    account = pwd.getpwnam("website")
    # Do not follow untrusted symlinks while changing ownership.
    for p in [WORKSPACE, *WORKSPACE.rglob("*")]:
        os.chown(p, account.pw_uid, account.pw_gid, follow_symlinks=False)
    log = (LOGS / "deploy.log").open("wb")
    # Fresh site process has a distinct UID and a minimal, credential-free environment.
    proc = subprocess.Popen(
        [
            "runuser",
            "-u",
            "website",
            "--",
            "env",
            "-i",
            "HOME=/home/website",
            # Keep global npm installs local to the unprivileged website user.
            "NPM_CONFIG_PREFIX=/home/website/.local",
            "PATH=/home/website/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "LANG=en_US.UTF-8",
            "TZ=UTC",
            "bash",
            "start.sh",
        ],
        cwd=WORKSPACE,
        env=child_environment(),
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    return proc, log


async def wait_for_port(timeout=600):
    deadline = time.monotonic() + timeout
    # A valid start.sh may fork a server and exit before the first HTTP response.
    while (remaining := deadline - time.monotonic()) > 0:
        probe_timeout = max(0.001, min(5, remaining))
        check = await asyncio.create_subprocess_exec(
            "curl",
            "-s",
            "--noproxy",
            "*",
            "--max-time",
            f"{probe_timeout:.3f}",
            URL,
            env=child_environment(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await check.communicate()
        if check.returncode == 0 and stdout.strip():
            return True
        await asyncio.sleep(max(0, min(3, deadline - time.monotonic())))
    return False


async def command(args, name, env=None, prompt=None):
    proc = await asyncio.create_subprocess_exec(
        *args,
        cwd=QA,
        env=child_environment() if env is None else env,
        stdin=asyncio.subprocess.PIPE if prompt is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate(None if prompt is None else prompt.encode())
    (LOGS / (name + ".stdout")).write_bytes(stdout)
    (LOGS / (name + ".stderr")).write_bytes(stderr)
    return proc.returncode


async def capture_static(workflow, index):
    resolution = workflow.get("resolution", {})
    width, height = resolution.get("width", 1024), resolution.get("height", 768)
    target = RESULTS / "test_results/prototypes"
    target.mkdir(parents=True, exist_ok=True)
    lines = [
        "rc=0",
        f"playwright-cli open {URL} || exit 1",
        f"playwright-cli resize {width} {height} || exit 1",
    ]
    for name, conf in workflow.get("prototype", {}).items():
        flag = "--full-page " if conf.get("fullpage", True) else ""
        filename = shlex.quote(str(target / (name + "_actual.png")))
        lines.append(f"playwright-cli screenshot {flag}--filename={filename} || rc=42")
    lines += ["playwright-cli close || true", "exit $rc"]
    return await command(["bash", "-c", "\n".join(lines)], f"screenshot-{index}")


async def evaluate(task, workflows, config):
    project = ROOT / "data" / task["level"] / task["task_name"]
    # The upstream analyzer enumerates the supplied JPGs. For example, 1daycloud
    # requests a Company screenshot but ships no company.jpg to score it against.
    designs = set(task["prototypes"])
    if {p.name for p in (project / "prototypes").glob("*.jpg") if p.is_file()} != designs:
        raise VerificationError("prototype_inventory", "Designs differ from the task manifest")

    # Import the original pinned package in the generated verifier, not the adapter package.
    sys.path.insert(0, str(ROOT / "upstream"))
    from vision2web.core.utils import build_claude_code_env
    from vision2web.evaluation.functional_tester import FunctionalTester
    from vision2web.evaluation.visual_scorer import VisualScorer

    tester = FunctionalTester(
        model=config["FUNCTIONAL_MODEL"],
        api_key=config["FUNCTIONAL_API_KEY"],
        base_url=config["FUNCTIONAL_BASE_URL"] or None,
    )
    visual = VisualScorer(
        api_key=config["VISUAL_API_KEY"],
        base_url=config["VISUAL_BASE_URL"],
        visual_model=config["VISUAL_MODEL"],
    )
    events = []
    for index, workflow in enumerate(workflows):
        # Names are shared across workflows in the upstream result layout. An old
        # screenshot cannot establish that the current checkpoint was reached.
        expected = workflow.get("prototype", {})
        for name in expected:
            for suffix in ("_actual.png", "_scores.json"):
                (RESULTS / "test_results/prototypes" / (name + suffix)).unlink(missing_ok=True)
        static = not workflow.get("content") and bool(expected)
        if static:
            code = await capture_static(workflow, index)
        else:
            prompt = tester._build_workflow_prompt(URL, workflow, index, str(RESULTS))
            (LOGS / f"workflow-{index}-prompt.txt").write_text(prompt)
            env = child_environment()
            env.update(
                {
                    k: str(v)
                    for k, v in build_claude_code_env(
                        config["FUNCTIONAL_BASE_URL"] or None,
                        config["FUNCTIONAL_API_KEY"],
                        config["FUNCTIONAL_MODEL"],
                    ).items()
                }
            )
            code = await command(
                [
                    "claude",
                    "--print",
                    "--model",
                    config["FUNCTIONAL_MODEL"],
                    "--dangerously-skip-permissions",
                ],
                f"functional-{index}",
                env,
                prompt,
            )
        # A failed screenshot after a successful open/resize keeps the default
        # prototype zero. Browser startup or a failed GUI runner is not a score.
        if code and not (static and code == 42):
            raise VerificationError("workflow_runner", f"Workflow {index} runner exited {code}")
        blocked = validate_functional_evidence(workflow, index)
        result = tester._collect_results(RESULTS, index, workflow)
        missing = sorted(name for name in expected if not result["screenshots"].get(name))
        scores = await visual.score_all_prototypes(
            workflow_item=workflow,
            workflow_idx=index,
            dataset_path=str(project),
            output_dir=RESULTS,
            actual_pages=result["screenshots"],
        )
        targets = [name for name in expected if name + ".jpg" in designs and name not in missing]
        if set(scores) - set(targets):
            raise VerificationError("visual_evidence", f"Workflow {index} returned extra scores")
        for name in targets:
            validate_visual_evidence(name, index, scores.get(name))
        events.append(
            {
                "workflow": index,
                "runner_exit": code,
                "missing_captures": missing,
                "missing_verdicts_blocked": blocked,
                "captured": list(result["screenshots"]),
                "scored": list(scores),
            }
        )
    return events


def validate_functional_evidence(workflow, index):
    blocked = []
    for case_index, _ in enumerate(workflow.get("content", [])):
        path = (
            RESULTS
            / "test_results"
            / f"workflow_{index}"
            / f"test_case_{case_index}"
            / "result.json"
        )
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError:
            # A successful GUI run may not reach every case. The pinned collector
            # reports Blocked and the analyzer leaves that case at zero.
            blocked.append(case_index)
            continue
        except (OSError, ValueError) as exc:
            raise VerificationError(
                "functional_evidence",
                f"Workflow {index}, case {case_index}: missing or unreadable verdict",
            ) from exc
        if not isinstance(data, dict) or data.get("result") not in ("Pass", "Fail", "Blocked"):
            raise VerificationError(
                "functional_evidence", f"Workflow {index}, case {case_index}: invalid verdict"
            )
    return blocked


def validate_visual_evidence(name, index, scores):
    # Require the exact artifacts the upstream analyzer will read. A scored component
    # with value 0 is valid; an empty response from the gateway is not a verdict.
    path = RESULTS / "test_results/prototypes" / f"{name}_scores.json"
    if not isinstance(scores, list) or not scores:
        raise VerificationError(
            "visual_evidence", f"Workflow {index}, prototype {name}: no component scores"
        )
    for component in scores:
        value = component.get("score") if isinstance(component, dict) else None
        if type(value) not in (int, float) or not 0 <= value <= 1 or not math.isfinite(value):
            raise VerificationError(
                "visual_evidence", f"Workflow {index}, prototype {name}: invalid component score"
            )
    try:
        persisted = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise VerificationError(
            "visual_evidence", f"Workflow {index}, prototype {name}: unreadable scores"
        ) from exc
    if persisted != scores:
        raise VerificationError(
            "visual_evidence", f"Workflow {index}, prototype {name}: stored scores differ"
        )


def read_original_scores(task, success):
    sys.path.insert(0, str(ROOT / "upstream"))
    from vision2web.analyze.analyzer import ResultAnalyzer

    scorer = ResultAnalyzer()
    args = (RESULTS, task["level"], task["task_name"], success, ROOT / "data")
    return {
        "id": task["id"],
        "level": task["level"],
        "success": success,
        "prototypes": scorer._get_prototype_scores(*args),
        "function": scorer._get_function_scores(*args),
    }


async def main(capture_only=False):
    clear_outputs()
    proc, log = None, None
    task_id = None
    try:
        task = json.loads((ROOT / "task.json").read_text())
        task_id = task.get("id")
        project = ROOT / "data" / task["level"] / task["task_name"]
        workflows = json.loads((project / "workflow.json").read_text())
        config = None if capture_only else settings(task)
        ROOT.chmod(0o700)
        for directory in (RESULTS, QA):
            directory.mkdir(mode=0o700)
        ready = False
        if (WORKSPACE / "start.sh").is_file():
            proc, log = deploy()
            ready = await wait_for_port()
            deployment = "ready" if ready else "service_not_ready"
        elif any(
            (WORKSPACE / "prototypes" / path.name).is_file()
            for path in (project / "prototypes").glob("*.jpg")
        ):
            deployment = "missing_start_script"
        else:
            # With neither a deliverable nor any known original input, a failed Harbor
            # workspace transfer cannot be distinguished from an empty submission here.
            raise VerificationError(
                "workspace_transfer",
                "No startup script or recognizable workspace inputs were delivered",
            )
        if capture_only:
            captures = []
            if ready:
                for index, wf in enumerate(workflows):
                    # Only nodes at initial page load can be captured without GUI actions.
                    initial = {
                        k: v
                        for k, v in wf.get("prototype", {}).items()
                        if not wf.get("content") or v.get("idx", 0) == 0
                    }
                    if initial:
                        code = await capture_static(
                            {**wf, "content": [], "prototype": initial}, index
                        )
                        captures.append(
                            {"workflow": index, "names": list(initial), "exit_code": code}
                        )
            receipt = {
                "mode": "capture-only",
                "task": task["id"],
                "deployed": ready,
                "captures": captures,
                "benchmark_reward": None,
                "model_calls": 0,
            }
            (LOGS / "capture.json").write_text(json.dumps(receipt, indent=2) + "\n")
            if not ready or any(c["exit_code"] for c in captures):
                raise RuntimeError("Capture-only deployment/screenshot failed; inspect logs")
            return
        events = await evaluate(task, workflows, config) if ready else []
        record = read_original_scores(task, ready)
        record["status"] = "graded" if ready else "deployment_failed"
        record["deployment"] = deployment
        record["workflow_events"] = events
        record["judge_models"] = {k: v for k, v in config.items() if k.endswith("_MODEL")}
        reward = task_reward(record)
        publish(LOGS / "metrics.json", json.dumps(record, indent=2) + "\n")
        publish(LOGS / "reward.txt", str(reward) + "\n")
    except Exception as exc:
        for filename in ["reward.txt", "reward.json", "metrics.json"]:
            (LOGS / filename).unlink(missing_ok=True)
        failure = {
            "id": task_id,
            "status": "infrastructure_error",
            "category": exc.category if isinstance(exc, VerificationError) else "verifier_runtime",
            "reason": str(exc) if isinstance(exc, VerificationError) else type(exc).__name__,
        }
        publish(LOGS / "failure.json", json.dumps(failure, indent=2) + "\n")
        raise
    finally:
        # All processes live in this disposable verifier container.
        if proc is not None and proc.poll() is None:
            proc.terminate()
        if log is not None:
            log.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-only", action="store_true")
    asyncio.run(main(parser.parse_args().capture_only))
