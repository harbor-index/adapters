"""score_parity_subset.py: unfinished rollouts are reported, never scored as 0.

Run from the adapter directory: uv run --with pytest pytest tests -q
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from p_bench.adapter import BENCHMARK, ORG, load_parity_task_ids, sanitize

ADAPTER_DIR = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "score_parity_subset", ADAPTER_DIR / "score_parity_subset.py"
)
scorer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scorer)

IDS = load_parity_task_ids()
GOLD = {task_id: {"decision": "reject", "p_value": 0.03} for task_id in IDS}
VERIFIER_TIMEOUT = {"exception_type": "VerifierTimeoutError"}


def harbor_job(root: Path, *, exception=None, metrics=None, skip_first=False) -> Path:
    """A perfect 22-trial job, except for what is overridden on the first task."""
    for i, task_id in enumerate(IDS):
        if i == 0 and skip_first:
            continue
        trial = root / f"trial_{i}"
        (trial / "verifier").mkdir(parents=True)
        result = {
            "task_name": f"{ORG}/{BENCHMARK}__{sanitize(task_id)}",
            "exception_info": exception if i == 0 else None,
        }
        (trial / "result.json").write_text(json.dumps(result))
        if i == 0 and exception:
            continue
        payload = metrics if i == 0 and metrics is not None else {"raw": True, "strict": True}
        (trial / "verifier" / "metrics.json").write_text(json.dumps(payload))
    return root


def original_run(root: Path, first) -> Path:
    """A perfect original-side run; `first` replaces the first task's prediction."""
    perfect = {"conclusion": "Reject H0", "p_value": 0.03}
    for i, task_id in enumerate(IDS):
        predicted = first if i == 0 else perfect
        if predicted is None:
            continue
        (root / task_id).mkdir(parents=True)
        (root / task_id / "result.json").write_text(json.dumps({"predicted": predicted}))
    return root


def strict_total(outcomes: dict) -> int:
    return sum(strict for _, strict in outcomes.values())


def test_harbor_perfect_run(tmp_path):
    outcomes, incomplete = scorer.score_harbor(harbor_job(tmp_path), GOLD)
    assert (strict_total(outcomes), incomplete) == (22, {})


def test_harbor_verifier_timeout_is_unfinished_not_zero(tmp_path):
    outcomes, incomplete = scorer.score_harbor(
        harbor_job(tmp_path, exception=VERIFIER_TIMEOUT), GOLD
    )
    assert incomplete == {IDS[0]: "VerifierTimeoutError"}
    assert IDS[0] not in outcomes


@pytest.mark.parametrize("override", [{"skip_first": True}, {"metrics": {}}])
def test_harbor_missing_trial_or_metrics_is_unfinished(tmp_path, override):
    _, incomplete = scorer.score_harbor(harbor_job(tmp_path, **override), GOLD)
    assert set(incomplete) == {IDS[0]}


def test_harbor_finished_without_answer_scores_zero(tmp_path):
    job = harbor_job(tmp_path, metrics={"raw": False, "strict": False, "error": "no answer"})
    outcomes, incomplete = scorer.score_harbor(job, GOLD)
    assert (len(outcomes), strict_total(outcomes), incomplete) == (22, 21, {})


def test_original_unfinished_task_is_not_zero(tmp_path):
    _, incomplete = scorer.score_original(original_run(tmp_path, None), GOLD, scorer.load_grader())
    assert set(incomplete) == {IDS[0]}


def test_original_finished_without_answer_scores_zero(tmp_path):
    run = original_run(tmp_path, {})
    outcomes, incomplete = scorer.score_original(run, GOLD, scorer.load_grader())
    assert (len(outcomes), strict_total(outcomes), incomplete) == (22, 21, {})


def test_cli_exits_nonzero_and_reports_no_score(tmp_path, monkeypatch, capsys):
    try:
        scorer.PBenchAdapter(output_dir=Path("unused"))._load_manifest()
    except Exception as exc:  # offline
        pytest.skip(f"pinned P-Bench manifest unavailable: {exc}")
    job = harbor_job(tmp_path, exception=VERIFIER_TIMEOUT)
    monkeypatch.setattr(sys, "argv", ["score_parity_subset.py", "harbor", str(job)])
    with pytest.raises(SystemExit) as exit_info:
        scorer.main()
    assert "VerifierTimeoutError" in str(exit_info.value.code)
    assert capsys.readouterr().out == ""
