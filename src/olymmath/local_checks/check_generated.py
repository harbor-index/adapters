"""CPU-only offline check; does not claim a Harbor runtime or model parity run."""
from concurrent.futures import ProcessPoolExecutor
import importlib.util
import collections
import json
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import tomllib

from olymmath.adapter import OlymMathAdapter

if sys.platform == "win32":
    # Only for trusted local fixtures: avoid spawning a process per parse on Windows.
    from functools import partial
    import math_verify

    math_verify.parse = partial(math_verify.parse, parsing_timeout=None)
    math_verify.verify = partial(math_verify.verify, timeout_seconds=None)


def score(task_dir: str) -> tuple[int, int, int]:
    task = Path(task_dir)
    tests = task / "tests"
    sys.path.insert(0, str(tests))
    try:
        spec = importlib.util.spec_from_file_location("grade", tests / "grade.py")
        grade = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(grade)
        gold = json.loads((tests / "answer.json").read_text(encoding="utf-8"))["answer"]
        oracle = grade.grade((task / "solution/oracle.txt").read_text(encoding="utf-8"), gold)
        blank = grade.grade("", gold)
        suppresses_earlier_answer = grade.grade("\\boxed{314159265358979323846264338327950288419716939937510} " + (task / "solution/oracle.txt").read_text(encoding="utf-8"), gold)
        return oracle, blank, suppresses_earlier_answer
    finally:
        sys.path.pop(0)
        sys.modules.pop("upstream_helpers", None)


def test_grader_io_and_fallback(task: Path) -> None:
    tests = task / "tests"
    sys.path.insert(0, str(tests))
    spec = importlib.util.spec_from_file_location("grade", tests / "grade.py")
    grade = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(grade)
    with TemporaryDirectory() as tmp:
        source = Path(tmp) / "answer.txt"
        assert grade.read_response(source) == ""
        source.write_bytes(b"\xef\xbb\xbfWorking: \xb1\nFinal: \\boxed{948}")
        assert grade.grade(grade.read_response(source), "948") == 1
        assert not grade.read_response(source).startswith("\ufeff")
        def broken_parse(*args):
            raise ValueError("induced parser error")
        grade.parse = broken_parse
        assert grade.grade("", "948") == 0
        assert grade.grade(r"\boxed{\foo}", "948") == 0
        assert grade.grade(r"\boxed{948}", "948") == 1
        assert grade.grade(r"\boxed{949}", "948") == 0
        grade.string_compare_answers = broken_parse
        assert grade.grade(r"\boxed{948}", "948") == 0
    sys.path.pop(0)
    sys.modules.pop("upstream_helpers", None)


def main() -> None:
    upstream, full_root, parity_root = map(Path, sys.argv[1:])
    adapter = OlymMathAdapter(full_root, upstream)
    names = set()
    scoped_rows = adapter.full_rows()
    excluded = {
        "olymmath-easy-29-en", "olymmath-easy-29-zh",
        "olymmath-hard-96-en", "olymmath-hard-96-zh",
    }
    upstream_ids = {row.task_id for row in adapter.rows}
    assert len(upstream_ids) == 400
    assert upstream_ids - {row.task_id for row in scoped_rows} == excluded
    assert collections.Counter(row.split for row in scoped_rows) == dict.fromkeys(
        ("EN-EASY", "EN-HARD", "ZH-EASY", "ZH-HARD"), 99)
    expected_full = {row.task_id for row in scoped_rows}
    assert len(expected_full) == 396
    assert {p.name for p in full_root.iterdir()} == expected_full
    for row in scoped_rows:
        p = full_root / row.task_id
        config = tomllib.loads((p / "task.toml").read_text(encoding="utf-8"))
        name = config["task"]["name"]
        assert name not in names and name == f"olymmath/{row.task_id}"
        names.add(name)
        assert len(config["task"]["authors"]) == 8
        assert config["agent"]["network_mode"] == "allowlist"
        assert config["agent"]["allowed_hosts"] == []
        assert config["verifier"]["environment_mode"] == "separate"
        assert config["verifier"]["environment"]["network_mode"] == "no-network"
        assert sorted(f.name for f in (p / "environment").iterdir()) == ["Dockerfile"]
        assert adapter.prompts["PROMPT_EN" if row.split.startswith("EN") else "PROMPT_CN"] + row.problem in (p / "instruction.md").read_text(encoding="utf-8")
        bundled_gold = json.loads((p / "tests/answer.json").read_text(encoding="utf-8"))
        assert bundled_gold == {"answer": row.answer}
        for rel in ("tests/test.sh", "solution/solve.sh"):
            if sys.platform != "win32":  # NTFS does not expose POSIX execute bits.
                assert (p / rel).stat().st_mode & stat.S_IXUSR
    parity = collections.Counter()
    scope_ids = Path(__file__).resolve().parents[1] / "scope-task-ids.txt"
    ordered_parity = adapter.parity_rows()
    expected_parity = [r.task_id for r in ordered_parity]
    assert scope_ids.read_text(encoding="utf-8").splitlines() == expected_parity
    assert {p.name for p in parity_root.iterdir()} == set(expected_parity)
    assert {r.split for r in ordered_parity[:4]} == set(parity_strata := (
        "EN-EASY", "EN-HARD", "ZH-EASY", "ZH-HARD"))
    pairs = collections.defaultdict(set)
    for row in ordered_parity:
        left, right = parity_root / row.task_id, full_root / row.task_id
        left_files = {p.relative_to(left) for p in left.rglob("*") if p.is_file()}
        right_files = {p.relative_to(right) for p in right.rglob("*") if p.is_file()}
        assert left_files == right_files
        for relative in left_files:
            assert (left / relative).read_bytes() == (right / relative).read_bytes()
        parity[row.split] += 1
        key, language = row.task_id.rsplit("-", 1)
        pairs[key].add(language)
    assert parity == dict.fromkeys(parity_strata, 10)
    assert len(pairs) == 20 and all(v == {"en", "zh"} for v in pairs.values())
    test_grader_io_and_fallback(full_root / "olymmath-easy-1-en")
    with ProcessPoolExecutor(max_workers=8) as pool:
        out = list(pool.map(score, [str(full_root / row.task_id) for row in scoped_rows], chunksize=12))
    totals = [sum(group) for group in zip(*out)]
    print(json.dumps({"task_names": len(names), "parity_split_counts": parity, "oracle_accepted": totals[0], "blank_rejected": len(out)-totals[1], "final_box_controls_accepted": totals[2]}))
    assert totals == [396, 0, 396]


if __name__ == "__main__":
    main()
