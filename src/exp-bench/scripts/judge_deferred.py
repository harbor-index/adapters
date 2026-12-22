"""Grade Harbor trials that ran with EXP_BENCH_DEFER_JUDGE=1.

With EXP_BENCH_DEFER_JUDGE=1 the verifier captures everything that needs the task
container (agent output, git patch, agent logs, execution check) in
``verifier/judge_inputs.json`` and skips the LLM calls. This script runs the same
judge code (``task-template/tests/judge.py``: monitor, design/conclusion, chunked setup
judge) on those inputs. Results for each judge model go to
``<job-dir>/deferred-<judge-model>/<trial>/`` (``eval_judge.json``, ``monitor.json``,
``reward.json``), so one job can be graded by several judges; the per-trial rewards are
collected in ``<job-dir>/deferred_judge_results_<judge-model>.json``, rewritten on every run
with exactly the trials that run graded or reused (skipped trials are left out), and the mean
of every metric is printed. In these paths ``<judge-model>`` is the model name with characters other
than letters, digits, ``.``, ``_`` and ``-`` replaced by ``_``, followed by the first 12 hex
digits of the exact name's SHA-256, so two names never share a path (``org/model`` and
``org_model`` differ). Each trial's results record the exact model name in ``judge_model.txt``,
and earlier results are reused only if it matches. Each trial is graded in a fresh directory
that replaces the old results only when grading succeeds, so a failed ``--force`` regrade
leaves the previous results intact.

When the judge model differs from the one the inputs were captured for, the agent logs
are re-read from the trial's ``agent/`` directory so they are truncated to the new
judge's context rather than the old one's.

Usage (from src/exp-bench; judge settings come from the environment as in task.toml):
    DEEPSEEK_API_KEY=... [EXP_BENCH_JUDGE_MODEL=deepseek-flash] (or ANTHROPIC_API_KEY, or OPENAI_API_KEY / OPENAI_BASE_URL) \
    uv run --with openai==1.66.3 --with tiktoken==0.9.0 --with langchain-text-splitters==0.3.6 \
        python scripts/judge_deferred.py <job-dir> [<job-dir> ...] [--force]
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import shutil
import statistics
import tempfile
from pathlib import Path

JUDGE_PY = Path(__file__).resolve().parents[1] / "src" / "exp_bench" / "task-template" / "tests" / "judge.py"


def load_judge():
    spec = importlib.util.spec_from_file_location("exp_bench_judge", JUDGE_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def path_name(model: str) -> str:
    """The judge model name as one path component, unique to the exact name."""
    digest = hashlib.sha256(model.encode()).hexdigest()[:12]
    return f"{re.sub(r'[^A-Za-z0-9._-]', '_', model)}-{digest}"


def stored_result(out_dir: Path, model: str) -> dict | None:
    """The reward in out_dir if it exists and was graded by exactly this model."""
    try:
        if (out_dir / "judge_model.txt").read_text() != model:
            return None
        return json.loads((out_dir / "reward.json").read_text())
    except (OSError, ValueError):
        return None


def grade_job(judge, job_dir: Path, force: bool) -> dict:
    results = {}
    # Results go to <job>/deferred-<judge model>/<trial>/, outside the trial's verifier/
    # directory, which the agent's code could write to during the trial.
    out_root = job_dir / f"deferred-{path_name(judge.JUDGE_MODEL)}"
    for inputs_path in sorted(job_dir.glob("*/verifier/judge_inputs.json")):
        trial_dir = inputs_path.parents[1]
        out_dir = out_root / trial_dir.name
        previous = stored_result(out_dir, judge.JUDGE_MODEL)
        if previous is not None and not force:
            results[trial_dir.name] = previous
            continue
        if previous is None and out_dir.exists() and not force:
            # Results without a matching judge_model.txt (another name, or an older version
            # of this script) are not reused or replaced without --force.
            print(f"skipping {trial_dir.name}: {out_dir} was not graded by {judge.JUDGE_MODEL}; use --force to regrade")
            continue
        try:
            inputs = json.loads(judge.read_regular(inputs_path))
        except (OSError, ValueError) as e:
            print(f"skipping {trial_dir.name}: unreadable judge inputs ({type(e).__name__})")
            continue
        out_root.mkdir(parents=True, exist_ok=True)
        work_dir = Path(tempfile.mkdtemp(prefix=f".{trial_dir.name}-", dir=out_root))
        judge.RESULTS.clear()
        judge.VERIFIER_DIR = work_dir
        judge.ORACLE_VALIDATION = inputs["oracle_validation"]
        judge.EXEC_CHECK = inputs["exec_check"]
        agent_logs = inputs["agent_logs"]
        if (
            not inputs["oracle_validation"]
            and inputs["judge_model"] != judge.JUDGE_MODEL
            and (trial_dir / "agent").is_dir()
        ):
            judge.AGENT_LOG_DIR = trial_dir / "agent"
            agent_logs = judge.read_agent_logs()
        print(f"grading {job_dir.name}/{trial_dir.name} with {judge.JUDGE_MODEL}", flush=True)
        try:
            result = judge.grade(
                inputs["spec"],
                inputs["output_json"],
                inputs["patch"],
                agent_logs=agent_logs,
                execution=inputs["execution"],
            )
            (work_dir / "judge_model.txt").write_text(judge.JUDGE_MODEL)
            # Replace the old results only now, so they never mix with a failed regrade's.
            if out_dir.exists():
                shutil.rmtree(out_dir)
            work_dir.rename(out_dir)
            results[trial_dir.name] = result
        except Exception as e:  # keep grading the other trials
            print(f"  FAILED: {type(e).__name__}: {str(e)[:300]}")
            if previous is not None:
                print("  keeping the previous results")
                results[trial_dir.name] = previous
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("job_dirs", type=Path, nargs="+")
    parser.add_argument("--force", action="store_true", help="Re-grade trials already graded by this judge model")
    args = parser.parse_args()

    judge = load_judge()
    for job_dir in args.job_dirs:
        results = grade_job(judge, job_dir, args.force)
        # Written on every run, even when empty, so it never keeps a trial this run skipped.
        out = job_dir / f"deferred_judge_results_{path_name(judge.JUDGE_MODEL)}.json"
        out.write_text(json.dumps(results, indent=2))
        if not results:
            print(f"No graded trials under {job_dir}; {out.name} is empty")
            continue
        metrics = sorted({k for r in results.values() for k in r})
        print(f"\n{job_dir.name}: {len(results)} trials, judge {judge.JUDGE_MODEL} -> {out.name}")
        for metric in metrics:
            values = [r[metric] for r in results.values() if metric in r]
            print(f"  {metric:32s} mean {statistics.mean(values):.4f}  (n={len(values)})")


if __name__ == "__main__":
    main()
