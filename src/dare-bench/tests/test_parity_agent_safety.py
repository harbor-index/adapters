"""The parity agent must not let model-chosen file names or outputs escape its sandbox."""

import asyncio
import os
import subprocess
from types import SimpleNamespace

import pytest

from dare_bench.sandbox_executor import open_regular_file


def test_only_regular_files_are_copied_back(tmp_path):
    (tmp_path / "out.csv").write_text("a\n1\n")
    secret = tmp_path.parent / f"{tmp_path.name}_secret.txt"
    secret.write_text("not for the model")
    (tmp_path / "link.csv").symlink_to(secret)
    (tmp_path / "subdir").mkdir()
    os.mkfifo(tmp_path / "pipe.csv")

    dir_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        me = os.getuid()
        produced = open_regular_file(dir_fd, "out.csv", me)
        assert produced is not None and produced.read() == b"a\n1\n"
        produced.close()
        for name in ("link.csv", "subdir", "pipe.csv", "missing.csv"):
            assert open_regular_file(dir_fd, name, me) is None, name
        assert open_regular_file(dir_fd, "out.csv", me + 1) is None  # someone else's file
    finally:
        os.close(dir_fd)


def test_file_name_with_shell_syntax_is_not_executed(tmp_path):
    pytest.importorskip("openai")
    pytest.importorskip("harbor")
    from dare_bench.dare_parity_agent import DAREBenchParityAgent

    async def run_locally(command, timeout_sec):
        proc = subprocess.run(["bash", "-c", command], cwd=tmp_path, capture_output=True, text=True)
        return SimpleNamespace(stdout=proc.stdout, stderr=proc.stderr, return_code=proc.returncode)

    environment = SimpleNamespace(exec=run_locally)
    # Passes upstream's basename check (no "/"), so only quoting keeps it from running.
    for name in ("x; touch pwned", "$(touch pwned)", "`touch pwned`", "x\ntouch pwned"):
        size = asyncio.run(DAREBenchParityAgent._file_size(None, environment, name))
        assert size is None
        assert not (tmp_path / "pwned").exists(), name
