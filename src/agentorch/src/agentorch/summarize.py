"""Report variant-weighted AgentOrch metrics from a completed Harbor job."""

import argparse
import json
from pathlib import Path
from statistics import mean

METRICS = (
    "orchestration_accuracy",
    "execution_trace_accuracy",
    "side_effect_accuracy",
    "terminal_output_accuracy",
    "final_accuracy",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    args = parser.parse_args()
    result = json.loads((args.job / "result.json").read_text())
    artifacts = sorted(args.job.glob("*/verifier/variants.json"))
    if len(artifacts) != result["n_total_trials"]:
        parser.error(
            f"found {len(artifacts)} variant files for "
            f"{result['n_total_trials']} trials"
        )
    rows = [row for path in artifacts for row in json.loads(path.read_text())]
    summary = {
        "sops": len(artifacts),
        "variants": len(rows),
        "full_reward_variants": sum(row["orchestration_accuracy"] == 1 for row in rows),
        **{metric: mean(row[metric] for row in rows) for metric in METRICS},
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
