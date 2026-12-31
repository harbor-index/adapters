"""Offline tests for the separate verifier's verdict check (task-template/tests/score.py)."""

import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest

from wildagteval import adapter as A

TEMPLATE = Path(A.__file__).parent / "task-template"
EXPECTED = {"setting": "unclear", "conversation": "Conv_user1_A", "target": "Turn0_Step1_power_on"}


def load_score():
    loader = importlib.machinery.SourceFileLoader("wildagt_score", str(TEMPLATE / "tests" / "score.py"))
    spec = importlib.util.spec_from_loader("wildagt_score", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def verdict(passed=True, conversation="Conv_user1_A", target="Turn0_Step1_power_on"):
    t, s, fn = target.split("_", 2)
    status = "Status: ✅ PASS" if passed else "Status: ❌ FAIL"
    return {
        "passed": passed,
        "result_file": "%s_TurnLevelTF_%s.json" % (conversation, target),
        "result": {"filename": conversation + ".jsonl",
                   "query_results": [{"target_function": fn, "target_location": "Turn %s, Step %s" % (t[4:], s[4:])}]},
        "analysis": "SUMMARY\n   %s\n" % status,
    }


@pytest.fixture
def run(tmp_path):
    score = load_score()
    exp = tmp_path / "expected.json"
    exp.write_text(json.dumps(EXPECTED))
    out = tmp_path / "logs"
    out.mkdir()

    def _run(v):
        path = tmp_path / "score.json"
        if v is not None:
            path.write_text(v if isinstance(v, str) else json.dumps(v))
        return score.check(str(path), str(exp), str(out))

    _run.score = score
    _run.out = out
    return _run


def test_pass_and_normal_fail_are_scores(run):
    assert run(verdict(passed=True)) is True
    assert (run.out / "analysis.txt").exists() and (run.out / "score.json").exists()
    assert run(verdict(passed=False)) is False


def test_wrong_task_verdict_is_not_a_score(run):
    with pytest.raises(run.score.NoVerdict, match="does not match this test point"):
        run(verdict(target="Turn1_Step0_power_on"))
    with pytest.raises(run.score.NoVerdict, match="does not match this test point"):
        run(verdict(conversation="Conv_user2_B"))


def test_missing_or_malformed_verdict_is_not_a_score(run):
    with pytest.raises(run.score.NoVerdict, match="no verdict was collected"):
        run(None)
    with pytest.raises(run.score.NoVerdict, match="not valid JSON"):
        run("{oops")
    with pytest.raises(run.score.NoVerdict, match="no verdict"):
        run({"error": "upstream evaluation error: boom"})
    v = verdict()
    v["analysis"] = "Status: ❌ FAIL"  # verdict and analysis disagree
    with pytest.raises(run.score.NoVerdict, match="analysis status"):
        run(v)


def test_task_runs_the_verifier_separately_on_the_collected_verdict():
    tomllib = pytest.importorskip("tomllib")  # Python 3.11+
    cfg = tomllib.loads((TEMPLATE / "task.toml").read_text())
    assert cfg["verifier"]["environment_mode"] == "separate"
    hook = cfg["verifier"]["collect"][0]
    assert hook["service"] == "wildagt-runtime" and "settle.py" in hook["command"]
    art = cfg["artifacts"][0]
    assert art["service"] == "wildagt-runtime" and art["source"] == "/var/lib/wildagt/verdict"
    assert load_score().VERDICT.startswith(art["source"] + "/")
    assert "/var/lib/wildagt/verdict" in (TEMPLATE / "environment" / "runtime" / "settle.py").read_text()
    dockerfile = (TEMPLATE / "tests" / "Dockerfile").read_text()
    assert "COPY test.sh score.py expected.json /tests/" in dockerfile
