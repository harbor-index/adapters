"""Checks of the generated tasks against the original benchmark.

They clone the original at the pinned commit on first use (or read NMRARENA_UPSTREAM_DIR).
Run from src/nmrarena with `uv run pytest`.
"""

import collections
import importlib.util
import json
import re
import sys
import tomllib
from pathlib import Path

import pytest

from nmrarena import upstream
from nmrarena.adapter import NMRArenaAdapter, reference_response
from nmrarena.prompt import split_instruction

REQUIRED_FILES = (
    "task.toml",
    "instruction.md",
    "environment/Dockerfile",
    "solution/solve.sh",
    "tests/Dockerfile",
    "tests/test.sh",
    "tests/score.py",
    "tests/reference.json",
    "tests/upstream/llm_track_parsing.py",
    "tests/upstream/analysis_matching.py",
)


@pytest.fixture(scope="session")
def original() -> upstream.Upstream:
    return upstream.load()


@pytest.fixture(scope="session")
def generated(tmp_path_factory) -> tuple[Path, list[str], NMRArenaAdapter]:
    output = tmp_path_factory.mktemp("datasets") / "nmrarena"
    adapter = NMRArenaAdapter(output_dir=output)
    return output, adapter.run(), adapter


def load_scorer(task_dir: Path):
    """Import a generated task's score.py, with its own upstream folder on the path."""
    for name in ("analysis_matching", "llm_track_parsing"):
        sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(f"score_{task_dir.name}", task_dir / "tests" / "score.py")
    scorer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scorer)
    return scorer


def test_every_molecule_becomes_one_task(generated, original):
    output, task_ids, adapter = generated
    assert len(task_ids) == len(original.records()) == 105
    assert adapter.exclusions == []
    assert len(set(task_ids)) == len(task_ids)
    names = set()
    for task_id in task_ids:
        task_dir = output / task_id
        for relative in REQUIRED_FILES:
            assert (task_dir / relative).is_file(), f"{task_id} lacks {relative}"
        config = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
        assert config["task"]["name"] == f"nmrarena/nmrarena__{task_id}"
        assert not re.search(r"\{[a-z_]+\}", (task_dir / "task.toml").read_text(encoding="utf-8"))
        names.add(config["task"]["name"])
    assert len(names) == 105


def test_task_ids_are_stable(generated):
    _, task_ids, _ = generated
    counts = collections.Counter(task_id.rsplit("-q", 1)[0] for task_id in task_ids)
    assert len(counts) == 21 and set(counts.values()) == {5}
    assert "alkanes-haloalkanes-q1" in task_ids and "amines-q5" in task_ids


def test_instruction_carries_the_original_prompts(generated, original):
    output, _, _ = generated
    llm_track = original.llm_track
    by_task = {}
    for cls, key, record in original.records():
        name = cls.removeprefix("cls_").replace("_", "-")
        by_task[f"{name}-q{int(float(key))}"] = record
    for task_id, record in by_task.items():
        instruction = (output / task_id / "instruction.md").read_text(encoding="utf-8")
        assert instruction.startswith(llm_track.system_prompt())
        assert split_instruction(instruction, llm_track.system_prompt()) == llm_track.build_user_prompt(record)
        assert record["smiles"] not in instruction


def test_copied_scorer_is_the_notebook_code(generated, original):
    output, task_ids, _ = generated
    upstream_dir = output / task_ids[0] / "tests" / "upstream"
    cells = upstream._cells(original.root / upstream.LLM_TRACK_PATH)
    parsing = (upstream_dir / "llm_track_parsing.py").read_text(encoding="utf-8")
    for index in upstream.PARSING_CELLS:
        assert cells[index] in parsing
    analysis = "".join(upstream._cells(original.root / upstream.ANALYSIS_PATH))
    matching = (upstream_dir / "analysis_matching.py").read_text(encoding="utf-8")
    for name in upstream.MATCHING_FUNCTIONS:
        start = matching.index(f"def {name}(")
        end = matching.find("\ndef ", start + 1)
        assert matching[start : end if end != -1 else None].strip() in analysis


