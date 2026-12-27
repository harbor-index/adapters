import json
import tomllib
from pathlib import Path

import pytest

from agentclinic import prompts
from agentclinic.adapter import AgentClinicAdapter
from agentclinic.cases import load_cases

FIXTURE = Path(__file__).parent / "fixtures" / "medqa_ext_sample.jsonl"
PINNED_MODEL = "gpt-4o-mini-2024-07-18"
REQUIRED = [
    "task.toml",
    "instruction.md",
    "environment/Dockerfile",
    "environment/docker-compose.yaml",
    "environment/runtime/Dockerfile",
    "environment/runtime/requirements.txt",
    "environment/runtime/server.py",
    "environment/runtime/seal.py",
    "environment/runtime/prompts.py",
    "environment/runtime/clinic.py",
    "environment/runtime/llm.py",
    "environment/runtime/case-{task}.json",
    "solution/solve.sh",
    "tests/Dockerfile",
    "tests/test.sh",
    "tests/judge.py",
    "tests/prompts.py",
    "tests/llm.py",
    "tests/case-{task}.json",
]


@pytest.fixture
def generated(tmp_path):
    paths = AgentClinicAdapter(tmp_path / "out", source=FIXTURE).run()
    return tmp_path / "out", paths


def test_generate_three(generated):
    out, paths = generated
    assert [p.name for p in paths] == ["medqa-ext-000", "medqa-ext-001", "medqa-ext-002"]
    for task in paths:
        for rel in REQUIRED:
            assert (task / rel.format(task=task.name)).is_file(), rel
        for path in task.rglob("*"):
            if path.is_file() and path.suffix in {".toml", ".md", ".sh", ".yaml"}:
                text = path.read_text()
                for token in ("{task_id}", "{objective}", "{diagnosis_json}"):
                    assert token not in text, (path, token)


def test_upstream_licence_travels_with_every_copy_of_the_prompts(generated):
    _, paths = generated
    package = Path(__file__).resolve().parents[1] / "src" / "agentclinic"
    notice = (package / "AGENTCLINIC_LICENSE.txt").read_text()
    assert "MIT License" in notice and "Copyright (c) 2024 Samuel Schmidgall" in notice
    assert "Permission is hereby granted" in notice
    for folder in ("environment/runtime", "tests"):
        assert (paths[0] / folder / "AGENTCLINIC_LICENSE.txt").read_text() == notice
        assert (paths[0] / folder / "prompts.py").exists()


def test_task_toml(generated):
    _, paths = generated
    config = tomllib.loads((paths[1] / "task.toml").read_text())
    assert config["version"] == "1.0"
    assert config["task"]["name"] == "agentclinic/agentclinic__medqa-ext-001"
    assert config["task"]["authors"][0] == {"name": "Samuel Schmidgall"}
    assert len(config["task"]["authors"]) == 6
    assert config["verifier"]["environment_mode"] == "separate"
    assert config["verifier"]["env"]["AGENTCLINIC_MODERATOR_MODEL"] == PINNED_MODEL
    assert config["artifacts"] == [{"source": "/root/logs", "service": "clinic"}]
    assert config["verifier"]["collect"] == [
        {"service": "clinic", "command": "python3 /app/seal.py", "timeout_sec": 300.0}
    ]
    assert config["environment"]["mcp_servers"] == [
        {"name": "clinic", "transport": "streamable-http", "url": "http://clinic:8000/mcp"}
    ]


def test_judge_and_simulators_request_the_dated_snapshot(generated):
    _, paths = generated
    task = paths[0]
    config = tomllib.loads((task / "task.toml").read_text())
    compose = (task / "environment" / "docker-compose.yaml").read_text()
    assert config["verifier"]["env"]["AGENTCLINIC_MODERATOR_MODEL"] == PINNED_MODEL
    for name in ("CLINIC_PATIENT_MODEL", "CLINIC_MEASUREMENT_MODEL"):
        assert config["environment"]["env"][name] == f"${{AGENT{name}:-{PINNED_MODEL}}}"
        assert f"- AGENT{name}=${{{name}:-{PINNED_MODEL}}}" in compose
    assert f'DEFAULT_MODERATOR_MODEL = "{PINNED_MODEL}"' in (task / "tests" / "judge.py").read_text()
    assert f'DEFAULT_MODEL = "{PINNED_MODEL}"' in (task / "environment" / "runtime" / "server.py").read_text()


def test_collect_hook_outlasts_the_seal_wait(generated):
    _, paths = generated
    config = tomllib.loads((paths[0] / "task.toml").read_text())
    assert config["verifier"]["collect"][0]["timeout_sec"] >= 240 + 30


