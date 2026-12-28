"""Independent container regression; not an agent parity experiment."""

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def check(task):
    cmd = ["docker", "run", "--rm", "--network", "none", "-w", "/app"]
    for name in ("solution", "tests", "environment"):
        cmd.extend(["-v", f"{task.resolve() / name}:/{name}:ro"])
    script = """set -eu
    cp /environment/board.png /app/board.png
    sh /tests/test.sh
    test "$(cat /logs/verifier/reward.txt)" = 0
    sh /solution/solve.sh
    sh /tests/test.sh
    test "$(cat /logs/verifier/reward.txt)" = 1
    cat /logs/verifier/verdict.json
    """
    base = (task / "tests/Dockerfile").read_text().splitlines()[0].split()[1]
    result = subprocess.check_output(cmd + [base, "sh", "-c", script], timeout=60)
    return {"id": task.name, "oracle": json.loads(result), "missing_answer_reward": 0}


if __name__ == "__main__":
    tasks = sorted(Path("full").glob("eh-*"))
    if len(tasks) != 200:
        raise ValueError(f"Expected 200 tasks in full, found {len(tasks)}")
    with ThreadPoolExecutor(5) as pool:
        rows = list(pool.map(check, tasks))
    Path("docker-checks.json").write_text(json.dumps(rows, indent=2))
