"""Offline structural, anti-leakage, and grader verification for the arXivMath adapter."""

from __future__ import annotations

import argparse
from collections import Counter
import importlib.util
import json
from pathlib import Path
import re
import sys
import tempfile

import pyarrow.parquet as pq

ADAPTER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADAPTER_ROOT / "src"))

from arxivmath.adapter import (  # noqa: E402
    ArxivMathAdapter,
    DATASET_SHA256,
    EXPECTED_TOTAL_TASKS,
    MONTHS,
    PARITY_PER_MONTH,
)


def _load_grade_module(task_dir: Path):
    grade_path = task_dir / "tests" / "grade.py"
    spec = importlib.util.spec_from_file_location("arxivmath_grade_under_test", grade_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    # Ensure tests/matharena resolves from this task directory.
    tests_dir = str(task_dir / "tests")
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    spec.loader.exec_module(mod)
    return mod


def _collect_relative_files(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-dir", type=Path, default=None)
    parser.add_argument("--dataset-file", type=Path, default=None)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="arxivmath-check-") as tmp:
        tmp_path = Path(tmp)
        full_dir = tmp_path / "full"
        parity_dir = tmp_path / "parity"

        full_adapter = ArxivMathAdapter(
            full_dir,
            upstream_dir=args.upstream_dir,
            dataset_file=args.dataset_file,
        )
        gen_full, skip_full = full_adapter.run(split="full")
        assert (gen_full, skip_full) == (EXPECTED_TOTAL_TASKS, 0), (gen_full, skip_full)

        parity_adapter = ArxivMathAdapter(
            parity_dir,
            upstream_dir=args.upstream_dir,
            dataset_file=args.dataset_file,
        )
        gen_par, skip_par = parity_adapter.run(split="parity")
        expected_parity = len(MONTHS) * PARITY_PER_MONTH
        assert (gen_par, skip_par) == (expected_parity, 0), (gen_par, skip_par)

        # 1. Verify scope-task-ids.txt matches parity split order exactly.
        scope_file = ADAPTER_ROOT / "scope-task-ids.txt"
        parity_ids = [r.task_id for r in parity_adapter.parity_rows()]
        if scope_file.is_file():
            recorded = [ln.strip() for ln in scope_file.read_text().splitlines() if ln.strip()]
            assert recorded == parity_ids, "scope-task-ids.txt out of sync with parity_rows()"

        # 2. Verify parity task directories are byte-identical to their full-split counterparts.
        parity_cohorts = Counter()
        for tid in parity_ids:
            parity_cohorts[tid.split("-")[1]] += 1
            f_files = _collect_relative_files(full_dir / tid)
            p_files = _collect_relative_files(parity_dir / tid)
            assert f_files == p_files, f"Parity vs full mismatch on {tid}"
        assert all(parity_cohorts[m] == PARITY_PER_MONTH for m in MONTHS), parity_cohorts

        # Check first 4 parity tasks cover all 4 monthly cohorts (interleaved).
        first4_months = [tid.split("-")[1] for tid in parity_ids[:4]]
        assert set(first4_months) == set(MONTHS), f"First 4 parity tasks not interleaved: {first4_months}"

        # 3. Verify all 103 full tasks: structure, task.toml security policy, anti-leakage, grader edge cases.
        full_tasks = sorted(p for p in full_dir.iterdir() if p.is_dir())
        assert len(full_tasks) == EXPECTED_TOTAL_TASKS

        grade_mod = _load_grade_module(full_tasks[0])

        # Load source arXiv IDs if dataset file provided so we can verify zero source leakage.
        source_ids: set[str] = set()
        if args.dataset_file is not None and args.dataset_file.is_file():
            tbl = pq.read_table(args.dataset_file)
            for row in tbl.to_pylist():
                if row.get("source") is not None:
                    source_ids.add(str(row["source"]))

        oracle_passes = 0
        blank_passes = 0
        empty_box_passes = 0
        non_utf8_passes = 0

        for task_dir in full_tasks:
            tid = task_dir.name
            toml_text = (task_dir / "task.toml").read_text(encoding="utf-8")
            assert f'name = "matharena/{tid}"' in toml_text, f"Bad [task].name in {tid}"
            assert 'environment_mode = "separate"' in toml_text
            assert 'network_mode = "no-network"' in toml_text
            assert 'network_mode = "allowlist"' in toml_text
            assert "allowed_hosts = []" in toml_text

            instr = (task_dir / "instruction.md").read_text(encoding="utf-8")
            assert "arxivmath" not in instr.lower(), f"Identity leakage in {tid}"
            assert "matharena" not in instr.lower(), f"Identity leakage in {tid}"
            assert "/logs/artifacts/answer.txt" in instr
            for sid in source_ids:
                assert sid not in instr, f"Source arXiv ID {sid} leaked in {tid}"

            env_df = (task_dir / "environment" / "Dockerfile").read_text(encoding="utf-8")
            assert ("canary " + "GUID") not in env_df

            spec = json.loads((task_dir / "tests" / "answer.json").read_text(encoding="utf-8"))
            gold = str(spec["answer"])
            oracle_txt = (task_dir / "solution" / "oracle.txt").read_text(encoding="utf-8")

            oracle_passes += grade_mod.grade(oracle_txt, gold)
            blank_passes += grade_mod.grade("", gold)
            empty_box_passes += grade_mod.grade("Therefore the answer is \\boxed{}.", gold)

            # Non-UTF-8 resilience test via read_response
            noisy_file = tmp_path / f"{tid}_noisy.txt"
            noisy_file.write_bytes(b"Step 1: x \xb1 1\nFinal: " + oracle_txt.encode("utf-8"))
            decoded = grade_mod.read_response(noisy_file)
            non_utf8_passes += grade_mod.grade(decoded, gold)

        assert oracle_passes == EXPECTED_TOTAL_TASKS, f"Oracle {oracle_passes}/{EXPECTED_TOTAL_TASKS}"
        assert blank_passes == 0, f"Blank false passes: {blank_passes}"
        assert empty_box_passes == 0, f"Empty box false passes: {empty_box_passes}"
        assert non_utf8_passes == EXPECTED_TOTAL_TASKS, f"Non-UTF-8 {non_utf8_passes}/{EXPECTED_TOTAL_TASKS}"

        # 4. Verify read_response handles missing file, directory, symlink, and propagates PermissionError.
        assert grade_mod.read_response(tmp_path / "does_not_exist.txt") == ""
        assert grade_mod.read_response(tmp_path) == ""
        sym = tmp_path / "sym.txt"
        sym.symlink_to(full_tasks[0] / "solution" / "oracle.txt")
        assert grade_mod.read_response(sym) == ""

        unreadable = tmp_path / "unreadable.txt"
        unreadable.write_text("x", encoding="utf-8")
        unreadable.chmod(0o000)
        try:
            raised = False
            try:
                grade_mod.read_response(unreadable)
            except PermissionError:
                raised = True
            assert raised, "Expected PermissionError to propagate from read_response()"
        finally:
            unreadable.chmod(0o600)

        print(
            f"ALL CHECKS PASSED: full={EXPECTED_TOTAL_TASKS}, parity={expected_parity}, "
            f"oracle={oracle_passes}/{EXPECTED_TOTAL_TASKS}, blank={blank_passes}/{EXPECTED_TOTAL_TASKS}, "
            f"empty_box={empty_box_passes}/{EXPECTED_TOTAL_TASKS}, non_utf8={non_utf8_passes}/{EXPECTED_TOTAL_TASKS}, "
            f"dataset_sha256={DATASET_SHA256[:12]}"
        )


if __name__ == "__main__":
    main()
