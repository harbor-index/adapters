import json
import math
import os
import statistics
from pathlib import Path

from settings import IDS, MODEL, VERSION


def reward(folder, side):
    if side == "original":
        data = json.loads((folder / "result.json").read_bytes())
        if (
            data["score_status"] != "finished"
            or data["agent_status"] != "finished"
            or not data["patch_collected"]
            or not data["parser"]["ok"]
        ):
            raise ValueError(f"Incomplete trial in {folder}")
        return int(data["resolved"])
    (path,) = folder.glob("*__*/result.json")
    data = json.loads(path.read_bytes())
    if (
        data["exception_info"]
        or not data["reward_valid"]
        or data["agent_info"]["version"] != VERSION
        or data["verifier_environment_mode"] != "separate"
    ):
        raise ValueError(f"Incomplete trial in {folder}")
    return int(data["verifier_result"]["rewards"]["reward"])


def main():
    root = Path(os.environ["PARITY_OUTPUT"])
    print(MODEL)
    for side in ("original", "harbor"):
        rates = []
        for n in (1, 2, 3):
            folder = root / f"trial{n}" / side
            wins = sum(reward(folder / key, side) for key in IDS)
            print(f"{side}, run {n}: {wins}/{len(IDS)}")
            rates.append(100 * wins / len(IDS))
        print(
            f"{side}: {statistics.mean(rates):.2f} ± {statistics.stdev(rates) / math.sqrt(len(rates)):.2f}%"
        )


if __name__ == "__main__":
    main()
