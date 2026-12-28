from __future__ import annotations

import argparse
import asyncio
import base64
import shlex
import tempfile
import time
from pathlib import Path
from typing import Any

import evaluate_docker as ed
import evaluate_modal as em

import run_agent as ra
from modal_relay import modal_relay

modal = em.modal
SCORE_IN = "/swe-rpg-input"
SCORE_OUT = "/swe-rpg-output"
ENV_FILE = "/tmp/swe-rpg-agent-env.sh"
INSTRUCTION_FILE = "/tmp/swe-rpg-instruction.md"
SHORT = 600


def memory_mb(text: str) -> int:
    text = text.strip().lower()
    if text.endswith("g"):
        return int(float(text[:-1]) * 1024)
    if text.endswith("m"):
        return int(float(text[:-1]))
    return int(text)


def image_from_dockerfile(text: str) -> Any:
    """Build a Modal image from Dockerfile text, as Harbor's Modal backend does."""
    context = tempfile.mkdtemp(prefix="swe-rpg-modal-")
    path = Path(context) / "Dockerfile"
    path.write_text(text, encoding="utf-8")
    return modal.Image.from_dockerfile(path, context_dir=context)


def create_sandbox(
    app: Any,
    image: Any,
    inst: dict[str, Any],
    args: argparse.Namespace,
    lifetime: int,
    *,
    offline: bool,
) -> Any:
    return modal.Sandbox.create(
        "sleep",
        "infinity",
        app=app,
        image=image,
        cpu=(float(args.cpus), float(args.cpus)),
        memory=memory_mb(args.memory),
        timeout=lifetime,
        idle_timeout=1200,
        outbound_domain_allowlist=[] if offline else None,
        outbound_cidr_allowlist=["127.0.0.1/32"] if offline else None,
        workdir=inst.get("working_dir") or "/testbed",
    )


def put_bytes(sandbox: Any, path: str, data: bytes) -> dict[str, Any]:
    """Upload a file byte for byte; patches can hold bytes that are not UTF-8."""
    encoded = base64.b64encode(data).decode("ascii")
    return em.sandbox_exec(
        sandbox, ["sh", "-c", f"base64 -d > {shlex.quote(path)}"], timeout=SHORT, input_text=encoded
    )


def get_bytes(sandbox: Any, path: str) -> bytes | None:
    result = em.sandbox_exec(
        sandbox,
        ["sh", "-c", f"test -f {shlex.quote(path)} && base64 {shlex.quote(path)} | tr -d '\\n'"],
        timeout=SHORT,
    )
    if result["exit_code"] != 0:
        return None
    return base64.b64decode(result["output"].strip())


def write_log(path: Path, result: dict[str, Any]) -> None:
    path.write_text(
        f"exit_code={result['exit_code']} timeout={result['timeout']} "
        f"elapsed_seconds={result.get('elapsed_seconds')}\n{result.get('output', '')}",
        encoding="utf-8",
    )


async def routed(box, command, timeout, dest):
    async with modal_relay(box, dest / "route.jsonl"):
        return await asyncio.to_thread(em.sandbox_exec, box, ["bash", "-c", command], timeout=timeout)


