"""Offline tests for the handoff between same-name generation and grading containers."""

import os
import subprocess
from pathlib import Path

import pytest

GUARD = Path(__file__).parents[1] / "tools/native-docker.sh"


def invoke(tmp_path, *args, busy=0, absolute=True):
    # No Docker daemon or model connection is used.
    cli = tmp_path / "Docker CLI"
    cli.write_text("""#!/bin/sh
set -eu
printf '%s\\n' "$*" >> calls
if [ "$1" = container ] && [ "$2" = inspect ]; then
    left=$(cat busy)
    if [ "$left" -gt 0 ]; then
        echo "$((left-1))" > busy
        exit 0
    fi
    exit 1
fi
printf '<%s>\\n' "$@"
exit 42
""")
    cli.chmod(0o700)
    wait = tmp_path / "sleep"
    wait.write_text('#!/bin/sh\ntest "$1" = 0.05\n')
    wait.chmod(0o700)
    (tmp_path / "busy").write_text(str(busy))
    log = tmp_path / "calls"
    result = subprocess.run(
        ["/bin/sh", GUARD, *args],
        check=False,
        capture_output=True,
        cwd=tmp_path,
        timeout=10,
        env={
            "PATH": str(tmp_path) + os.pathsep + os.defpath,
            "V2W_DOCKER_CLI": str(cli) if absolute else cli.name,
            "V2W_EXPECTED_NAME": "trial-123",
        },
        text=True,
    )
    return result, log.read_text().splitlines() if log.exists() else []


def test_name_handoff_waits_only_until_available(tmp_path):
    args = ("create", "--name", "trial-123", "--rm", "-v", "/path with space:/workspace", "image")
    result, calls = invoke(tmp_path, *args, busy=2)
    assert calls == ["container inspect --format {{.Id}} trial-123"] * 3 + [" ".join(args)]
    assert result.returncode == 42
    assert result.stdout.splitlines() == [f"<{x}>" for x in args]


@pytest.mark.parametrize(
    "args", [("create", "--name", "other"), ("version",), ("inspect", "trial-123")]
)
def test_unrelated_commands_unchanged(tmp_path, args):
    result, calls = invoke(tmp_path, *args, busy=30)
    assert calls == [" ".join(args)]
    assert result.returncode == 42


def test_persistent_collision_never_removes_or_reuses_container(tmp_path):
    result, calls = invoke(tmp_path, "create", "--name", "trial-123", busy=1000)
    assert result.returncode == 75
    assert len(calls) == 81
    assert set(calls) == {"container inspect --format {{.Id}} trial-123"}


def test_docker_path_must_be_absolute(tmp_path):
    result, calls = invoke(tmp_path, "version", absolute=False)
    assert result.returncode == 2
    assert calls == []