def test_sidecar_image_carries_the_upstream_licence(generated):
    _, paths = generated
    dockerfile = (paths[0] / "environment" / "runtime" / "Dockerfile").read_text()
    copy_line = next(line for line in dockerfile.splitlines() if line.startswith("COPY") and "prompts.py" in line)
    assert "AGENTCLINIC_LICENSE.txt" in copy_line.split()


def test_task_toml_loads_in_harbor(generated):
    config_module = pytest.importorskip("harbor.models.task.config")
    _, paths = generated
    config = config_module.TaskConfig.model_validate_toml((paths[0] / "task.toml").read_text())
    assert config.verifier.environment_mode.value == "separate"
    assert config.environment.mcp_servers[0].url == "http://clinic:8000/mcp"


def test_instruction_starts_with_upstream_doctor_prompt_and_hides_benchmark(generated):
    _, paths = generated
    case = load_cases(FIXTURE)[0]
    text = (paths[0] / "instruction.md").read_text()
    assert text.startswith(prompts.doctor_system_prompt(prompts.MAX_INFERENCES, 0, case.examiner_information()))
    for word in ("agentclinic", "medqa", "osce", "benchmark"):
        assert word not in text.lower()
    for tool in ("ask_patient", "request_test", "submit_diagnosis", "get_status"):
        assert tool in text


def test_instruction_states_the_enforced_message_limit(generated):
    _, paths = generated
    text = (paths[0] / "instruction.md").read_text()
    assert (
        f"Messages longer than {prompts.MAX_UTTERANCE_CHARS:,} characters or {prompts.MAX_UTTERANCE_BYTES:,} bytes are rejected"
        in text
    )


def test_diagnosis_only_in_solution_and_tests(generated):
    _, paths = generated
    task = paths[0]
    diagnosis = load_cases(FIXTURE)[0].correct_diagnosis
    assert diagnosis in (task / "solution/solve.sh").read_text()
    assert json.loads((task / f"tests/case-{task.name}.json").read_text())["correct_diagnosis"] == diagnosis
    for path in [task / "instruction.md", *(task / "environment").rglob("*")]:
        if path.is_file():
            assert diagnosis.lower() not in path.read_text().lower(), path


def test_runtime_case_matches_runtime_view(generated):
    _, paths = generated
    case = load_cases(FIXTURE)[2]
    assert json.loads((paths[2] / "environment/runtime/case-medqa-ext-002.json").read_text()) == case.runtime_view()


def test_no_build_context_path_has_two_contents(generated):
    _, paths = generated
    for context in ("environment", "tests"):
        contents = {}
        for task in paths:
            for path in (task / context).rglob("*"):
                if path.is_file():
                    contents.setdefault(str(path.relative_to(task / context)), set()).add(path.read_bytes())
        assert [name for name, versions in contents.items() if len(versions) > 1] == [], context


def test_images_load_the_case_file_named_after_their_task(generated):
    _, paths = generated
    for task in paths:
        for folder in ("environment/runtime", "tests"):
            assert [path.name for path in (task / folder).glob("case*")] == [f"case-{task.name}.json"]
        assert "--case /tests/case-*.json" in (task / "tests/test.sh").read_text()


@pytest.mark.parametrize("names, builds", [([], False), (["a"], True), (["a", "b"], False)])
def test_sidecar_image_needs_exactly_one_case_file(tmp_path, names, builds):
    import subprocess

    template = Path(__file__).resolve().parents[1] / "src/agentclinic/task-template"
    lines = (template / "environment/runtime/Dockerfile").read_text().splitlines()
    [copy] = [line for line in lines if line.startswith("COPY ") and "case-*.json" in line]
    assert copy.endswith(" ./")
    [step] = [line.removeprefix("RUN ") for line in lines if line.startswith("RUN ") and "case" in line]
    for name in names:
        (tmp_path / f"case-{name}.json").write_text(name)
    result = subprocess.run(["sh", "-c", step], cwd=tmp_path, capture_output=True, check=False)
    assert (result.returncode == 0) == builds
    assert (tmp_path / "case.json").exists() == builds


def test_overwrite_guard(tmp_path):
    out = tmp_path / "out"
    AgentClinicAdapter(out, source=FIXTURE, limit=1).run()
    sentinel = out / "medqa-ext-000" / "sentinel"
    sentinel.write_text("keep")
    AgentClinicAdapter(out, source=FIXTURE, limit=1).run()
    assert sentinel.exists()
    AgentClinicAdapter(out, source=FIXTURE, limit=1, overwrite=True).run()
    assert not sentinel.exists()


