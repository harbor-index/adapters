"""Check a completed, single-run Harbor job before reporting CodeAssay parity."""

import argparse
import json
from pathlib import Path

from .adapter import TASK_NAME_PREFIX


def score(job: Path, expected: set[str]) -> int:
    solved = 0
    remaining = expected.copy()
    for path in job.glob("*/result.json"):
        result = json.loads(path.read_text())
        task = result["task_name"]
        if task not in remaining:
            raise ValueError(f"Unexpected or duplicate task: {task}")
        remaining.remove(task)
        if not result["reward_valid"]:
            raise ValueError(f"No valid verifier score: {path}")
        reward = result["verifier_result"]["rewards"]["reward"]
        if reward not in (0, 1):
            raise ValueError(f"Non-binary reward: {path}")
        error = result["exception_info"]
        if error:
            if error["exception_type"] != "ApiError":
                raise ValueError(f"Unresolved trial error: {path}")
            # Even a first draft left in the workspace after a failed repair
            # must not earn credit for a provider failure.
            print(f"{task}: provider failure counted as zero")
        else:
            solved += int(reward)
    if remaining:
        raise ValueError(f"Missing {len(remaining)} tasks, including {min(remaining)}")
    return solved


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument("--dataset", type=Path, default=Path("datasets/codeassay"))
    args = parser.parse_args()
    expected = {TASK_NAME_PREFIX + p.parent.name for p in args.dataset.glob("task*/task.toml")}
    if len(expected) != 386:
        parser.error("The complete dataset of 386 tasks is required")
    solved = score(args.job, expected)
    print(f"{solved}/386 = {solved / 386:.3%}")


if __name__ == "__main__":
    main()
