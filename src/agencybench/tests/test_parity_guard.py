from copy import deepcopy
from uuid import NAMESPACE_URL, uuid5

import pytest

from agencybench.parity_guard import cohort_summary, PROPOSED_MODEL, main
from agencybench.registry import PROPOSED_PARITY_TASK_IDS, SCENARIO_BY_TASK_ID
from agencybench.pins import PINS


def cohort(round_=1):
    return [{"task_id": task, "round": round_, "native_measured_score": 0.0,
             "native_receipt": {"run_id": str(uuid5(NAMESPACE_URL,f"native:{task}:{round_}")),
                                "scenario_fingerprint": PINS[SCENARIO_BY_TASK_ID[task].scenario_id],
                                "model_name": PROPOSED_MODEL, "valid": True, "native_exit_code": 0,
                                "fresh_report": True, "query_requests": 2,
                                "provider_failed": False, "unattributed_runner_failure": False},
             "harbor_result": {"id": str(uuid5(NAMESPACE_URL, f"fixture:{task}:{round_}")),
                               "reward_valid": True, "task_name": SCENARIO_BY_TASK_ID[task].registry_name,
                               "agent_info": {"name":"agencybench-controller"},
                               "config": {"agent":{"model_name":PROPOSED_MODEL,"kwargs":{"inner_agent":"sii"}}},
                               "verifier_result": {"rewards": {"reward": 0.0}}}}
            for task in PROPOSED_PARITY_TASK_IDS]


def test_complete_cohort_preserves_real_zeros():
    s = cohort_summary(cohort(), 1)
    assert s["complete"] and s["native_mean"] == s["harbor_mean"] == 0


@pytest.mark.parametrize("mode", ["missing", "unknown_harbor", "unknown_native", "provider", "no_score"])
def test_incomplete_cohort_cannot_raise_mean_by_dropping_low_trial(mode):
    data = cohort()
    for row in data[1:]:
        row["native_measured_score"] = 1
        row["harbor_result"]["verifier_result"]["rewards"]["reward"] = 1
    if mode == "missing":
        del data[0]
    elif mode == "unknown_harbor":
        data[0]["harbor_result"]["reward_valid"] = False
    elif mode == "unknown_native":
        data[0]["native_receipt"]["unattributed_runner_failure"] = True
    elif mode == "provider":
        data[0]["native_receipt"]["provider_failed"] = True
    else:
        data[0]["native_measured_score"] = None
    s = cohort_summary(data, 1)
    assert not s["complete"] and s["valid_pairs"] == 5
    assert s["native_mean"] is s["harbor_mean"] is None


def test_duplicate_pair_is_rejected():
    rows = cohort()
    with pytest.raises(ValueError, match="duplicate"):
        cohort_summary(rows + [deepcopy(rows[0])], 1)


def test_harbor_registry_name_matches_real_result_shape():
    rows = cohort()
    row = next(x for x in rows if x["task_id"] == "agencybench-code-scenario-01")
    result = row["harbor_result"]
    # Harbor's actual serialized result.json uses registry_name, not task_id.
    assert result["task_name"] == "gair-nlp/agencybench-code-scenario-01"
    assert cohort_summary(rows, 1)["complete"]
    result["task_name"] = row["task_id"]
    assert not cohort_summary(rows, 1)["complete"]


def test_duplicate_harbor_receipt_across_rounds_is_rejected():
    rows = cohort(1) + cohort(2)
    rows[-1]["harbor_result"]["id"] = rows[5]["harbor_result"]["id"]
    with pytest.raises(ValueError, match="Duplicate Harbor trial id"):
        cohort_summary(rows, 2)


def test_boolean_round_cannot_alias_integer_round():
    rows = cohort()
    rows[0]["round"] = True
    with pytest.raises(ValueError, match="Unexpected or duplicate pair"):
        cohort_summary(rows, 1)


def test_missing_harbor_trial_id_blocks_mean():
    rows = cohort()
    del rows[0]["harbor_result"]["id"]
    summary = cohort_summary(rows, 1)
    assert summary["valid_pairs"] == 5
    assert summary["harbor_mean"] is None


@pytest.mark.parametrize("mode", ["oracle", "fixture", "wrong_model", "wrong_native_model"])
def test_control_or_wrong_model_cannot_enter_sii_parity(mode):
    rows=cohort()
    if mode=="oracle":
        rows[0]["harbor_result"]["agent_info"]["name"]="oracle"
    elif mode=="fixture":
        rows[0]["harbor_result"]["config"]["agent"]["kwargs"]["inner_agent"]="fixture"
    elif mode=="wrong_model":
        rows[0]["harbor_result"]["config"]["agent"]["model_name"]="wrong"
    else:
        rows[0]["native_receipt"]["model_name"]="wrong"
    assert cohort_summary(rows,1)["valid_pairs"]==5
    assert cohort_summary(rows,1)["harbor_mean"] is None


def test_duplicate_native_run_uuid_is_rejected():
    rows=cohort(1)+cohort(2)
    rows[-1]["native_receipt"]["run_id"]=rows[5]["native_receipt"]["run_id"]
    with pytest.raises(ValueError,match="Duplicate native run id"):
        cohort_summary(rows,2)


@pytest.mark.parametrize("rounds,model", [(1,PROPOSED_MODEL),(3,"wrong")])
def test_cli_requires_predeclared_plan(tmp_path, monkeypatch, rounds, model):
    import json
    import sys
    path=tmp_path/"manifest.json";path.write_text(json.dumps({"rounds":rounds,"model_name":model,"pairs":[]}))
    monkeypatch.setattr(sys,"argv",["parity_guard",str(path)])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code==2


def test_native_receipt_cannot_be_swapped_between_tasks():
    rows=cohort()
    rows[0]["native_receipt"]["scenario_fingerprint"]=rows[1]["native_receipt"]["scenario_fingerprint"]
    s=cohort_summary(rows,1)
    assert s["valid_pairs"]==5 and s["native_mean"] is None
    assert any(row[2]=="wrong_native_scenario" for row in s["incomplete_pairs"])
