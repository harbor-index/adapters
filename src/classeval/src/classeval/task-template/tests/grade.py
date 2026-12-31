"""Grade one submitted Python file using the pinned upstream evaluator.

The trusted controller owns final reward files. The unprivileged worker invokes
the upstream evaluator, whose tests and candidate still share a Python process.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile

# Leave room for trusted setup/finalization inside Harbor's 180-second timeout.
WORKER_TIMEOUT = 155
MAX_REPORT_SIZE = 1024 * 1024


def load_trusted_inputs(tests_dir: Path):
    sys.path.insert(0, str(tests_dir / "upstream"))
    try:
        import test_pipeline
    finally:
        sys.path.pop(0)
    row = json.loads((tests_dir / "task_data.json").read_text(encoding="utf-8"))
    test_code = (tests_dir / "test_code.txt").read_text(encoding="utf-8")
    compile(test_code, str(tests_dir / "test_code.txt"), "exec")
    classes = row["test_classes"]
    imports = row["import_statement"]
    if not isinstance(classes, list) or not classes or not all(isinstance(c, str) for c in classes):
        raise ValueError("Missing trusted ClassEval test classes")
    if not isinstance(imports, list) or not all(isinstance(i, str) for i in imports):
        raise ValueError("Malformed trusted ClassEval import statements")
    return test_pipeline, row, test_code


def worker(candidate: Path, tests_dir: Path, output_dir: Path, ready_fd: int):
    # This code executes under the restricted worker account in Docker.
    # A readiness notification before candidate execution distinguishes missing
    # dependencies, unreadable trusted inputs, etc. from contestant crashes.
    test_pipeline, row, test_code = load_trusted_inputs(tests_dir)
    answer = candidate.read_bytes()
    log_path = output_dir / "unittest.log"
    with log_path.open("a", encoding="utf-8"):
        pass
    from func_timeout import FunctionTimedOut

    auto = test_pipeline.AutoTest.__new__(test_pipeline.AutoTest)
    timeouts = []
    original_run = auto.run_unit_test

    def tracked_run(test_code_name, test_class, model_name):
        try:
            return original_run(test_code_name, test_class, model_name)
        except FunctionTimedOut:
            # The pinned test() catches exceptions, so record the reason
            # before re-raising without changing timeout or success criteria.
            timeouts.append(test_class)
            raise

    auto.run_unit_test = tracked_run
    code = "\n".join(row["import_statement"]) + "\n" + (
        f"exec(compile({answer!r}, {str(candidate)!r}, 'exec', "
        "dont_inherit=True), globals())"
    )
    test_pipeline.PathUtil.log_output_data = staticmethod(lambda *_: str(log_path))

    with tempfile.TemporaryDirectory(prefix="classeval-verifier-") as temporary:
        work = Path(temporary)
        os.chdir(work)
        sys.path.insert(0, str(work))
        auto.gen_py_file("classeval_candidate", [code], test_code)
        # The candidate is only executed by auto.test() below.
        os.write(ready_fd, b"1")
        os.close(ready_fd)
        classes = auto.test(1, "classeval_candidate", row["test_classes"], "candidate")[
            "classeval_candidate_0"
        ]
        (output_dir / "report.json").write_text(
            json.dumps({"test_classes": classes, "timeout_classes": timeouts}), encoding="utf-8"
        )


def read_regular(path: Path, limit: int | None = None) -> bytes:
    # No symlink or FIFO supplied as a candidate or worker-generated report.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(f"Not a regular file: {path.name}")
        data = stream.read() if limit is None else stream.read(limit + 1)
        if limit is not None and len(data) > limit:
            raise ValueError(f"Worker report too large: {path.name}")
        return data


def validated_report(raw: bytes, expected: list[str]) -> dict:
    report = json.loads(raw)
    classes = report["test_classes"]
    if not isinstance(classes, dict) or set(classes) != set(expected):
        raise ValueError("Incomplete worker test results")
    for counts in classes.values():
        if not isinstance(counts, dict) or set(counts) != {"testsRun", "errors", "failures"}:
            raise ValueError("Malformed worker counts")
        if not all(type(n) is int and n >= 0 for n in counts.values()):
            raise ValueError("Non-integer or negative worker counts")
    timeouts = report.get("timeout_classes", [])
    if not isinstance(timeouts, list) or not all(c in expected for c in timeouts):
        raise ValueError("Malformed worker timeout diagnostics")
    return {"test_classes": classes, "timeout_classes": timeouts}


def grade(candidate: Path, tests_dir: Path, output_dir: Path) -> dict:
    tests_dir = tests_dir.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    reward_path = output_dir / "reward.txt"
    details_path = output_dir / "details.json"
    reward_path.unlink(missing_ok=True)
    details_path.unlink(missing_ok=True)
    (output_dir / "unittest.log").unlink(missing_ok=True)

    # Always preflight trusted input and dependencies, even for missing
    # answers. If any trusted setup fails, leave no reward.
    test_pipeline, row, _ = load_trusted_inputs(tests_dir)
    expected = row["test_classes"]
    result = {
        "reward": 0,
        "test_classes": {},
        "timeout_classes": [],
        "kind": "ClassEval class-level pass@1",
        "tests_run": 0,
    }
    try:
        answer = read_regular(candidate)
    except (FileNotFoundError, IsADirectoryError, ValueError):
        result["candidate_status"] = "missing_or_invalid"
    except OSError as exc:
        # Invalid or unreadable artifact is a candidate failure. Do not
        # absorb unexpected I/O errors affecting an otherwise valid file.
        import errno
        if exc.errno not in (errno.ELOOP, errno.EACCES, errno.EPERM, errno.ENOTDIR):
            raise
        result["candidate_status"] = "missing_or_invalid"
    else:
        # Only this controller writes canonical reward/details files. The
        # worker is unable to access that directory for writes as nobody
        # in the separate Docker verifier. Local same-UID execution is not
        # a security boundary.
        with tempfile.TemporaryDirectory(prefix="classeval-controller-") as temp:
            staging = Path(temp)
            staged_candidate = staging / "candidate.py"
            staged_candidate.write_bytes(answer)
            staged_candidate.chmod(0o444)
            worker_output = staging / "worker"
            worker_output.mkdir(mode=0o700)
            privileges = {}
            if os.geteuid() == 0:
                import pwd
                nobody = pwd.getpwnam("nobody")
                staging.chmod(0o755)
                os.chown(worker_output, nobody.pw_uid, nobody.pw_gid)
                privileges = dict(user=nobody.pw_uid, group=nobody.pw_gid, extra_groups=[])

            read_fd, write_fd = os.pipe()
            timed_out = False
            try:
                proc = subprocess.Popen(
                    [
                        sys.executable, str(Path(__file__).resolve()), "--candidate", str(staged_candidate),
                        "--tests-dir", str(tests_dir), "--output-dir", str(worker_output),
                        "--worker-ready-fd", str(write_fd),
                    ],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, pass_fds=(write_fd,),
                    start_new_session=True, **privileges,
                )
                os.close(write_fd)
                write_fd = -1
                try:
                    proc.wait(timeout=WORKER_TIMEOUT)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
                # Readiness is written before candidate import and closed.
                # Nonblocking also avoids waiting for a stray forked child.
                os.set_blocking(read_fd, False)
                try:
                    ready = os.read(read_fd, 1) == b"1"
                except BlockingIOError:
                    ready = False
            finally:
                os.close(read_fd)
                if write_fd >= 0:
                    os.close(write_fd)

            if not ready:
                raise RuntimeError(f"Verifier worker failed before candidate execution (exit={proc.returncode})")
            if timed_out:
                result["candidate_status"] = "worker_timeout"
            elif proc.returncode:
                result["candidate_status"] = "worker_crash"
                result["worker_returncode"] = proc.returncode
            else:
                try:
                    report = validated_report(
                        read_regular(worker_output / "report.json", MAX_REPORT_SIZE), expected
                    )
                except (OSError, ValueError, KeyError, TypeError):
                    result["candidate_status"] = "worker_no_valid_report"
                else:
                    result.update(report)
                    classes = report["test_classes"]
                    result["reward"] = int(all(
                        test_pipeline.AutoTest.get_test_answer(None, counts) == "success"
                        for counts in classes.values()
                    ))
                    result["tests_run"] = sum(v["testsRun"] for v in classes.values())
                    result["candidate_status"] = "graded"
            # Copy only one bounded, ordinary log, never arbitrary worker
            # output paths/links. Logs remain diagnostic and untrusted.
            try:
                log = read_regular(worker_output / "unittest.log", MAX_REPORT_SIZE)
            except (OSError, ValueError):
                pass
            else:
                (output_dir / "unittest.log").write_bytes(log)

    # No canonical reward exists until trusted setup and controller-side
    # processing have succeeded; write the reward last.
    details_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    reward_path.write_text(f"{result['reward']}\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--tests-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--worker-ready-fd", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker_ready_fd is not None:
        worker(args.candidate, args.tests_dir, args.output_dir, args.worker_ready_fd)
    else:
        print(json.dumps(grade(args.candidate, args.tests_dir, args.output_dir)))


if __name__ == "__main__":
    main()
