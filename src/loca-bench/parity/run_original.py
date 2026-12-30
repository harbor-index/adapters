"""Run the parity subset once with LOCA-bench's own Claude Code runner."""

import argparse
import json
import os
from pathlib import Path

from inference.run_claude_agent import run_config_combinations

CONFIG = Path("/opt/loca-bench/task-configs/final_256k_set_config.json")
SEED = 42
TYPES = {
    "AcademicWarningS2LEnv",
    "ApplyPhDEmailS2LEnv",
    "CanvasArrangeExamS2LEnv",
    "FilterLowSellingProductsS2LEnv",
    "NhlB2bAnalysisS2LEnv",
    "PayableInvoiceCheckerS2LEnv",
    "SetConfCrDdlS2LEnv",
    "UpdateMaterialInventoryS2LEnv",
}
# Harbor points every model alias at the chosen model when a custom endpoint is set.
ALIASES = (
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_DEFAULT_FABLE_MODEL",
    "CLAUDE_CODE_SUBAGENT_MODEL",
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--run", required=True, help="Name of this run, e.g. run1")
    parser.add_argument("--output", type=Path, default=Path("/results"))
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--types", nargs="+", default=sorted(TYPES))
    args = parser.parse_args()

    for name in ALIASES:
        os.environ.setdefault(name, args.model)
    configs = [
        c
        for c in json.loads(CONFIG.read_text())["configurations"]
        if c["name"] in args.types and c["env_params"]["seed"] == SEED
    ]
    root = args.output / args.run
    if root.exists():
        raise SystemExit(f"{root} already exists; choose another --run name")
    root.mkdir(parents=True)
    subset = root / "config.json"
    subset.write_text(json.dumps({"configurations": configs}, indent=2))

    run_config_combinations(
        config_file=str(subset),
        runs_per_config=1,
        base_task_dir=str(root / "tasks"),
        output_dir=str(root),
        model=args.model,
        max_workers=args.workers,
    )

    # A missing or failed result counts as 0, as in Harbor.
    scores = {c["name"]: 0.0 for c in configs}
    for path in (root / "tasks").rglob("eval.json"):
        name = next(part for part in path.parts if part in scores)
        scores[name] = float(json.loads(path.read_text()).get("accuracy") or 0)
    summary = {"score": sum(scores.values()) / len(scores), "tasks": scores}
    (root / "parity_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