def test_split_and_ids_are_passed_through(tmp_path):
    paths = AgentClinicAdapter(tmp_path / "out", source=FIXTURE, task_ids=["medqa-ext-002"]).run()
    assert [p.name for p in paths] == ["medqa-ext-002"]


def test_solve_script_is_valid_bash_and_python(generated):
    import subprocess

    _, paths = generated
    script = paths[0] / "solution/solve.sh"
    assert subprocess.run(["bash", "-n", str(script)], capture_output=True).returncode == 0
    body = script.read_text().split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
    compile(body, "solve.py", "exec")


def test_compose_restarts_the_clinic_on_failure(generated):
    _, paths = generated
    compose = (paths[0] / "environment/docker-compose.yaml").read_text()
    assert "restart: on-failure" in compose


def test_simulator_retry_settings_reach_the_sidecar(generated):
    _, paths = generated
    config = tomllib.loads((paths[0] / "task.toml").read_text())
    compose = (paths[0] / "environment/docker-compose.yaml").read_text()
    for name, default in (("CLINIC_LLM_TRIES", 30), ("CLINIC_LLM_RETRY_SLEEP", 5), ("CLINIC_LLM_DEADLINE", 50)):
        assert config["environment"]["env"][name] == f"${{AGENT{name}:-{default}}}"
        assert f"- AGENT{name}=${{{name}:-{default}}}" in compose


def test_environment_seen_by_the_agent_does_not_name_the_benchmark(generated, monkeypatch):
    from harbor.utils.env import resolve_env_vars

    for name in ("PATIENT_MODEL", "MEASUREMENT_MODEL", "LLM_TRIES", "LLM_RETRY_SLEEP", "LLM_DEADLINE"):
        monkeypatch.delenv(f"AGENTCLINIC_{name}", raising=False)
    monkeypatch.setenv("AGENTCLINIC_LLM_DEADLINE", "900")
    _, paths = generated
    for path in paths:
        env = resolve_env_vars(tomllib.loads((path / "task.toml").read_text())["environment"]["env"])
        assert env["CLINIC_LLM_DEADLINE"] == "900" and env["CLINIC_LLM_TRIES"] == "30"
        seen = "\n".join(f"{key}={value}" for key, value in env.items()).lower()
        assert "agentclinic" not in seen and "medqa" not in seen


def test_compose_gives_the_agent_container_no_benchmark_settings(generated):
    _, paths = generated
    main, clinic = (paths[0] / "environment/docker-compose.yaml").read_text().split("\n  clinic:\n")
    assert "\n  main:\n" in main and "agentclinic" not in main.lower()
    assert clinic.count("- AGENTCLINIC_") == 5


def test_parity_split_has_its_own_default_directory():
    from agentclinic.main import default_output_dir

    assert default_output_dir("full").name == "agentclinic"
    assert default_output_dir("parity").name == "agentclinic-parity"


def test_parity_split_refuses_a_directory_with_other_tasks(tmp_path):
    out = tmp_path / "out"
    AgentClinicAdapter(out, source=FIXTURE, limit=1).run()
    with pytest.raises(ValueError, match="medqa-ext-000"):
        AgentClinicAdapter(out, split="parity", source=FIXTURE).run()


def test_base_images_are_pinned_by_digest():
    template = Path(__file__).resolve().parents[1] / "src/agentclinic/task-template"
    pinned = "FROM python:3.12.16-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b"
    for rel in ("environment/Dockerfile", "environment/runtime/Dockerfile", "tests/Dockerfile"):
        assert (template / rel).read_text().splitlines()[0] == pinned, rel


@pytest.mark.parametrize(
    "name, dataset, agent",
    [
        ("run_agentclinic.yaml", "datasets/agentclinic", "oracle"),
        ("agentclinic-parity.yaml", "datasets/agentclinic-parity", "agentclinic-doctor"),
    ],
)
def test_job_configs_load_in_harbor(name, dataset, agent):
    import yaml

    job_config = pytest.importorskip("harbor.models.job.config")
    raw = yaml.safe_load((Path(__file__).resolve().parents[1] / name).read_text())
    config = job_config.JobConfig.model_validate(raw)
    assert [str(d.path) for d in config.datasets] == [dataset]
    assert config.agents[0].name == agent


def test_run_config_lists_commented_alternatives():
    text = (Path(__file__).resolve().parents[1] / "run_agentclinic.yaml").read_text()
    assert "#   import_path: agentclinic.agents.doctor:AgentClinicDoctorAgent" in text
    assert "# - name: openhands" in text
    assert '#     version: "1.6.0"' in text
    assert "codex" not in text
