"""Grade a submitted Python file with upstream ClassEval tests and success criteria."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile


def grade(candidate: Path, tests_dir: Path, output_dir: Path) -> dict:
    candidate = candidate.resolve()
    tests_dir = tests_dir.resolve()
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    reward_path = output_dir / "reward.txt"
    reward_path.unlink(missing_ok=True)
    (output_dir / "details.json").unlink(missing_ok=True)

    # Load trusted inputs first, even if no answer was submitted. A broken
    # verifier is not a model failure, so let these errors propagate.
    sys.path.insert(0, str(tests_dir / "upstream"))
    try:
        import test_pipeline
    finally:
        sys.path.pop(0)
    row = json.loads((tests_dir / "task_data.json").read_text())
    test_code = (tests_dir / "test_code.txt").read_text()
    compile(test_code, str(tests_dir / "test_code.txt"), "exec")
    test_classes = row["test_classes"]
    imports = "\n".join(row["import_statement"])
    if not isinstance(test_classes, list) or not test_classes:
        raise ValueError("Missing trusted ClassEval test classes")

    result = {"reward": 0, "test_classes": {}, "kind": "ClassEval class-level pass@1"}
    try:
        answer = candidate.read_bytes()
    except (FileNotFoundError, IsADirectoryError):
        result["candidate_status"] = "missing_or_invalid"
    else:
        # Open the log before upstream's exception-catching test runner.
        log_path = output_dir / "unittest.log"
        with log_path.open("a", encoding="utf-8"):
            pass
        auto = test_pipeline.AutoTest.__new__(test_pipeline.AutoTest)
        # This is a source file, not a chat transcript. Compile it as its
        # own module body so its docstring and future imports keep their
        # semantics despite the upstream imports and appended test code.
        code = imports + "\n" + (
            f"exec(compile({answer!r}, {str(candidate)!r}, 'exec', "
            "dont_inherit=True), globals())"
        )
        old_log_output = test_pipeline.PathUtil.__dict__["log_output_data"]
        test_pipeline.PathUtil.log_output_data = staticmethod(lambda *_: str(log_path))
        try:
            with tempfile.TemporaryDirectory(prefix="classeval-verifier-") as temporary:
                work = Path(temporary)
                previous = Path.cwd()
                sys.path.insert(0, str(work))
                try:
                    os.chdir(work)
                    auto.gen_py_file("classeval_candidate", [code], test_code)
                    classes = auto.test(1, "classeval_candidate", test_classes, "candidate")[
                        "classeval_candidate_0"
                    ]
                    result["test_classes"] = classes
                    result["reward"] = int(
                        bool(classes) and all(auto.get_test_answer(v) == "success" for v in classes.values())
                    )
                    result["tests_run"] = sum(v["testsRun"] for v in classes.values())
                finally:
                    os.chdir(previous)
                    sys.path.remove(str(work))
                    sys.modules.pop("classeval_candidate_0", None)
        finally:
            test_pipeline.PathUtil.log_output_data = old_log_output

    (output_dir / "details.json").write_text(json.dumps(result, indent=2))
    reward_path.write_text(f"{result['reward']}\n")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--tests-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(grade(args.candidate, args.tests_dir, args.output_dir)))


if __name__ == "__main__":
    main()
