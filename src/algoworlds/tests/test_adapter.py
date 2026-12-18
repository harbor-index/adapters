"""Offline checks for the AlgoWorlds adapter.

Generation tests need an AlgoWorlds checkout at the pinned commit; set
``ALGOWORLDS_REPO=/path/to/AlgoWorlds`` to run them, otherwise they skip.
"""

from __future__ import annotations

import importlib.util
import itertools
import json
import os
import re
import subprocess
import sys
import tomllib
import types
from pathlib import Path

import pytest

from algoworlds.adapter import (
    DECISIONS_DIR,
    DEFAULT_AGENT_ALLOWED_HOSTS,
    MCP_SERVER_NAME,
    MCP_URL,
    RUNTIME_SERVICE,
    AlgoworldsAdapter,
    in_parity_subset,
    task_id_for,
)

ADAPTER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADAPTER_ROOT / "parity_agent"))

FAMILIES = (
    "transit_routing",
    "basket_assembly",
    "station_siting",
    "authorization_planning",
    "series_portfolio",
    "machine_layout",
    "sequential_matching",
    "fleet_dispatch",
    "evidence_joined_routing",
    "migration_portfolio",
)
ALL_WORLD_IDS = [
    f"algoworlds/{family}/{level}/instance-{index}/{interface}"
    for family, level, index, interface in itertools.product(
        FAMILIES, ("L1", "L2", "L3", "L4"), (1, 2, 3), ("direct", "mediated")
    )
]
UPSTREAM = os.environ.get("ALGOWORLDS_REPO")


