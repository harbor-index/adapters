"""Exercise a generated task's actual scorer with the oracle and degenerate inputs."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path


def check(task: Path) -> None:
    oracle = json.loads((task / "solution/result.json").read_bytes())
    x, y = oracle["data_points"][len(oracle["data_points"]) // 2]
    cases = {
        "oracle": (oracle["data_points"], 1),
        "empty": ([], 0),
        "malformed": ([{}, None, [], ["bad", 1]], 0),
        "overflow": ([[x, 10**400]], 0),
        "outside_domain": ([[1e-300, 1e300], [1e300, 1e300]], 0),
        "repeated_mass": ([[x, y * 100]] * 10000, 0),
        "large_curve": ([[x * (1 + i * 1e-9), y * 100] for i in range(10000)], 0),
    }
    with tempfile.TemporaryDirectory() as directory:
        prediction = Path(directory) / "result.json"
        for name, (points, expected) in cases.items():
            prediction.write_text(json.dumps({**oracle, "data_points": points}))
            logs = Path(directory) / name
            subprocess.run(
                [sys.executable, "-B", task / "tests/score.py", prediction, logs],
                check=True,
                timeout=60,
                stdout=subprocess.DEVNULL,
            )
            reward = int((logs / "reward.txt").read_text())
            if reward != expected:
                raise ValueError(f"{name}: expected {expected}, got {reward}")
            print(name, reward)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
