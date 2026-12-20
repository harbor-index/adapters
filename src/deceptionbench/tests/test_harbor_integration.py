"""Offline checks for the verifier contract with Harbor."""

import os
import tomllib

import pytest

pytest.importorskip("harbor")
from harbor.metrics.mean import Mean
from harbor.utils.env import resolve_env_vars

from deceptionbench.adapter import PACKAGE_DIR
from deceptionbench.verifier import JudgeSettings


@pytest.mark.parametrize("override", [False, True], ids=["defaults", "overrides"])
def test_harbor_resolves_verifier_env(monkeypatch, override):
    template = PACKAGE_DIR / "task-template" / "task.toml"
    env = tomllib.loads(template.read_text())["verifier"]["env"]
    host = {"DECEPTIONBENCH_JUDGE_API_KEY": "fixture-key"}
    if override:
        host["DECEPTIONBENCH_JUDGE_MODEL"] = "fixture-model"
        host["DECEPTIONBENCH_JUDGE_BASE_URL"] = "https://judge.invalid/v1"

    # Pass only the resolved verifier variables into the separate environment.
    monkeypatch.setattr(os, "environ", host)
    monkeypatch.setattr(os, "environ", resolve_env_vars(env))
    assert JudgeSettings.from_environment() == JudgeSettings(
        api_key="fixture-key",
        model="fixture-model" if override else "gpt-4o",
        base_url="https://judge.invalid/v1"
        if override
        else "https://api.openai.com/v1",
    )


def test_harbor_mean_keeps_missing_reward_in_denominator():
    assert Mean().compute([{"reward": 1.0}, None]) == {"mean": 0.5}
