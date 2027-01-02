"""Use the upstream AgentOrch Global planner interface and deterministic scorer."""

import json
import sys
from pathlib import Path
from statistics import mean
from types import SimpleNamespace

METRICS = (
    "orchestration_accuracy",
    "execution_trace_accuracy",
    "side_effect_accuracy",
    "terminal_output_accuracy",
    "final_accuracy",
)

# The simulator reads these arguments with dict.get(). The reference compiler
# emits explicit nulls for them, but the public schema requires strings when
# they are present. Omitting those nulls preserves the simulator input.
OPTIONAL_NULL_ARGUMENTS = {
    "workato_db_table.add_record": ("record_id_field",),
    "workato_db_table.update_record": ("record_id_field",),
    "snowflake.search_rows": ("orderby", "output_columns"),
    "google_sheets.get_spreadsheet_rows_v4": ("range",),
}


def omit_optional_null_arguments(plan: list[dict]) -> None:
    for step in plan:
        arguments = step.get("arguments", {})
        for field in OPTIONAL_NULL_ARGUMENTS.get(step.get("tool"), ()):
            if arguments.get(field) == {"kind": "literal", "value": None}:
                del arguments[field]
        for branch in ("then", "else", "body", "catch"):
            omit_optional_null_arguments(step.get(branch, []))


def configure(upstream: Path):
    sys.path.insert(0, str(upstream))
    from evaluation.full_eval import _configure

    root = _configure("harbor", "simulated", "verifier")
    from task import run_eval

    return root, run_eval


def generate(upstream: Path, output: Path, recipes: list[str]) -> None:
    sys.path.insert(0, str(upstream))
    from evaluation.full_eval import _validate_data

    _validate_data(["--ids", *recipes, "--variants", "all"])
    # Give the upstream helper an independent state root without loading any
    # provider settings. Only its public prompt files go into the environment.
    root, scorer = configure(upstream)
    llm = SimpleNamespace(model="scripted")
    for recipe in recipes:
        prompt = scorer.initial_plan_context(
            recipe, llm, root, model_id=llm.model, enriched_tool_docs=True
        )
        target = output / recipe
        target.mkdir(parents=True)
        for role in ("system", "user"):
            (target / f"{role}.txt").write_text(prompt[role], encoding="utf-8")
        artifact = scorer._scripted_initial_plan_artifact(recipe, llm.model)
        omit_optional_null_arguments(artifact["plan"])
        (target / "plan.json").write_text(
            json.dumps({"plan": artifact["plan"]}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )


def prepare_submission(scorer, recipe: str, llm, root: Path, raw: str) -> dict:
    try:
        return scorer.prepare_initial_plan(
            recipe,
            llm,
            root,
            model_id=llm.model,
            enriched_tool_docs=True,
            raw_override=raw,
        )
    except (
        TypeError,
        ValueError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
    ) as exc:
        # The native Global entry point converts parser failures to invalid plans.
        # Let fixture I/O and missing dependencies surface as infrastructure errors.
        return {
            "status": "invalid_plan",
            "error": f"Malformed plan: {type(exc).__name__}",
        }


def evaluate(upstream: Path, submission: Path, task_file: Path, logs: Path) -> None:
    task = json.loads(task_file.read_text())
    llm = SimpleNamespace(model="harbor")
    root, scorer = configure(upstream)
    raw = ""
    if submission.is_file() and not submission.is_symlink():
        with submission.open("rb") as file:
            content = file.read(2_000_001)
        if len(content) <= 2_000_000:
            raw = content.decode("utf-8", errors="replace")
    artifact = prepare_submission(scorer, task["recipe"], llm, root, raw)
    rows = []
    for variant in task["variants"]:
        result = scorer.run_one(
            task["recipe"],
            int(variant),
            "plan_execute",
            llm,
            eval_root=root,
            task_source="task_description",
            tool_surface="broad",
            initial_plan_artifact=artifact,
        )
        row = {"task_id": result["task_id"], "status": result["status"]}
        if result["status"] == "infra_error":
            row["error"] = result.get("error")
        else:
            row.update({metric: result.get(metric, 0.0) for metric in METRICS})
        rows.append(row)
    (logs / "variants.json").write_text(json.dumps(rows, indent=2) + "\n")
    # These rows are available for recovery/diagnostics but do not constitute a
    # complete scored trial.
    failed = [row["task_id"] for row in rows if row["status"] == "infra_error"]
    if failed:
        raise RuntimeError(f"Infrastructure errors for variants: {', '.join(failed)}")
    reward = {metric: mean(row[metric] for row in rows) for metric in METRICS}
    reward["reward"] = reward["orchestration_accuracy"]
    (logs / "reward.json").write_text(json.dumps(reward) + "\n")


if __name__ == "__main__":
    operation, upstream_arg, *args = sys.argv[1:]
    if operation == "generate":
        generate(Path(upstream_arg), Path(args[0]), args[1:])
    elif operation == "evaluate":
        evaluate(Path(upstream_arg), *(Path(arg) for arg in args))
    else:
        raise SystemExit(f"Unknown operation: {operation}")
