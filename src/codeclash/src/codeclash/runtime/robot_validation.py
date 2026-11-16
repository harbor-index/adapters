"""Run native RobotRumble validation against a frozen source and trusted engine."""

import shlex
import subprocess
from types import SimpleNamespace

from . import submissions


# The pinned engine runs .js and .py through its embedded WASI interpreters.
# Only the selected robot's bytes reach this temporary directory. The runner and
# Wasmer cache stay in the referee, outside the contestant's editing environment.
_ONE_TURN = """
set -eu
umask 077
dir=$(mktemp -d /tmp/codeclash-robot.XXXXXXXXXX)
trap 'rm -rf -- "$dir"' EXIT
cd "$dir"
cat > "$1"
shift
status=0
(ulimit -f 8192; /usr/bin/timeout -k 1s 10s /workspace/rumblebot "$@" > result 2>&1) || status=$?
cat result
exit "$status"
"""


def _self_match(container_id, command, filename, content, timeout):
    args = shlex.split(command)
    if args[:3] != ["./rumblebot", "run", "term"] or args[-4:] != [
        filename,
        filename,
        "-t",
        "1",
    ]:
        raise ValueError("Unexpected native RobotRumble validation command")
    # Preserve the pinned CLI's match options. Never accept another robot,
    # runner mode, or shell command as an argument from the configuration.
    options = iter(args[3:-4])
    for option in options:
        if option in {
            "--raw",
            "--no-logs",
            "--blue-logs-only",
            "--red-logs-only",
            "--results-only",
        }:
            continue
        if (
            option in {"--game-mode", "--seed", "--turn-num", "-t"}
            and next(options, None) is not None
        ):
            continue
        raise ValueError(f"Unsupported RobotRumble validation option: {option!r}")
    if timeout != 10:
        raise ValueError("Unexpected native RobotRumble validation timeout")
    try:
        process = subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                container_id,
                "/bin/sh",
                "-c",
                _ONE_TURN,
                "robot-validation",
                filename,
                *args[1:],
            ],
            input=content,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=30,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            "Docker transport timed out during trusted RobotRumble validation"
        ) from error
    output = process.stdout.decode("utf-8", errors="replace")
    if process.returncode == 124:
        raise subprocess.TimeoutExpired(command, timeout)
    if process.returncode and not (
        process.returncode == 1 and "Some errors occurred:" in output
    ):
        raise RuntimeError(
            f"Trusted RobotRumble validation failed with exit {process.returncode}"
        )
    return {"returncode": process.returncode, "output": output}


def validate_frozen_robot(
    referee_environment, native_validate, read_source, on_select=None
):
    """Return the upstream verdict and, on acceptance, the exact source to stage.

    The caller passes the pinned referee environment and original bound native
    validate_code method. read_source returns regular bytes, or None for an
    absent file. Errors reading a file must propagate. on_select mirrors the
    native editor-visible entrypoint marker when requested by the caller.
    """
    container_id = submissions._container_id(referee_environment)
    selected = None
    ran_match = False

    def execute(command, *, timeout=None):
        nonlocal selected, ran_match
        for name in ("robot.js", "robot.py"):
            if command == f"test -f {name} && echo 'exists'":
                content = read_source(name)
                if content is None:
                    return {"returncode": 1, "output": ""}
                if (
                    not isinstance(content, bytes)
                    or len(content) > submissions.MAX_SOURCE_BYTES
                ):
                    raise ValueError("Invalid frozen RobotRumble source")
                selected = (name, content)
                return {"returncode": 0, "output": "exists\n"}
        if selected is None:
            raise ValueError("Native validation used a source before selecting one")
        name, content = selected
        if command == f'echo "{name}" > .codeclash_exec':
            if on_select is not None:
                on_select(name)
            return {"returncode": 0, "output": ""}
        if command == f"cat {name}":
            return {
                "returncode": 0,
                "output": content.decode("utf-8", errors="replace"),
            }
        result = _self_match(container_id, command, name, content, timeout)
        ran_match = True
        return result

    verdict = native_validate(
        SimpleNamespace(environment=SimpleNamespace(execute=execute))
    )
    if verdict[0] and not ran_match:
        raise RuntimeError("Native validation accepted without a trusted self-match")
    return verdict, selected if verdict[0] else None
