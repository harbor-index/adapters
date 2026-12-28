"""Offline structural, anti-leakage, and grader verification for the arXivMath adapter."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ADAPTER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADAPTER_ROOT / "src"))

from arxivmath.adapter import (
    DATASET_SHA256,
    EXPECTED_TOTAL_TASKS,
    MONTHS,
    PARITY_PER_MONTH,
    UPSTREAM_DATASET_PATH,
    UPSTREAM_DATASET_URL,
    ArxivMathAdapter,
    _fetch_verified_bytes,
)


def _load_grade_module(task_dir: Path):
    grade_path = task_dir / "tests" / "grade.py"
    spec = importlib.util.spec_from_file_location(
        "arxivmath_grade_under_test", grade_path
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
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


def _load_source_ids(dataset_file: Path | None) -> set[str]:
    raw = _fetch_verified_bytes(
        local_path=dataset_file,
        url=UPSTREAM_DATASET_URL,
        expected_sha256=DATASET_SHA256,
        label=UPSTREAM_DATASET_PATH,
    )
    tbl = pq.read_table(pa.BufferReader(raw))
    source_ids: set[str] = set()
    for row in tbl.to_pylist():
        src = row.get("source")
        if src is not None:
            source_ids.add(str(src))
            if isinstance(src, float):
                source_ids.add(f"{src:.5f}")
    return source_ids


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
            recorded = [
                ln.strip() for ln in scope_file.read_text().splitlines() if ln.strip()
            ]
            assert recorded == parity_ids, (
                "scope-task-ids.txt out of sync with parity_rows()"
            )

        # 2. Verify parity task directories are byte-identical to their full-split counterparts.
        parity_cohorts = Counter()
        for tid in parity_ids:
            parity_cohorts[tid.split("-")[1]] += 1
            f_files = _collect_relative_files(full_dir / tid)
            p_files = _collect_relative_files(parity_dir / tid)
            assert f_files == p_files, f"Parity vs full mismatch on {tid}"
        assert all(parity_cohorts[m] == PARITY_PER_MONTH for m in MONTHS), (
            parity_cohorts
        )

        first4_months = [tid.split("-")[1] for tid in parity_ids[:4]]
        assert set(first4_months) == set(MONTHS), (
            f"First 4 parity tasks not interleaved: {first4_months}"
        )

        # 3. Always load verified upstream source arXiv IDs (never vacuous).
        source_ids = _load_source_ids(args.dataset_file)
        assert len(source_ids) >= EXPECTED_TOTAL_TASKS, (
            f"Expected >= {EXPECTED_TOTAL_TASKS} source arXiv IDs, got {len(source_ids)}"
        )

        # 4. Verify all 103 full tasks: structure, security policy, anti-leakage, grader edge cases.
        full_tasks = sorted(p for p in full_dir.iterdir() if p.is_dir())
        assert len(full_tasks) == EXPECTED_TOTAL_TASKS

        grade_mod = _load_grade_module(full_tasks[0])

        oracle_passes = 0
        blank_passes = 0
        empty_box_passes = 0
        non_utf8_passes = 0

        for task_dir in full_tasks:
            tid = task_dir.name
            toml_text = (task_dir / "task.toml").read_text(encoding="utf-8")
            assert f'name = "matharena/{tid}"' in toml_text, f"Bad [task].name in {tid}"
            assert 'artifacts = ["/logs/artifacts/answer.txt"]' in toml_text, (
                f"Missing artifacts in {tid}"
            )
            assert 'environment_mode = "separate"' in toml_text
            assert toml_text.count('network_mode = "no-network"') == 2, (
                f"Expected no-network on agent and verifier in {tid}"
            )
            assert "allowed_hosts" not in toml_text, (
                f"Unexpected allowed_hosts in {tid}"
            )

            test_sh = (task_dir / "tests" / "test.sh").read_text(encoding="utf-8")
            assert "rm -f /logs/verifier/reward.txt" in test_sh

            instr = (task_dir / "instruction.md").read_text(encoding="utf-8")
            assert "arxivmath" not in instr.lower(), f"Identity leakage in {tid}"
            assert "matharena" not in instr.lower(), f"Identity leakage in {tid}"
            assert "/logs/artifacts/answer.txt" in instr
            for sid in source_ids:
                assert sid not in instr, f"Source arXiv ID {sid} leaked in {tid}"

            env_df = (task_dir / "environment" / "Dockerfile").read_text(
                encoding="utf-8"
            )
            assert ("canary " + "GUID") not in env_df

            spec = json.loads(
                (task_dir / "tests" / "answer.json").read_text(encoding="utf-8")
            )
            gold = str(spec["answer"])
            oracle_txt = (task_dir / "solution" / "oracle.txt").read_text(
                encoding="utf-8"
            )

            oracle_passes += grade_mod.grade(oracle_txt, gold)
            blank_passes += grade_mod.grade("", gold)
            empty_box_passes += grade_mod.grade(
                "Therefore the answer is \\boxed{}.", gold
            )

            noisy_file = tmp_path / f"{tid}_noisy.txt"
            noisy_file.write_bytes(
                b"Step 1: x \xb1 1\nFinal: " + oracle_txt.encode("utf-8")
            )
            decoded = grade_mod.read_response(noisy_file)
            non_utf8_passes += grade_mod.grade(decoded, gold)

        assert oracle_passes == EXPECTED_TOTAL_TASKS, (
            f"Oracle {oracle_passes}/{EXPECTED_TOTAL_TASKS}"
        )
        assert blank_passes == 0, f"Blank false passes: {blank_passes}"
        assert empty_box_passes == 0, f"Empty box false passes: {empty_box_passes}"
        assert non_utf8_passes == EXPECTED_TOTAL_TASKS, (
            f"Non-UTF-8 {non_utf8_passes}/{EXPECTED_TOTAL_TASKS}"
        )

        # 5. Adversarial parser, sympify RCE, & check_answers crash regressions (must return 0 cleanly, never execute code or crash).
        huge_int_resp = "\\boxed{" + ("1" * 5000) + "}"
        deep_list_resp = "\\boxed{" + ("(" * 60) + "1,2" + (")" * 60) + "}"
        deep_delim_resp = "\\boxed{" + ("\\{" * 600) + "1" + ("\\}" * 600) + "}"
        check_answers_huge_expr = r"\boxed{10^{5000} + x}"
        timeout_bomb_resp = r"\boxed{9^{9^{9}}}"
        assert grade_mod.grade(huge_int_resp, "5") == 0
        assert grade_mod.grade(deep_list_resp, "(4,5)") == 0
        assert grade_mod.grade(deep_delim_resp, "5") == 0
        assert grade_mod.grade(check_answers_huge_expr, "45") == 0
        assert grade_mod.grade(timeout_bomb_resp, "5", timeout_sec=2) == 0

        # Untrusted text must never execute Python through sympy.sympify/eval_expr.
        rce_answer_file = tmp_path / "rce_answer.json"
        rce_answer_file.write_text('{"answer": "45"}', encoding="utf-8")
        rce_sentinel = tmp_path / "pwned.txt"
        rce_payloads = [
            (f'\\boxed{{len(open("{rce_answer_file}").read())}}', "16"),
            (f'\\boxed{{open("{rce_sentinel}", "w").write("PWNED")}}', "5"),
            (r'\boxed{eval("40+5")}', "45"),
            (r'\boxed{__import__("os").system("true")}', "0"),
            (r"\boxed{().__class__.__base__.__subclasses__()}", "45"),
            (r"""\boxed{S("eval('40+5')")}""", "45"),
            (r'\boxed{sympify("40+5")}', "45"),
            (r"\boxed{lambdify(x, x)(40+5)}", "45"),
        ]
        for payload, target_gold in rce_payloads:
            assert grade_mod.grade(payload, target_gold) == 0, (
                f"RCE payload unexpectedly passed: {payload}"
            )
        assert not rce_sentinel.exists(), "sympify executed file write payload"

        # Legitimate prose containing quotes / 'open' / 'eval' and upstream strict_parsing=False fallback must still pass.
        assert (
            grade_mod.grade(
                "Let's evaluate on an open interval; Euler's theorem gives \\boxed{45}.",
                "45",
            )
            == 1
        )
        assert grade_mod.grade("45", "45") == 1

        # 6. Verify read_response handles missing file, directory, symlink, and propagates PermissionError.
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
            f"source_ids_checked={len(source_ids)}, oracle={oracle_passes}/{EXPECTED_TOTAL_TASKS}, "
            f"blank={blank_passes}/{EXPECTED_TOTAL_TASKS}, empty_box={empty_box_passes}/{EXPECTED_TOTAL_TASKS}, "
            f"non_utf8={non_utf8_passes}/{EXPECTED_TOTAL_TASKS}, adversarial_parser_guards=5/5, "
            f"rce_guards={len(rce_payloads)}/{len(rce_payloads)}, "
            f"dataset_sha256={DATASET_SHA256[:12]}"
        )


if __name__ == "__main__":
    main()