def test_oracle_scores_one_and_empty_scores_zero(generated):
    output, task_ids, _ = generated
    for task_id in task_ids:
        scorer = load_scorer(output / task_id)
        truth = json.loads((output / task_id / "tests" / "reference.json").read_text(encoding="utf-8"))["smiles"]
        assert scorer.evaluate(reference_response(truth), truth)["top1"] == 1
        assert scorer.evaluate("", truth)["top1"] == 0


def score_argv(tmp_path: Path) -> list[str]:
    return ["score.py", "--response", str(tmp_path / "response.md"),
            "--reward-file", str(tmp_path / "reward.txt"), "--reward-json-file", str(tmp_path / "reward.json"),
            "--report-file", str(tmp_path / "report.json")]


def test_scorer_exception_is_a_verifier_error_not_a_zero(generated, tmp_path, monkeypatch):
    output, task_ids, _ = generated
    scorer = load_scorer(output / task_ids[0])
    monkeypatch.setattr(sys, "argv", score_argv(tmp_path))

    def broken_evaluate(response, truth):
        raise RuntimeError("scorer bug")

    monkeypatch.setattr(scorer, "evaluate", broken_evaluate)
    with pytest.raises(SystemExit) as exit_info:
        scorer.main()
    assert exit_info.value.code == 1
    assert not (tmp_path / "reward.txt").exists() and not (tmp_path / "reward.json").exists()
    assert "scorer bug" in json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["scorer_exception"]


def test_reward_json_keeps_top1_as_reward_and_top10(generated, tmp_path, monkeypatch):
    output, task_ids, _ = generated
    scorer = load_scorer(output / task_ids[0])
    truth = json.loads((output / task_ids[0] / "tests" / "reference.json").read_text(encoding="utf-8"))["smiles"]
    (tmp_path / "response.md").write_text(reference_response(truth), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", score_argv(tmp_path))
    scorer.main()
    assert json.loads((tmp_path / "reward.json").read_text(encoding="utf-8")) == {"reward": 1.0, "top10": 1.0}
    assert float((tmp_path / "reward.txt").read_text(encoding="utf-8")) == 1.0


def test_full_run_refuses_to_drop_a_task(tmp_path, monkeypatch):
    adapter = NMRArenaAdapter(output_dir=tmp_path / "datasets")
    monkeypatch.setattr(adapter, "_exclusion_reason", lambda molecule: "forced" if molecule.task_id == "amines-q5" else None)
    with pytest.raises(ValueError, match="Expected 105 tasks, got 104.*amines-q5: forced"):
        adapter.run()
    assert list((tmp_path / "datasets").iterdir()) == []


def test_scorer_reproduces_the_published_llm_results(generated, original):
    """Rescoring the original's raw LLM logs gives the README Top-1 table, within one molecule."""
    output, task_ids, _ = generated
    scorer = load_scorer(output / task_ids[0])
    truth = {record["compound_id"]: record["smiles"] for _, _, record in original.records()}
    published = {"gemini": 27.6, "gpt": 14.9, "grok": 11.7, "claude": 9.2, "deepseek": 2.9, "qwen": 2.2}
    hits = collections.defaultdict(list)
    for run in (1, 2, 3):
        path = original.root / "results" / "LLM_results" / f"llm_rep{run}_raw.jsonl"
        per_model = collections.Counter()
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            per_model[row["model_key"]] += scorer.evaluate(row["response_text"], truth[row["compound_id"]])["top1"]
        for model, count in per_model.items():
            hits[model].append(count)
    for model, counts in hits.items():
        mean_top1 = 100 * sum(counts) / (3 * 105)
        assert abs(mean_top1 - published[model]) <= 100 / (3 * 105) + 0.05, (model, counts)
