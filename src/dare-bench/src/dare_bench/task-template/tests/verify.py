"""Score /workspace/prediction.csv with DARE-Bench's own evaluator.

Instruction-following (tabular v1) labels are produced here, the same way upstream does with
force_simulate=true: run the reference-solution code generated from the task metadata on the
clean training split, inside the same environment as the agent. All other variants compare
against the released ground-truth file.

Exit 0 means a reward was written, even when the agent's output is missing or malformed (that
scores 0, matching upstream, where such runs count as 0 in the reported average). Exit 1 means
the benchmark fixture itself failed (reference code, label or metadata), which is an
infrastructure error.

One check is added in front of upstream's evaluator: the prediction's identifier keys must be
unique. Upstream only compares row counts after an inner merge, so a prediction that repeats
one key can stand in for a key it never predicted. The same check is applied on the original
side of the parity fork.
"""

import argparse
import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


SUPPORTED_PROBLEM_TYPES = ("classification", "regression", "time_series_analysis")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_reference_label(tests: Path, spec: dict, logs: Path) -> Path:
    """Run upstream's reference-solution code on the hidden clean split; return the label path."""
    work = Path(tempfile.mkdtemp(prefix="dare_reference_"))
    for name in spec["reference_inputs"]:
        shutil.copy(tests / "reference" / name, work / name)
    shutil.copy(tests / "reference" / "reference_solution.py", work / "reference_solution.py")
    proc = subprocess.run(
        [sys.executable, "reference_solution.py"], cwd=work, capture_output=True, text=True, timeout=600
    )
    (logs / "reference_run.log").write_text(proc.stdout + "\n--- stderr ---\n" + proc.stderr)
    label = work / "simulated_pred_local.csv"
    if proc.returncode != 0 or not label.is_file():
        raise RuntimeError(f"reference solution failed (exit {proc.returncode}); see reference_run.log")
    return label


def duplicate_key_error(prediction_path: Path, id_columns: list[str]) -> str | None:
    """Return an error if the prediction repeats an identifier key, else None.

    With unique prediction keys, each ground-truth row matches at most one prediction row, so
    upstream's row-count check after the inner merge then guarantees every ground-truth key was
    predicted. Unreadable files and missing identifier columns are left to upstream's evaluator.
    """
    import pandas as pd

    try:
        prediction = pd.read_csv(prediction_path)
    except Exception:
        return None
    if not all(c in prediction.columns for c in id_columns):
        return None
    if prediction.duplicated(id_columns).any():
        return "duplicate_prediction_keys"
    return None


def label_value_check(ground_truth, targets: list[str], problem_type: str, variant: str) -> None:
    """Raise if the label's target values cannot give a valid score.

    Upstream's evaluator turns metric exceptions into 0 and lets NaN through, so a damaged label
    would otherwise score a perfect prediction as 0 or NaN instead of failing as a fixture error.
    """
    import numpy as np
    import pandas as pd

    if ground_truth.empty:
        raise ValueError("label has no rows")
    for target in targets:
        column = ground_truth[target]
        if problem_type == "classification":
            if column.isna().any():
                raise ValueError(f"label target {target!r} has missing values")
            continue
        values = pd.to_numeric(column, errors="raise").to_numpy(dtype=float)
        if not np.isfinite(values).all():
            raise ValueError(f"label target {target!r} has non-finite values")
    uses_r2 = problem_type == "time_series_analysis" or (problem_type == "regression" and variant == "v2")
    if uses_r2 and len(ground_truth) < 2:
        raise ValueError("R^2 needs at least two label rows")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--tests", type=Path, required=True)
    parser.add_argument("--logs", type=Path, required=True)
    args = parser.parse_args()

    sys.path.insert(0, str(args.tests))
    # verbatim copy of upstream scripts/evaluation.py
    from dare_evaluation import _datasci_alignment_id_columns, evaluate_prediction

    spec = json.loads((args.tests / "spec.json").read_text())
    metadata_path = args.tests / "metadata.json"
    details = {"task_id": spec["task_id"], "variant": spec["variant"], "metric": spec["metric"]}

    try:
        if spec["label"] == "reference":
            label = build_reference_label(args.tests, spec, args.logs)
        else:
            label = args.tests / "labels" / spec["label"]
        details["label_sha256"] = sha256(label)
        # Load and check the trusted inputs here, so a broken label or metadata file is reported
        # as an infrastructure error rather than scored as a malformed prediction below.
        metadata = json.loads(metadata_path.read_text())
        targets = metadata["question"]["target"]
        targets = [targets] if isinstance(targets, str) else targets
        problem_type = metadata["question"]["problem_type"]
        if problem_type not in SUPPORTED_PROBLEM_TYPES or spec["variant"] not in ("v1", "v2"):
            raise ValueError(f"unsupported task: {problem_type} {spec['variant']}")
        import pandas as pd

        ground_truth = pd.read_csv(label)
        missing_targets = [t for t in targets if t not in ground_truth.columns]
        id_columns = _datasci_alignment_id_columns(ground_truth, targets, problem_type, spec["variant"])
        if missing_targets or not id_columns:
            raise ValueError(f"label has missing targets {missing_targets} or no id columns")
        label_value_check(ground_truth, targets, problem_type, spec["variant"])
    except Exception as exc:  # the fixture is broken, not the agent's output
        details["infrastructure_error"] = repr(exc)
        (args.logs / "verifier_result.json").write_text(json.dumps(details, indent=1))
        print(f"Infrastructure error: {exc!r}", file=sys.stderr)
        return 1

    prediction = args.workspace / "prediction.csv"
    result = None
    if prediction.is_file():
        details["prediction_sha256"] = sha256(prediction)
        key_error = duplicate_key_error(prediction, id_columns)
        if key_error:
            result = {"prediction_exist": 1.0, "final_score": 0.0, "error": key_error}
    if result is None:
        try:
            result = evaluate_prediction(str(prediction), str(label), str(metadata_path), spec["variant"])
        except Exception as exc:  # trusted inputs loaded above, so this comes from the prediction
            result = {"prediction_exist": 1.0, "final_score": 0.0, "error": f"evaluation_exception: {exc!r}"}

    score = float(result["final_score"])
    details.update(result)
    if not math.isfinite(score):  # labels were checked above, so this is not the agent's doing
        details["infrastructure_error"] = f"non-finite reward {score}"
        (args.logs / "verifier_result.json").write_text(json.dumps(details, indent=1, default=str))
        print(f"Infrastructure error: non-finite reward {score}", file=sys.stderr)
        return 1
    details["reward"] = score
    (args.logs / "verifier_result.json").write_text(json.dumps(details, indent=1, default=str))
    (args.logs / "reward.txt").write_text(f"{score}\n")
    print(json.dumps(details, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