def run_agent(
    app: Any, inst: dict[str, Any], args: argparse.Namespace, out_dir: Path
) -> dict[str, Any]:
    """Run the agent in a prepared Sandbox and collect its patch."""
    logs = out_dir / "agent"
    logs.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {"agent_status": "error", "agent_seconds": 0.0, "patch_collected": False}
    dockerfile = ra.agent_dockerfile(inst, args.agent, args.claude_code_version)
    (out_dir / "agent.Dockerfile").write_text(dockerfile, encoding="utf-8")
    working_dir = inst.get("working_dir") or "/testbed"
    sandbox = None
    try:
        sandbox = create_sandbox(
            app, image_from_dockerfile(dockerfile), inst, args, args.agent_timeout + 1800, offline=True
        )
        em.sandbox_exec(
            sandbox, ["sh", "-c", f"mkdir -p {ra.CONTAINER_LOGS} /tmp/submission"], timeout=SHORT
        )
        started = time.monotonic()
        instruction = ra.build_instruction(inst)
        (out_dir / "instruction.md").write_text(instruction, encoding="utf-8")
        env = ra.agent_env(args.model)
        for pair in args.agent_env:
            key, _, value = pair.partition("=")
            env[key] = value
        put_bytes(sandbox, INSTRUCTION_FILE, instruction.encode("utf-8"))
        exports = "".join(f"export {key}={shlex.quote(value)}\n" for key, value in env.items())
        put_bytes(sandbox, ENV_FILE, exports.encode("utf-8"))
        command = (
            f". {ENV_FILE}; rm -f {ENV_FILE}; "
            f'CLAUDE_CODE_INSTRUCTION="$(cat {INSTRUCTION_FILE}; printf x)"; '
            'CLAUDE_CODE_INSTRUCTION="${CLAUDE_CODE_INSTRUCTION%x}"; export CLAUDE_CODE_INSTRUCTION; '
            f"rm -f {INSTRUCTION_FILE}; cd {shlex.quote(working_dir)}; " + ra.CLAUDE_COMMAND
        )

        run = asyncio.run(routed(sandbox, command, args.agent_timeout, out_dir))
        record["agent_status"] = (
            "timeout"
            if run["timeout"]
            else "finished"
            if run["exit_code"] == 0
            else f"exit_{run['exit_code']}"
        )
        transcript = get_bytes(sandbox, f"{ra.CONTAINER_LOGS}/claude-code.txt")
        if transcript is not None:
            (logs / "claude-code.txt").write_bytes(transcript)
        record["agent_seconds"] = round(time.monotonic() - started, 1)

        collected = em.sandbox_exec(
            sandbox,
            [
                "bash",
                "-c",
                f"mkdir -p /tmp/submission && cd {shlex.quote(working_dir)} && git add -A && "
                f"git diff --cached --binary refs/task/start > {ra.SUBMISSION}",
            ],
            timeout=SHORT,
        )
        write_log(out_dir / "collect.log", collected)
        if collected["exit_code"] == 0:
            patch = get_bytes(sandbox, ra.SUBMISSION)
            if patch is not None:
                (out_dir / "model.patch").write_bytes(patch)
                record["patch_collected"] = True
    finally:
        if sandbox is not None:
            sandbox.terminate()
    return record


def score(app: Any, inst: dict[str, Any], args: argparse.Namespace, out_dir: Path) -> dict[str, Any]:
    """Score out_dir/model.patch in a fresh Sandbox from the pinned image."""
    output_dir = out_dir / "score_output"
    output_dir.mkdir(parents=True, exist_ok=True)
    working_dir = inst.get("working_dir") or "/testbed"

    def command_file(commands):
        return (
            "#!/usr/bin/env bash\nset +e\n"
            + (
                " ; ".join(str(c) for c in commands)
                if " ; ".join(str(c) for c in commands).strip()
                else ":"
            )
            + "\n"
        )

    inputs = {
        "model.patch": (out_dir / "model.patch").read_bytes(),
        "test.patch": inst["test_patch"].encode("utf-8"),
        "test_files.txt": ("\n".join(ra.test_patch_files(inst["test_patch"])) + "\n").encode("utf-8"),
        "rebuild.sh": command_file(inst.get("rebuild_cmds", [])).encode("utf-8"),
        "test.sh": command_file(inst.get("test_cmds", [])).encode("utf-8"),
        "print.sh": command_file(inst.get("print_cmds", [])).encode("utf-8"),
        "run.sh": ra.SCORE_SCRIPT.encode("utf-8"),
    }
    dockerfile = f"FROM --platform={ra.PLATFORM} {inst['docker_image']}\n{ra.fixup_line(inst)}"
    sandbox = None
    timed_out = False
    stage_codes: dict[str, int] = {}
    print_output = ""
    try:
        sandbox = create_sandbox(
            app, image_from_dockerfile(dockerfile), inst, args, args.run_timeout + 1800, offline=False
        )
        em.sandbox_exec(
            sandbox,
            ["sh", "-c", f"rm -rf {SCORE_IN} {SCORE_OUT} && mkdir -p {SCORE_IN} {SCORE_OUT}"],
            timeout=SHORT,
        )
        for name, data in inputs.items():
            put_bytes(sandbox, f"{SCORE_IN}/{name}", data)
        run = em.sandbox_exec(
            sandbox,
            ["/bin/bash", f"{SCORE_IN}/run.sh", working_dir, inst["base_commit"]],
            timeout=args.run_timeout,
        )
        write_log(out_dir / "score_run.log", run)
        timed_out = bool(run["timeout"])
        for name in (
            "stage_exit_codes.tsv",
            "setup.log",
            "model_patch.log",
            "test_patch.log",
            "rebuild.log",
            "test.log",
            "print.log",
        ):
            data = get_bytes(sandbox, f"{SCORE_OUT}/{name}")
            if data is not None:
                (output_dir / name).write_bytes(data)
        stage_codes = ed.read_stage_codes(output_dir)
        print_path = output_dir / "print.log"
        if print_path.exists():
            print_output = print_path.read_text(encoding="utf-8", errors="replace")
    finally:
        if sandbox is not None:
            sandbox.terminate()
    return ra.judge(inst, stage_codes, print_output, timed_out, out_dir)
