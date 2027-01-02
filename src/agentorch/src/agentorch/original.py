"""Run a fresh Global planning cohort with the pinned native evaluator."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from agentorch.adapter import UPSTREAM_REVISION
from agentorch.client import GlobalClient, ProviderError
from agentorch.summarize import METRICS, summarize


def run_original(
    benchmark_dir: Path, output: Path, run_name: str, model: str, recipes: list[str]
) -> dict:
    revision = subprocess.check_output(
        ["git", "-C", str(benchmark_dir), "rev-parse", "HEAD"], text=True
    ).strip()
    if revision != UPSTREAM_REVISION:
        raise ValueError(
            "The original evaluation requires the pinned AgentOrch revision"
        )
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", run_name):
        raise ValueError("Invalid run name")
    benchmark = benchmark_dir / "benchmark"
    if (benchmark / "outputs" / "full_eval" / run_name).exists():
        raise ValueError("Use a fresh run name to avoid a cached workflow")
    sys.path.insert(0, str(benchmark))
    from evaluation.full_eval import _configure, _validate_data

    _validate_data(["--ids", *recipes, "--variants", "all"])
    manifest = json.loads((benchmark / "input" / "manifest.json").read_text())
    variants = {
        str(row["recipe_id"]): row["variant_ids"] for row in manifest["recipes"]
    }
    client = GlobalClient(model)
    output.mkdir(parents=True, exist_ok=False)
    root = _configure(run_name, "simulated", "original")
    from task import run_eval

    rows = []
    attempted = output / "attempts.jsonl"
    with attempted.open("w", encoding="utf-8") as ledger:
        for recipe in recipes:
            episode = {"recipe": recipe, "variants": variants[recipe]}
            calls_before = len(client.records)
            try:
                artifact = run_eval.prepare_initial_plan(
                    recipe, client, root, model_id=model, enriched_tool_docs=True
                )
            except ProviderError as exc:
                episode.update(status="provider_error", error=str(exc))
            except (
                TypeError,
                ValueError,
                KeyError,
                IndexError,
                AttributeError,
                RecursionError,
            ) as exc:
                artifact = {
                    "status": "invalid_plan",
                    "error": f"Malformed plan: {type(exc).__name__}",
                }
            if "status" not in episode:
                if artifact.get("cache_reused"):
                    raise RuntimeError(f"Unexpected cached workflow for SOP {recipe}")
                results = []
                for variant in variants[recipe]:
                    row = run_eval.run_one(
                        recipe,
                        int(variant),
                        "plan_execute",
                        client,
                        eval_root=root,
                        task_source="task_description",
                        tool_surface="broad",
                        initial_plan_artifact=artifact,
                    )
                    kept = {"task_id": row["task_id"], "status": row["status"]}
                    if row["status"] == "infra_error":
                        kept["error"] = row.get("error")
                    else:
                        kept.update(
                            {metric: row.get(metric, 0.0) for metric in METRICS}
                        )
                    results.append(kept)
                episode["results"] = results
                episode["status"] = (
                    "scored"
                    if all(row["status"] in {"ok", "plan_error"} for row in results)
                    else "infra_error"
                )
                if episode["status"] == "scored":
                    rows.extend(results)
            episode["requests"] = client.records[calls_before:]
            ledger.write(json.dumps(episode) + "\n")
            ledger.flush()
    if len(rows) != sum(len(variants[recipe]) for recipe in recipes):
        raise RuntimeError(f"Incomplete native evaluation. See {attempted}")
    result = summarize(rows, len(recipes))
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--run-name", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--split", choices=("sanity", "parity"), required=True)
    parser.add_argument(
        "--task-ids", nargs="+", help="Select the listed SOPs from the frozen split"
    )
    args = parser.parse_args()
    cohorts = json.loads(Path(__file__).with_name("cohorts.json").read_text())
    cohort = cohorts[args.split]
    selected = args.task_ids or cohort
    if len(set(selected)) != len(selected) or set(selected) - set(cohort):
        parser.error("--task-ids must be unique members of the frozen split")
    print(
        json.dumps(
            run_original(
                args.benchmark_dir.resolve(),
                args.output.resolve(),
                args.run_name,
                args.model,
                selected,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
