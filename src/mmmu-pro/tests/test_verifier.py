import json
import random

import pytest

from conftest import upstream_eval, verifier_module

OPTIONS = [f"option text {i}" for i in range(10)]
LETTERS = [chr(ord("A") + i) for i in range(10)]

RESPONSES = [
    "Answer: B",
    "Some reasoning.\nAnswer: J",
    "Answer: (C)",
    "Answer: C. option text 2",
    "I think the answer is (D).",
    "The answer is E because it fits.",
    "So the correct choice is F.",
    "Between (A) and (B), the better one is (B).",
    "Answer: A or B",
    "the correct one is option text 7 for sure here",
    "Answer:",
    "The image shows a graph. Answer: G\nWait, actually Answer: H",
    "no letter here at all",
    "",
    "A",
    "Answer: The answer is D",
]


class FakeRng:
    def choice(self, seq):
        return "RANDOM"


@pytest.fixture(scope="module")
def ours():
    return verifier_module()


@pytest.mark.parametrize("response", RESPONSES)
def test_parse_matches_upstream(ours, response, monkeypatch):
    up = upstream_eval()
    monkeypatch.setattr(random, "choice", lambda seq: "RANDOM")
    index2ans, choices = up["get_multi_choice_info"](OPTIONS)
    expected = up["parse_multi_choice_response"](response, choices, index2ans)
    got = ours.parse_multi_choice_response(response, choices, index2ans, FakeRng())
    assert got == expected


@pytest.mark.parametrize("letter", LETTERS)
def test_oracle_line_scores_one(ours, letter):
    config = {"task_id": "t", "options": OPTIONS, "answer": letter}
    assert ours.score(f"Answer: {letter}\n", config)["reward"] == 1


def test_random_pick_is_per_task_and_stable(ours):
    config = {"task_id": "standard-test-art-1", "options": OPTIONS, "answer": "A"}
    first = ours.score("", config)["pred"]
    assert first in LETTERS
    assert all(ours.score("", config)["pred"] == first for _ in range(5))


def test_main_missing_and_present(ours, tmp_path, monkeypatch):
    config = {"task_id": "t", "upstream_id": "x", "setting": "standard", "options": OPTIONS, "answer": "C"}
    (tmp_path / "config.json").write_text(json.dumps(config))
    monkeypatch.setattr(ours, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(ours, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(ours, "RESPONSE_PATH", tmp_path / "response.txt")

    ours.main()
    assert (tmp_path / "logs" / "reward.txt").read_text() == "0"
    assert json.loads((tmp_path / "logs" / "details.json").read_text())["response_found"] is False

    (tmp_path / "response.txt").write_text("Step by step...\nAnswer: C")
    ours.main()
    assert (tmp_path / "logs" / "reward.txt").read_text() == "1"
    assert not (tmp_path / "logs" / "reward.json").exists()
