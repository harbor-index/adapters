"""Decide whether a submission resolves the task.

Subcommands:

  grade.py list-test-files <test.patch>
      Print the repository paths the test patch touches, one per line.

  grade.py run-stage <script>
      Run the repository command as the build user and print its exit code.

  grade.py grade <expected.json> <print.log> <log_parser.py> <log dir>
      Run the task's log parser on the printed test output, compare the test
      statuses with the expected FAIL_TO_PASS and PASS_TO_PASS lists, and
      write the reward.

The test status vocabulary and resolution criterion match the pinned evaluator.
"""

from __future__ import annotations

import ctypes
import json
import os
import pwd
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def test_patch_files(patch_text: str) -> list[str]:
    files: list[str] = []
    for line in patch_text.splitlines():
        if not line.startswith("diff --git "):
            continue
        # "diff --git a/<old> b/<new>"; both sides matter for renames.
        rest = line[len("diff --git ") :]
        if " b/" not in rest or not rest.startswith("a/"):
            continue
        old, new = rest[2:].split(" b/", 1)
        for path in (old, new):
            if path and path not in files:
                files.append(path)
    return files


def conflicts_with_test(root: Path, name: str) -> bool:
    path = Path(name)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError(f"Invalid test path: {name}")
    parent = root
    for component in path.parts[:-1]:
        parent /= component
        if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
            return True
    target = root / path
    return target.is_symlink() or (target.exists() and not target.is_file())


def drop_privileges() -> None:
    user = pwd.getpwnam("swebuild")
    if not user.pw_uid or not user.pw_gid:
        raise RuntimeError("Expected an unprivileged build account")
    libc = ctypes.CDLL(None, use_errno=True)
    pr_set_no_new_privs = 38
    if libc.prctl(pr_set_no_new_privs, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "Cannot prevent privilege escalation")
    os.setgroups([])
    os.setgid(user.pw_gid)
    os.setuid(user.pw_uid)
    os.environ.update(HOME=user.pw_dir, USER=user.pw_name, LOGNAME=user.pw_name)
    os.environ["PATH"] = f"{user.pw_dir}/.local/bin:" + os.environ["PATH"]
    for key in ("PYTHONPATH", "MAVEN_CONFIG", "GRADLE_USER_HOME", "XDG_CACHE_HOME"):
        if key in os.environ:
            os.environ[key] = os.environ[key].replace("/root", user.pw_dir)


def run_stage(script: Path) -> int:
    command = script.read_text(encoding="utf-8")
    result = subprocess.run(
        ["/bin/bash", "-c", command],
        stdout=sys.stderr,
        stdin=subprocess.DEVNULL,
        preexec_fn=drop_privileges,
    )
    return result.returncode if result.returncode >= 0 else 128 - result.returncode


def run_parser(parser_source: str, log: str) -> tuple[dict[str, str], dict[str, Any]]:
    start = time.monotonic()
    scope = {}
    exec(compile(parser_source, "log_parser.py", "exec"), scope)
    parsed = scope["parser"](log)
    if not isinstance(parsed, dict):
        raise TypeError("Expected a mapping of test names to statuses")
    results = {str(name): str(value).lower() for name, value in parsed.items()}
    if set(results.values()) - {"pass", "fail", "skip"}:
        raise ValueError("Unexpected test status")
    timing = round(time.monotonic() - start, 3)
    return results, {"status_count": len(results), "ok": True, "elapsed_seconds": timing, "error": None}


def status_to_report(instance: dict[str, Any], status: dict[str, str]) -> dict[str, Any]:
    labels = {"pass": "success", "fail": "failure", "skip": "skipped", None: "missing"}
    groups = {}
    for group in ("FAIL_TO_PASS", "PASS_TO_PASS"):
        outcomes = {name: [] for name in labels.values()}
        for name in sorted(set(instance[group])):
            outcomes[labels[status.get(name)]].append(name)
        groups[group] = outcomes
    resolved = bool(groups["FAIL_TO_PASS"]["success"]) and not any(
        group["failure"] for group in groups.values()
    )
    return {"instance_id": instance["instance_id"], "resolved": resolved, **groups}


def strict_resolved(report: dict[str, Any]) -> bool:
    return report["resolved"] and not any(
        report[group][outcome]
        for group in ("FAIL_TO_PASS", "PASS_TO_PASS")
        for outcome in ("skipped", "missing")
    )


def grade(expected_path: Path, log_path: Path, parser_path: Path, out_dir: Path) -> int:
    instance = json.loads(expected_path.read_text(encoding="utf-8"))
    log = log_path.read_text(encoding="utf-8", errors="replace")
    status, parser = run_parser(parser_path.read_text(encoding="utf-8"), log)
    report = status_to_report(instance, status)
    summary = {
        "instance_id": report["instance_id"],
        "resolved": bool(parser["ok"] and report["resolved"]),
        "strict_resolved": bool(parser["ok"] and strict_resolved(report)),
        "parser": parser,
        "counts": {
            group: {key: len(value) for key, value in report[group].items()}
            for group in ("FAIL_TO_PASS", "PASS_TO_PASS")
        },
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    (out_dir / "reward.txt").write_text("1\n" if summary["resolved"] else "0\n", encoding="utf-8")
    print(json.dumps(summary))
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "run-stage":
        print(run_stage(Path(argv[2])))
        return 0
    if len(argv) == 3 and argv[1] == "list-test-files":
        paths = test_patch_files(Path(argv[2]).read_text(encoding="utf-8", errors="replace"))
        if any(conflicts_with_test(Path.cwd(), path) for path in paths):
            return 3
        for path in paths:
            print(path)
        return 0
    if len(argv) == 6 and argv[1] == "grade":
        return grade(Path(argv[2]), Path(argv[3]), Path(argv[4]), Path(argv[5]))
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
