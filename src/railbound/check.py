import hashlib
import json
import os
import sys
import tomllib
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory

from railbound.adapter import upstream_modules


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    root = Path(sys.argv[1])
    tasks = sorted(root.glob("eh-*"))
    if len(tasks) != int(sys.argv[2]):
        raise ValueError("unexpected count")
    rows = []
    for task in tasks:
        tests = task / "tests"
        assert (
            tomllib.loads((task / "task.toml").read_text())["task"]["name"]
            == "railbound/" + task.name
        )
        assert sorted(p.name for p in (task / "environment").iterdir()) == [
            "Dockerfile",
            "board.png",
        ]
        assert (task / "environment/board.png").read_bytes().startswith(b"\x89PNG")
        row = {
            "task": task.name,
            "prompt_sha256": hashlib.sha256(
                (task / "instruction.md").read_bytes()
            ).hexdigest(),
        }
        # validate() imports simulator modules lazily, during grading.
        with upstream_modules(tests), TemporaryDirectory() as d:
            fn = run_path(str(tests / "grade.py"))["grade"]
            logs = Path(d)
            answer = logs / "answer.txt"
            for kind, value in [
                ("oracle", (task / "solution/answer.json").read_bytes()),
                ("empty", b""),
                ("bad", b"not json"),
                ("binary", b"\xff"),
                ("oversize", b" " * 1048577),
            ]:
                answer.write_bytes(value)
                fn(answer, logs)
                row[kind] = json.loads((logs / "verdict.json").read_bytes())
                assert (logs / "reward.txt").read_text() == str(
                    int(kind == "oracle")
                ), row
            if not rows:
                answer.unlink()
                answer.mkdir()
                fn(answer, logs)
                assert (logs / "reward.txt").read_text() == "0"
                answer.rmdir()
                if os.name == "posix":
                    answer.symlink_to((task / "solution/answer.json").resolve())
                    fn(answer, logs)
                    assert (logs / "reward.txt").read_text() == "0"
                    answer.unlink()
                    os.mkfifo(answer)
                    fn(answer, logs)
                    assert (logs / "reward.txt").read_text() == "0"
        rows.append(row)
    Path(str(root) + "-checks.json").write_text(json.dumps(rows, indent=2))
    print(len(rows), "oracle, empty and malformed checks passed")


if __name__ == "__main__":
    main()
