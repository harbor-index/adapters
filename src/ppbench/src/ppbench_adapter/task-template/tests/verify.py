"""Run the upstream direct-ask scorer in a fresh process for each attempt."""

import json
import os
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory

ANSWER = Path("/app/answer.md")
LOG_DIR = Path("/logs/verifier")
CONFIG = Path(__file__).with_name("config.json")
ATTEMPT_TIMEOUT_SEC = 45
BACKOFF_SECONDS = (0, 1, 2, 3)


def evaluate() -> dict:
    # Importing PPBench starts JSPyBridge and loads the puzzle engine. Let any
    # startup failure escape the worker so the parent can retry it.
    from ppbench import Puzzle
    from ppbench.benchmarks import DirectAskStrategy

    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    puzzle = Puzzle.from_url(config["puzzlink_url"])
    if puzzle.pid != config["pid"]:
        raise ValueError(f"Expected puzzle type {config['pid']}, got {puzzle.pid}")

    unsolved = {"parsed_move_count": 0, "is_success": False}
    try:
        answer = ANSWER.read_bytes().decode("utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        return unsolved
    if not answer.strip():
        return unsolved

    try:
        result = DirectAskStrategy().extract_result(puzzle, None, answer)
    except Exception:
        return {**unsolved, "answer_traceback": traceback.format_exc()}
    return {
        "parsed_move_count": len(result.parsed_moves),
        "is_success": bool(result.is_success),
    }


def run_attempt(directory: Path) -> dict:
    result_path = directory / "result.json"
    result_path.unlink(missing_ok=True)
    command = [sys.executable, __file__, str(result_path)]
    with (directory / "worker.log").open("w+", encoding="utf-8") as worker_log:
        with subprocess.Popen(
            command,
            stdout=worker_log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        ) as worker:
            try:
                exit_code = worker.wait(timeout=ATTEMPT_TIMEOUT_SEC)
            except subprocess.TimeoutExpired:
                # Kill the bridge along with its Python worker.
                os.killpg(worker.pid, signal.SIGKILL)
                raise

        if exit_code:
            worker_log.seek(0)
            raise RuntimeError(f"Scoring worker exited with {exit_code}:\n{worker_log.read()}")
    return json.loads(result_path.read_text(encoding="utf-8"))


def verify() -> int:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    reward_path = LOG_DIR / "reward.txt"
    reward_path.unlink(missing_ok=True)
    details_path = LOG_DIR / "details.json"
    failures = []
    with TemporaryDirectory(prefix="ppbench-verifier-") as temp_dir:
        for attempts, backoff in enumerate(BACKOFF_SECONDS, start=1):
            time.sleep(backoff)
            try:
                result = run_attempt(Path(temp_dir))
            except (OSError, RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError):
                failures.append(traceback.format_exc())
                continue

            result["attempts_used"] = attempts
            details_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            reward_path.write_text(f"{int(result['is_success'])}\n", encoding="utf-8")
            return 0

    details_path.write_text(
        json.dumps({"attempts_used": len(failures), "tracebacks": failures}, indent=2) + "\n",
        encoding="utf-8",
    )
    return 1


if __name__ == "__main__":
    if len(sys.argv) == 2:
        result_path = Path(sys.argv[1])
        result_path.write_text(json.dumps(evaluate()), encoding="utf-8")
    else:
        sys.exit(verify())
