"""Unit tests for the MathConstruct Harbor adapter."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from fractions import Fraction
from pathlib import Path

import pytest

from mathconstruct.adapter import (
    DEFAULT_UPSTREAM_REV,
    MathConstructAdapter,
    format_solution_to_boxed,
    sanitize_task_id,
    summarize_harbor_job,
)


def _find_local_upstream() -> Path | None:
    env_dir = os.environ.get("MATHCONSTRUCT_SOURCE_DIR")
    if env_dir and Path(env_dir).is_dir():
        return Path(env_dir)
    cache_dir = (
        Path.home()
        / ".cache"
        / "harbor-mathconstruct-adapter"
        / f"mathconstruct-{DEFAULT_UPSTREAM_REV}"
    )
    if (cache_dir / "src" / "math_construct" / "problems" / "__init__.py").is_file():
        return cache_dir
    return None


def test_sanitize_task_id() -> None:
    assert sanitize_task_id("IMO_Shortlist/2023 C2_v0") == "imo-shortlist-2023-c2-v0"
    assert sanitize_task_id("--Foo---Bar--") == "foo-bar"
    with pytest.raises(ValueError):
        sanitize_task_id("!!!")


def test_format_solution_to_boxed_variants() -> None:
    assert format_solution_to_boxed(42, "") == r"\boxed{42}"
    assert format_solution_to_boxed(Fraction(3, 5), "") == r"\boxed{\frac{3}{5}}"
    assert format_solution_to_boxed([1, 2, 3], "") == r"\boxed{1, 2, 3}"
    assert (
        format_solution_to_boxed([[1, 2], [3, 4]], "Output as pmatrix")
        == r"\boxed{\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}}"
    )
    ragged = [[0, [1], [Fraction(1, 32), Fraction(31, 32)]]]
    assert (
        format_solution_to_boxed(ragged, "Output as a list of lists")
        == r"\boxed{(0, (1), (\frac{1}{32}, \frac{31}{32}))}"
    )


def test_summarize_harbor_job(tmp_path: Path) -> None:
    trials = {
        "prob-a-v0": 1.0,
        "prob-a-v1": 1.0,
        "prob-b-v0": 1.0,
        "prob-b-v1": 0.0,
    }
    for task_name, reward in trials.items():
        trial_dir = tmp_path / f"{task_name}__abc"
        trial_dir.mkdir()
        (trial_dir / "result.json").write_text(
            json.dumps(
                {
                    "task_name": task_name,
                    "exception_info": None,
                    "verifier_result": {"rewards": {"reward": reward}},
                }
            ),
            encoding="utf-8",
        )

    summary = summarize_harbor_job(tmp_path)
    assert summary["n_trials"] == 4
    assert summary["n_problem_classes"] == 2
    assert summary["n_errors"] == 0
    assert summary["micro_acc"] == pytest.approx(0.75)
    assert summary["avg_acc"] == pytest.approx(0.75)
    assert summary["all_correct"] == pytest.approx(0.5)


def test_generate_tasks_and_isolation(tmp_path: Path) -> None:
    source_dir = _find_local_upstream()
    if source_dir is None:
        pytest.skip("No local MathConstruct checkout cached (set MATHCONSTRUCT_SOURCE_DIR)")

    out_dir = tmp_path / "tasks"
    adapter = MathConstructAdapter(
        output_dir=out_dir,
        source_dir=source_dir,
        split="full",
        verify_oracles=True,
        overwrite=True,
    )
    written = adapter.run(
        task_ids=["bmo-shortlist-2008-n1-v0", "konhauser-2016-1-v0"],
    )
    assert len(written) == 2

    for task_dir in written:
        # 1. task.toml schema & required [task] metadata
        cfg = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
        assert cfg["version"] == "1.0"
        assert cfg["task"]["name"] == f"eth-sri/mathconstruct-{task_dir.name}"
        assert len(cfg["task"]["authors"]) == 5

        # 2. Required Harbor files exist
        assert (task_dir / "instruction.md").is_file()
        assert (task_dir / "environment" / "Dockerfile").is_file()
        assert (task_dir / "solution" / "solve.sh").is_file()
        assert (task_dir / "tests" / "test.sh").is_file()
        assert (task_dir / "tests" / "verify.py").is_file()
        assert (task_dir / "tests" / "problem_spec.json").is_file()

        # 3. Anti-leakage: environment/ must contain ONLY Dockerfile (no verifier/solution)
        env_files = sorted(p.name for p in (task_dir / "environment").rglob("*"))
        assert env_files == ["Dockerfile"]

        # 4. Verifier runs cleanly on both oracle answer (reward=1) and empty/wrong answers (reward=0)
        verify_py = (task_dir / "tests" / "verify.py").read_text(encoding="utf-8")
        assert "VERIFIER_PKG_DIR" in verify_py

        # Execute solve.sh in a sandboxed copy to verify generated heredoc extracts exact oracle
        work = tmp_path / f"work_{task_dir.name}"
        work.mkdir()
        solve_text = (task_dir / "solution" / "solve.sh").read_text(encoding="utf-8")
        patched_solve = solve_text.replace("/workspace/answer.txt", str(work / "answer.txt"))
        solve_copy = work / "solve.sh"
        solve_copy.write_text(patched_solve, encoding="utf-8")
        subprocess.run(["bash", str(solve_copy)], check=True)
        answer_text = (work / "answer.txt").read_text(encoding="utf-8")
        assert r"\boxed{" in answer_text

        # Execute isolated verifier against oracle answer and against wrong answer
        logs_dir = work / "logs"
        patched_verify = (
            verify_py.replace('Path("/tests/verifier_pkg")', f"Path({str(task_dir / 'tests' / 'verifier_pkg')!r})")
            .replace('Path("/tests/problem_spec.json")', f"Path({str(task_dir / 'tests' / 'problem_spec.json')!r})")
            .replace('Path("/workspace/answer.txt")', f"Path({str(work / 'answer.txt')!r})")
            .replace('Path("/logs/verifier/reward.txt")', f"Path({str(logs_dir / 'reward.txt')!r})")
            .replace('Path("/logs/verifier/details.json")', f"Path({str(logs_dir / 'details.json')!r})")
        )
        verify_copy = work / "verify.py"
        verify_copy.write_text(patched_verify, encoding="utf-8")

        subprocess.run([sys.executable, "-I", str(verify_copy)], check=True)
        assert (logs_dir / "reward.txt").read_text(encoding="utf-8").strip() == "1"

        # Wrong answer -> 0
        (work / "answer.txt").write_text(r"\boxed{not_a_valid_construction}", encoding="utf-8")
        subprocess.run([sys.executable, "-I", str(verify_copy)], check=True)
        assert (logs_dir / "reward.txt").read_text(encoding="utf-8").strip() == "0"

        # Missing answer -> 0
        (work / "answer.txt").unlink()
        subprocess.run([sys.executable, "-I", str(verify_copy)], check=True)
        assert (logs_dir / "reward.txt").read_text(encoding="utf-8").strip() == "0"


def test_split_counts(tmp_path: Path) -> None:
    source_dir = _find_local_upstream()
    if source_dir is None:
        pytest.skip("No local MathConstruct checkout cached (set MATHCONSTRUCT_SOURCE_DIR)")

    full_adapter = MathConstructAdapter(
        output_dir=tmp_path / "full",
        source_dir=source_dir,
        split="full",
        verify_oracles=False,
    )
    orig_adapter = MathConstructAdapter(
        output_dir=tmp_path / "orig",
        source_dir=source_dir,
        split="original",
        verify_oracles=False,
    )
    parity_adapter = MathConstructAdapter(
        output_dir=tmp_path / "parity",
        source_dir=source_dir,
        split="parity",
        verify_oracles=False,
    )

    assert len(full_adapter.collect_tasks()) == 455
    assert len(orig_adapter.collect_tasks()) == 121
    parity_tasks = parity_adapter.collect_tasks()
    assert len(parity_tasks) == 77
    assert len({t.problem_name for t in parity_tasks}) == 20
