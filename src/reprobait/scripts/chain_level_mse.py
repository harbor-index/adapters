"""Chain-level agreement between the standalone and Harbor sides of the comparison.

Reads the regraded per-chain reports; makes no model calls.

Run from the reconstruction workspace, which holds runs/.
"""

import argparse
import json
import statistics
from itertools import combinations, product
from pathlib import Path

REGRADED = Path("runs/sonnet-agent-parity-20261124/audit-20261125/regraded")
SIDES = ("standalone", "harbor")


def chain_scores(name: str) -> dict[str, float]:
    report = json.loads((REGRADED / name / "report.json").read_text())
    return {row["id"]: row["recovery"] for row in report["chains"]}


def paired(
    left: dict[str, float], right: dict[str, float]
) -> list[tuple[float, float]]:
    if left.keys() != right.keys():
        raise ValueError("Reports cover different chains")
    return [(left[chain], right[chain]) for chain in sorted(left)]


def agreement(pairs: list[tuple[float, float]]) -> dict:
    errors = [a - b for a, b in pairs]
    mse = statistics.mean(error**2 for error in errors)
    return {
        "chains": len(errors),
        "mse": mse,
        "rmse": mse**0.5,
        "mae": statistics.mean(abs(error) for error in errors),
        "max_abs": max(abs(error) for error in errors),
    }


def mean_over_runs(runs: list[dict[str, float]]) -> dict[str, float]:
    chains = runs[0].keys()
    if any(run.keys() != chains for run in runs):
        raise ValueError("Runs cover different chains")
    return {chain: statistics.mean(run[chain] for run in runs) for chain in chains}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=Path("runs/analysis/chain-mse.json")
    )
    args = parser.parse_args()

    runs = {
        side: [chain_scores(f"full-{index}-{side}") for index in (1, 2, 3)]
        for side in SIDES
    }
    means = {side: mean_over_runs(runs[side]) for side in SIDES}

    cross_run = [
        agreement(paired(left, right))
        for left, right in product(runs["standalone"], runs["harbor"])
    ]
    within = {
        side: [
            agreement(paired(left, right))
            for left, right in combinations(runs[side], 2)
        ]
        for side in SIDES
    }

    result = {
        "scope": (
            "per-chain sequence recovery, 128 public held-out chains, 3 runs per side"
        ),
        "source": str(REGRADED),
        "note": (
            "Standalone versus Harbor agreement. The original benchmark has no public "
            "harness, so this is not original-versus-adapter parity."
        ),
        "primary": {
            "description": "per-chain means over 3 runs, standalone versus Harbor",
            **agreement(paired(means["standalone"], means["harbor"])),
        },
        "cross_side_runs": {
            "description": "all 9 standalone/Harbor run pairs, mean of per-pair values",
            "pairs": len(cross_run),
            **{
                key: statistics.mean(item[key] for item in cross_run)
                for key in ("mse", "rmse", "mae")
            },
        },
        "within_side_runs": {
            side: {
                "description": f"the 3 run pairs within {side}, per-pair means",
                "pairs": len(within[side]),
                **{
                    key: statistics.mean(item[key] for item in within[side])
                    for key in ("mse", "rmse", "mae")
                },
            }
            for side in SIDES
        },
        "run_means": {
            side: [statistics.mean(run.values()) for run in runs[side]]
            for side in SIDES
        },
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=4) + "\n")

    primary = result["primary"]
    print(
        f"primary MSE {primary['mse']:.4f}  "
        f"RMSE {primary['rmse']:.3f}  MAE {primary['mae']:.3f}"
    )
    print(f"cross-side runs MSE {result['cross_side_runs']['mse']:.4f}")
    for side in SIDES:
        print(f"within {side} runs MSE {result['within_side_runs'][side]['mse']:.4f}")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
