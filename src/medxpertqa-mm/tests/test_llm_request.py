"""The adapter's requests equal the ones recorded from the original harness."""

import base64
import copy
import json
from pathlib import Path

import pytest

from medxpertqa_mm import check_fidelity, llm_request

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "upstream_requests.json").read_text()
)
IMAGE = base64.b64decode(FIXTURE["placeholder_image_b64"])
CASES = FIXTURE["cases"]


def _adapter_requests(case, temperature=0):
    names = llm_request.parse_instruction(case["instruction"]).image_names
    requests = check_fidelity.adapter_requests(
        case["instruction"], [IMAGE] * len(names), case["model"], temperature
    )
    return [check_fidelity.hash_images(r) for r in requests]


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c['model']}:{c['id']}")
def test_requests_match_upstream(case):
    assert _adapter_requests(case) == case["upstream_requests"]


def test_fixture_covers_both_upstream_branches():
    models = {case["model"] for case in CASES}
    assert any(llm_request.uses_reasoning_branch(m) for m in models)
    assert any(not llm_request.uses_reasoning_branch(m) for m in models)
    multi_image = [
        c for c in CASES if len(_adapter_requests(c)[0]["messages"][-1]["content"]) > 2
    ]
    assert multi_image, "need at least one question with several images"


def test_comparison_detects_a_changed_parameter():
    case = next(c for c in CASES if not llm_request.uses_reasoning_branch(c["model"]))
    assert _adapter_requests(case, temperature=0.5) != case["upstream_requests"]


def test_comparison_detects_a_changed_prompt():
    case = copy.deepcopy(CASES[0])
    case["instruction"] = case["instruction"].replace("Q: ", "Q:  ", 1)
    assert _adapter_requests(case) != case["upstream_requests"]


def test_overrides_only_change_what_they_name():
    messages = [{"role": "user", "content": "x"}]
    base = llm_request.build_payload("some-model", messages)
    changed = llm_request.build_payload(
        "some-model",
        messages,
        drop_params=("logprobs", "temperature"),
        token_param="max_completion_tokens",
        max_tokens=8192,
    )
    assert base == {
        "messages": messages,
        "model": "some-model",
        "temperature": 0.0,
        "max_tokens": 2048,
        "logprobs": True,
        "seed": 0,
    }
    assert changed == {
        "messages": messages,
        "model": "some-model",
        "max_completion_tokens": 8192,
        "seed": 0,
    }
