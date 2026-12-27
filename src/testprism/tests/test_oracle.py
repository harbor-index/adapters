import json
import os
import tarfile

import pytest

from testprism.oracle import write_oracle
from testprism.oracle_support import result


def test_oracle_packages_unchanged_runner_and_deterministic_reference(tmp_path):
    task = tmp_path / "from-terminal-bench-2/task"
    panel = tmp_path / "patch_sets/task"
    panel.mkdir(parents=True)
    (panel / "manifest.json").write_text(json.dumps({
        "oracle": {"f2p_tests": ["test_a", "test_b"], "p2p_tests": ["test_b", "test_c"]},
    }))
    tests = task / "tests"
    tests.mkdir(parents=True)
    (task / "task.yaml").write_text("parser_name: pytest\n")
    runner = b"#!/bin/bash\r\ncd /app\r\npytest -v /app/tests\r\n"
    (task / "run-tests.sh").write_bytes(runner)
    (tests / "test_example.py").write_bytes(b"def test_a(): pass\n")
    for name in (".DS_Store", ".meta", "compiled.pyc", "solution.sh"):
        (tests / name).touch()
    (tests / "__pycache__").mkdir()
    (tests / "config.json").write_text(json.dumps({
        "instance_id": "task", "test_patch": "reference tests", "patch": "private code",
    }))
    for name in ("test_data/input.txt", "deveval_source_repo/unit_tests/private.py",
                 "deveval_source_repo/repo_config.json", "deveval_source_repo/bin/tool"):
        path = task / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("original\n")

    first, second = tmp_path / "first", tmp_path / "second"
    write_oracle(task, panel, first, "/app")
    os.utime(tests / "test_example.py", (987654321, 987654321))
    write_oracle(task, panel, second, "/app")
    archive = "agent-tests/reference.tar"
    assert (first / archive).read_bytes() == (second / archive).read_bytes()
    assert (first / "agent-tests/run-tests.sh").stat().st_mode & 0o111
    assert 'bash "$TEST_DIR/run-tests.sh"' in (first / "agent-tests/run-tests.sh").read_text()
    assert "cd -- /app" in (first / "solve.sh").read_text()

    with tarfile.open(first / archive) as bundle:
        def read(path):
            return bundle.extractfile(f"reference/{path}").read()

        assert read("runner.sh") == runner
        assert read("tests/test_example.py") == (tests / "test_example.py").read_bytes()
        assert json.loads(read("tests/config.json")) == {"instance_id": "task", "test_patch": "reference tests"}
        assert json.loads(read("results.json")) == {"parser": "pytest", "tests": ["test_a", "test_b", "test_c"]}
        assert read("test_data/input.txt") == b"original\n"
        assert read("deveval/unit_tests/private.py") == b"original\n"
        assert read("install.sh").decode().splitlines() == [
            'stage "$reference/deveval/unit_tests" /app/unit_tests',
            'stage "$reference/tests" /app/tests',
            'stage "$reference/test_data" /protected/test_data',
        ]
        assert set(bundle.getnames()) == {
            "reference", "reference/runner.sh", "reference/result.py", "reference/results.json",
            "reference/install.sh", "reference/tests", "reference/tests/test_example.py",
            "reference/tests/config.json", "reference/test_data", "reference/test_data/input.txt",
            "reference/deveval", "reference/deveval/unit_tests", "reference/deveval/unit_tests/private.py",
        }
        for member in bundle.getmembers():
            assert (member.uid, member.gid, member.mtime, member.uname, member.gname) == (0, 0, 0, "root", "root")
        assert bundle.getmember("reference/runner.sh").mode == 0o755


@pytest.mark.parametrize(
    "parser,content,expected",
    [
        ("pytest", "test_demo.py::test_a PASSED [50%]\n=== short test summary info ===\n"
                   "FAILED test_demo.py::test_b - AssertionError\n", {"test_a": True, "test_b": False}),
        ("swebench", "SWEBench results starts here\nPASSED\nSWEBench results ends here\n", {"tests": True}),
        ("sweperf", "SWE-Perf results starts here\nFAILED\nSWE-Perf results ends here\n", {"tests": False}),
        ("swepolybench", "SWEPolyBench results starts here\nfeature :: PASSED\nother :: FAILED\n"
                         "SWEPolyBench results ends here\n", {"feature": True, "other": False}),
    ],
)
def test_parses_upstream_formats(parser, content, expected):
    assert result.parse(parser, content) == expected
    assert result.verdict(parser, list(expected), content, 0) == int(not all(expected.values()))


def test_missing_expected_results_do_not_pass():
    with pytest.raises(ValueError, match="Missing trusted results"):
        result.verdict("pytest", ["test_a"], "test_demo.py::test_b PASSED\n", 0)