def test_task_ids_are_unique_and_registry_safe() -> None:
    ids = [task_id_for(w) for w in ALL_WORLD_IDS]
    assert len(set(ids)) == 240
    assert all(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", i) for i in ids)
    assert task_id_for("algoworlds/fleet_dispatch/L2/instance-3/mediated") == (
        "fleet-dispatch-l2-instance-3-mediated"
    )


def test_parity_subset_covers_every_family_level_and_interface() -> None:
    chosen = []
    for world_id in ALL_WORLD_IDS:
        _, family, level, instance, interface = world_id.split("/")
        record = {
            "task_family_id": family,
            "workload_level": level,
            "instance_index": int(instance.split("-")[1]),
            "tool_interface": interface,
        }
        if in_parity_subset(record):
            chosen.append((family, level, interface))
    playable = [f for f in FAMILIES if f != "evidence_joined_routing"]
    assert len(chosen) == 36
    assert {(f, l) for f, l, _ in chosen} == set(itertools.product(playable, ("L1", "L2", "L3", "L4")))
    assert sum(1 for *_, i in chosen if i == "direct") == 18


def test_original_side_parity_worlds_match_the_adapter_subset() -> None:
    import subprocess

    listed = subprocess.run(
        [sys.executable, str(ADAPTER_ROOT / "parity" / "parity_worlds.py")],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    expected = []
    for world_id in ALL_WORLD_IDS:
        _, family, level, instance, interface = world_id.split("/")
        record = {
            "task_family_id": family,
            "workload_level": level,
            "instance_index": int(instance.split("-")[1]),
            "tool_interface": interface,
        }
        if in_parity_subset(record):
            expected.append(world_id)
    assert sorted(listed) == sorted(expected)


def test_every_world_has_an_oracle_decision() -> None:
    decisions: dict[str, dict] = {}
    for path in DECISIONS_DIR.glob("*.json"):
        decisions.update(json.loads(path.read_text(encoding="utf-8")))
    assert sorted(decisions) == sorted(ALL_WORLD_IDS)
    assert all(isinstance(d, dict) and d for d in decisions.values())


def test_split_instruction_recovers_prompts_verbatim() -> None:
    from run_algoworlds_llm_agent import split_instruction

    template = (ADAPTER_ROOT / "src" / "algoworlds" / "task-template" / "instruction.md").read_text()
    environment = "# Env\n\nTool costs `<x>` {braces} and </request> look-alikes.\n"
    request = "Find the optimum.\n"
    text = template.replace("{environment}", environment.rstrip("\n")).replace(
        "{request}", request.rstrip("\n")
    )
    assert split_instruction(text) == (environment, request)


@pytest.mark.skipif(not UPSTREAM, reason="set ALGOWORLDS_REPO to an AlgoWorlds checkout")
def test_generated_tasks_are_complete(tmp_path: Path) -> None:
    AlgoworldsAdapter(tmp_path, algoworlds_repo=Path(UPSTREAM), split="parity").run()
    tasks = sorted(p for p in tmp_path.iterdir() if p.is_dir())
    assert len(tasks) == 36
    for task in tasks:
        for relative in (
            "task.toml",
            "instruction.md",
            "environment/Dockerfile",
            "environment/docker-compose.yaml",
            "environment/runtime-server/Dockerfile",
            "environment/runtime-server/server.py",
            "environment/runtime-server/world.json",
            "environment/runtime-server/collect.py",
            "environment/runtime-server/constraints.txt",
            "solution/solve.sh",
            "tests/Dockerfile",
            "tests/test.sh",
            "tests/verify.py",
        ):
            assert (task / relative).is_file(), f"{task.name}: missing {relative}"
        config = tomllib.loads((task / "task.toml").read_text())
        assert config["task"]["name"] == f"algoworlds/{task.name}"
        assert config["environment"]["mcp_servers"][0]["url"] == MCP_URL
        assert config["environment"]["mcp_servers"][0]["name"] == MCP_SERVER_NAME
        assert RUNTIME_SERVICE in config["agent"]["allowed_hosts"]
        # Grading happens in its own container, from the runtime's snapshot.
        assert config["verifier"]["environment_mode"] == "separate"
        assert config["verifier"]["collect"][0]["service"] == RUNTIME_SERVICE
        assert config["artifacts"][0]["service"] == RUNTIME_SERVICE
        world_id = json.loads((task / "environment/runtime-server/world.json").read_text())[
            "algorithmic_world_id"
        ]
        assert task_id_for(world_id) == task.name
        placeholders = re.compile(
            r"\{(world_id|task_name|description|hidden_instance_id|task_family_(id|name)|"
            r"workload_level(_lc)?|instance_index|tool_interface|objective_sense|difficulty|"
            r"mcp_url|mcp_server_name|runtime_service|submit_tool|decision_json|agent_[a-z_]+|"
            r"cost_budget|manifest_sha256|upstream_commit|environment|request)\}"
        )
        for relative in (
            "task.toml",
            "instruction.md",
            "environment/runtime-server/world.json",
            "tests/verify.py",
            "solution/solve.sh",
        ):
            leftover = placeholders.findall((task / relative).read_text())
            assert not leftover, f"{task.name}/{relative}: unrendered {leftover}"
        # The agent's image must not receive any benchmark data.
        dockerfile = (task / "environment/Dockerfile").read_text()
        assert "COPY" not in dockerfile and "ADD " not in dockerfile
        # Nothing the agent can see names the benchmark or the world's id.
        for relative in ("instruction.md", "environment/Dockerfile"):
            text = (task / relative).read_text()
            assert "algoworld" not in text.lower(), f"{task.name}/{relative} names the benchmark"
            assert world_id not in text and task.name not in text
        for name in (MCP_SERVER_NAME, RUNTIME_SERVICE):
            assert "algoworld" not in name.lower()


def test_runtime_service_networking_keeps_the_private_listener_private() -> None:
    # Under an allowlist, a compose service without explicit networking is
    # moved into the agent's network namespace, which would expose the
    # runtime's loopback-only result listener to the agent.
    compose = (ADAPTER_ROOT / "src/algoworlds/task-template/environment/docker-compose.yaml").read_text()
    service = compose.split(f"  {RUNTIME_SERVICE}:\n", 1)[1]
    assert "    networks:\n      - default\n" in service
    assert re.findall(r'^\s+- "(\d+)"$', service, re.MULTILINE) == ["8000"]
    server = (ADAPTER_ROOT / "src/algoworlds/task-template/environment/runtime-server/server.py").read_text()
    assert 'host="127.0.0.1", port=PRIVATE_PORT' in server
    assert 'Route("/result"' not in server.split("public_app = ", 1)[1].split("private_app = ", 1)[0]


def test_parity_agent_uses_the_generated_mcp_server_name() -> None:
    agent = (ADAPTER_ROOT / "parity_agent/algoworlds_llm_agent.py").read_text()
    assert re.search(r'^MCP_SERVER_NAME = "([^"]+)"$', agent, re.MULTILINE).group(1) == MCP_SERVER_NAME


@pytest.mark.skipif(not UPSTREAM, reason="set ALGOWORLDS_REPO to an AlgoWorlds checkout")
@pytest.mark.parametrize(
    ("agent_network", "mode", "hosts"),
    [
        ("allowlist", "allowlist", [RUNTIME_SERVICE, *DEFAULT_AGENT_ALLOWED_HOSTS]),
        ("no-network", "allowlist", [RUNTIME_SERVICE]),
        ("public", "public", None),
    ],
)
def test_agent_network_options(tmp_path: Path, agent_network: str, mode: str, hosts: list[str] | None) -> None:
    task_id = "basket-assembly-l1-instance-1-direct"
    AlgoworldsAdapter(
        tmp_path, task_ids=[task_id], algoworlds_repo=Path(UPSTREAM), agent_network=agent_network
    ).run()
    agent = tomllib.loads((tmp_path / task_id / "task.toml").read_text())["agent"]
    assert agent["network_mode"] == mode
    assert agent.get("allowed_hosts") == hosts


def test_agent_image_pins_match_the_runtime_constraints() -> None:
    environment = ADAPTER_ROOT / "src/algoworlds/task-template/environment"
    pins = dict(re.findall(r"^\s+([A-Za-z0-9_.-]+)==([^\s\\]+)", (environment / "Dockerfile").read_text(), re.MULTILINE))
    constraints = dict(
        line.split("==", 1) for line in (environment / "runtime-server/constraints.txt").read_text().split()
    )
    assert pins and all(constraints.get(name) == version for name, version in pins.items()), {
        name: (version, constraints.get(name)) for name, version in pins.items() if constraints.get(name) != version
    }


def test_parity_model_profile_is_identical_on_both_sides() -> None:
    upstream = json.loads((ADAPTER_ROOT / "parity/model-config.json").read_text())
    harbor = (ADAPTER_ROOT / "run_algoworlds_parity.yaml").read_text()

    def value(key: str) -> str:
        match = re.search(rf"^\s+{key}: (\S+)$", harbor, re.MULTILINE)
        assert match, key
        return match.group(1)

    assert value("model_name").split("/", 1)[1] == upstream["model"]
    assert value("transport") == upstream["transport"]
    assert value("api_base_url") == upstream["base_url"]
    assert value("api_key_env") == upstream["api_key_env"]
    assert int(value("max_output_tokens")) == upstream["max_output_tokens"]
    assert value("reasoning_effort") == upstream["reasoning_effort"]
    assert "temperature" not in upstream and not re.search(r"^\s+temperature:", harbor, re.MULTILINE)
    host = upstream["base_url"].split("/")[2]
    assert re.search(rf"^\s+- {re.escape(host)}$", harbor, re.MULTILINE)


@pytest.mark.skipif(not UPSTREAM, reason="set ALGOWORLDS_REPO to an AlgoWorlds checkout")
def test_broken_family_is_not_generated(tmp_path: Path) -> None:
    # evidence_joined_routing's tools raise ImportError in the public release
    # (https://github.com/xzx34/AlgoWorlds/issues/20), so it is not in the dataset.
    with pytest.raises(SystemExit, match="evidence_joined_routing"):
        AlgoworldsAdapter(
            tmp_path,
            task_ids=["evidence-joined-routing-l1-instance-1-direct"],
            algoworlds_repo=Path(UPSTREAM),
        ).run()
    AlgoworldsAdapter(tmp_path, algoworlds_repo=Path(UPSTREAM), limit=1000).run()
    tasks = [p.name for p in tmp_path.iterdir() if p.is_dir()]
    assert len(tasks) == 216
    assert not any(t.startswith("evidence-joined-routing-") for t in tasks)


WORLD_ID = "algoworlds/transit_routing/L1/instance-1/direct"


def _grade(tmp_path: Path, snapshot: dict | None) -> tuple[int, Path]:
    """Run the template's test.sh and verify.py with their paths moved under tmp_path."""
    template = ADAPTER_ROOT / "src/algoworlds/task-template/tests"
    logs, world, tests_dir = tmp_path / "logs/verifier", tmp_path / "world", tmp_path / "tests"
    for path in (logs, world, tests_dir):
        path.mkdir(parents=True)
    verify = (template / "verify.py").read_text().replace("{world_id}", WORLD_ID)
    verify = verify.replace('"/var/lib/world/', f'"{world}/').replace('"/logs/verifier/', f'"{logs}/')
    (tests_dir / "verify.py").write_text(verify)
    script = (template / "test.sh").read_text()
    script = script.replace("/usr/local/bin/python3", sys.executable)
    script = script.replace("/tests/verify.py", str(tests_dir / "verify.py")).replace("/logs/verifier", str(logs))
    (tests_dir / "test.sh").write_text(script)
    # A reward left over from an earlier grading must not survive a failed one.
    (logs / "reward.txt").write_text("1\n")
    if snapshot is not None:
        (world / "result.json").write_text(json.dumps(snapshot))
    proc = subprocess.run(["bash", str(tests_dir / "test.sh")], capture_output=True, text=True)
    return proc.returncode, logs


@pytest.mark.parametrize(
    "snapshot",
    [None, {"algorithmic_world_id": "algoworlds/transit_routing/L1/instance-2/direct", "exact_optimality": 1}],
    ids=["missing-snapshot", "other-world"],
)
def test_ungradable_trial_writes_no_reward(tmp_path: Path, snapshot: dict | None) -> None:
    # A runtime failure must not become a valid 0: with no reward file, Harbor
    # records RewardFileNotFoundError instead of a score.
    code, logs = _grade(tmp_path, snapshot)
    assert code != 0
    assert not (logs / "reward.txt").exists()
    assert not (logs / "reward.json").exists()


@pytest.mark.parametrize(
    ("snapshot", "reward"),
    [
        ({"algorithmic_world_id": WORLD_ID, "submitted": False, "feasible": False, "exact_optimality": 0}, 0),
        ({"algorithmic_world_id": WORLD_ID, "submitted": True, "feasible": True, "exact_optimality": 0}, 0),
        ({"algorithmic_world_id": WORLD_ID, "submitted": True, "feasible": True, "exact_optimality": 1}, 1),
    ],
    ids=["no-submission", "suboptimal", "optimal"],
)
def test_graded_trial_writes_its_reward(tmp_path: Path, snapshot: dict, reward: int) -> None:
    code, logs = _grade(tmp_path, snapshot)
    assert code == 0
    assert (logs / "reward.txt").read_text().strip() == str(reward)
    metrics = json.loads((logs / "reward.json").read_text())
    assert metrics["reward"] == metrics["exact_optimality"] == reward
    assert metrics["submitted"] == int(snapshot["submitted"])


def _score_original_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, results: list[tuple[str, int]]) -> dict:
    """Score a fake upstream run with parity/score_original.py (upstream's scorer stubbed)."""
    upstream = types.ModuleType("algoworlds")
    upstream.score_decision = lambda world_id, decision: decision["optimal"]
    monkeypatch.setitem(sys.modules, "algoworlds", upstream)
    spec = importlib.util.spec_from_file_location("score_original", ADAPTER_ROOT / "parity/score_original.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expected = ALL_WORLD_IDS[:3]
    (tmp_path / "worlds").mkdir()
    (tmp_path / "run.json").write_text(json.dumps({"algorithmic_world_ids": expected}))
    for index, (world_id, optimal) in enumerate(results):
        result = {"algorithmic_world_id": world_id, "status": "completed", "final_decision": {"optimal": optimal}}
        (tmp_path / "worlds" / f"{index:03d}.json").write_text(json.dumps(result))
    return module.score_run(tmp_path)


def test_original_scorer_accepts_one_result_per_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    score = _score_original_run(tmp_path, monkeypatch, [(w, 1) for w in ALL_WORLD_IDS[:3]])
    assert score["status"] == "completed"
    assert score["exact_optimal_count"] == 3


@pytest.mark.parametrize(
    ("extra", "field"),
    [((ALL_WORLD_IDS[0], 0), "duplicate_worlds"), ((ALL_WORLD_IDS[5], 1), "unexpected_worlds")],
    ids=["repeated-world-opposite-outcome", "unselected-world"],
)
def test_original_scorer_rejects_repeated_or_unselected_worlds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extra: tuple[str, int], field: str
) -> None:
    # Full coverage plus one more file must not pass: for a repeated world the
    # last file would otherwise silently decide that world's outcome.
    score = _score_original_run(tmp_path, monkeypatch, [(w, 1) for w in ALL_WORLD_IDS[:3]] + [extra])
    assert score["status"] == "invalid"
    assert score[field] == [extra[0]]
