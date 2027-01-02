"""Verifier: reward 1 iff /workspace/answer.txt is exactly the correct letter."""

import json
from pathlib import Path


def main() -> None:
    truth = json.loads(Path("/tests/ground_truth.json").read_text())
    answer_path = Path("/workspace/answer.txt")
    reward = 0
    if answer_path.is_file():
        answer = answer_path.read_text().strip().upper()
        if answer in ("A", "B") and answer == truth["correct"]:
            reward = 1
    out = Path("/logs/verifier")
    out.mkdir(parents=True, exist_ok=True)
    (out / "reward.txt").write_text(str(reward) + "\n")


if __name__ == "__main__":
    main()
