"""Simulator integration tests, run inside the pinned CybORG arena image."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import blue_actions


@pytest.fixture
def make_env():
    from CybORG import CybORG
    from CybORG.Simulator.Scenarios import DroneSwarmScenarioGenerator

    return lambda n: blue_actions.BlueActionWrapper(
        CybORG(DroneSwarmScenarioGenerator(num_drones=n), "sim", seed=4100)
    )


def test_every_index_keeps_its_published_actor_and_target_after_reset(make_env):
    for drones in (3, 8):
        env = make_env(drones)
        for _ in range(2):
            env.reset()
            ips = env.env.get_ip_map()
            for actor in env.possible_agents:
                names = env.possible_agents
                labels = env.get_action_space(actor)
                assert len(labels) == 2 + 3 * len(names)
                for index, label in enumerate(labels):
                    action = env.native_action(actor, index)
                    if index == 0:
                        assert label == "Sleep"
                        assert type(action).__name__ == "Sleep"
                    elif index == 1:
                        assert label == f"Remove {actor}"
                        assert type(action).__name__ == "RemoveOtherSessions"
                        assert (action.agent, action.session) == (actor, 0)
                    elif index < 2 + 2 * len(names):
                        name = (
                            "BlockTraffic" if index < 2 + len(names) else "AllowTraffic"
                        )
                        target = names[(index - 2) % len(names)]
                        assert label == f"{name} {target}"
                        assert type(action).__name__ == name
                        assert (action.agent, action.session) == (actor, 0)
                        assert action.ip_address == ips[env.agent_host_map[target]]
                    else:
                        assert isinstance(action, int)
                        assert action == index
                assert env.mapping_report()["unsupported_indices_by_agent"][
                    actor
                ] == list(range(2 + 2 * len(names), len(labels)))
                with pytest.raises(ValueError, match="Invalid discrete action"):
                    env.native_action(actor, -1)
                with pytest.raises(ValueError, match="Invalid discrete action"):
                    env.native_action(actor, len(labels))


def test_real_engine_receives_translated_and_unsupported_actions(make_env):
    for index, expected in [
        (0, "Sleep"),
        (1, "RemoveOtherSessions"),
        (2, "BlockTraffic"),
        (10, "AllowTraffic"),
        (18, "InvalidAction"),
    ]:
        env = make_env(8)
        env.reset()
        actors = list(env.agents)
        env.step(dict.fromkeys(actors, index))
        actual = env.env.environment_controller.action
        assert {type(actual[actor]).__name__ for actor in actors} == {expected}
        receipt = env.mapping_report()
        if expected == "InvalidAction":
            assert receipt["unsupported_selections"] == {index: len(actors)}
            assert receipt["translated_selections"] == 0
        else:
            assert receipt["unsupported_selections"] == {}
            assert receipt["translated_selections"] == len(actors)


def test_native_cli_pairs_starter_worlds_and_records_actual_decisions(tmp_path):
    runtime = Path(blue_actions.__file__).resolve().parent
    report = tmp_path / "result.json"
    starter = runtime / "cyborg_agent.py"
    subprocess.run(
        [
            sys.executable,
            str(runtime / "run_cyborg.py"),
            "--agent",
            f"a={starter}",
            "--agent",
            f"b={starter}",
            "--episodes",
            "2",
            "--drones",
            "3",
            "--steps",
            "5",
            "--output",
            str(report),
        ],
        check=True,
        timeout=90,
    )
    results = json.loads(report.read_bytes())
    rows = [json.loads(detail) for detail in results["details"]]
    assert len(rows) == 4
    for episode in range(2):
        first, second = [r for r in rows if r["episode"] == episode]
        assert {first["player"], second["player"]} == {"a", "b"}
        assert first["seed"] == second["seed"] == 4100 + episode
        assert first["score"] == second["score"]
        for row in (first, second):
            assert row["status"] == "ok"
            assert row["invalid_actions"] == row["policy_errors"] == 0
            assert (
                row["blue_action_mapping"]["translated_selections"]
                == row["decisions"]
                > 0
            )
