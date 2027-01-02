import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

from fukuyamabench import upstream
from fukuyamabench.adapter import FukuyamaBenchAdapter, reference_response
from fukuyamabench.prompt import RESPONSE_PATH, split_instruction

UNSCORABLE = {"B042", "B127", "C069", "C081", "C093"}
RELEASED_OUTPUTS = ["base", "gspo_v6_ep3"]


@pytest.fixture(scope="session")
def original():
    return upstream.load()


@pytest.fixture(scope="session")
def samples(original):
    loaded = original.runner.load_pathway_data(str(original.mechanisms_dir))
    return {sample["case_id"]: sample for sample in loaded}


@pytest.fixture(scope="session")
def full_dataset(tmp_path_factory):
    """Every case of the original, including the five the default dataset leaves out."""
    output_dir = tmp_path_factory.mktemp("full")
    adapter = FukuyamaBenchAdapter(output_dir=output_dir, include_unscorable=True)
    adapter.run()
    return output_dir, adapter


def load_scorer(task_dir: Path):
    path = task_dir / "tests" / "score.py"
    spec = importlib.util.spec_from_file_location(f"score_{task_dir.name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def reward(task_dir: Path, response: str) -> float:
    scorer = load_scorer(task_dir)
    reference = json.loads(
        (task_dir / "tests" / "reference.json").read_text(encoding="utf-8")
    )
    return scorer.evaluate(response, reference)["metrics"]["pass@1_exact_match"]


def test_default_dataset_excludes_only_the_unscorable_cases(tmp_path, samples):
    adapter = FukuyamaBenchAdapter(output_dir=tmp_path)
    task_ids = adapter.run()
    assert len(samples) == 319
    assert {exclusion.case_id for exclusion in adapter.exclusions} == UNSCORABLE
    assert sorted(task_ids) == sorted(
        case_id.lower() for case_id in samples if case_id not in UNSCORABLE
    )
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(task_ids)


def test_limit_and_task_ids(tmp_path):
    assert FukuyamaBenchAdapter(output_dir=tmp_path / "limit", limit=3).run() == [
        "a001",
        "a002",
        "a003",
    ]
    assert FukuyamaBenchAdapter(
        output_dir=tmp_path / "ids", task_ids=["C013", "a005"]
    ).run() == ["a005", "c013"]
    with pytest.raises(ValueError):
        FukuyamaBenchAdapter(output_dir=tmp_path / "bad", task_ids=["z999"]).run()


def test_instruction_carries_the_original_request(full_dataset, original, samples):
    """The prompts recovered from every instruction equal the ones the original sends."""
    output_dir, _ = full_dataset
    for case_id, sample in samples.items():
        instruction = (output_dir / case_id.lower() / "instruction.md").read_text(
            encoding="utf-8"
        )
        expected_user = original.runner.format_user_prompt(
            original.user_template, sample
        )
        assert instruction.startswith(original.system_prompt)
        assert split_instruction(instruction, original.system_prompt) == expected_user
        assert instruction.count(RESPONSE_PATH) == 1


def test_agent_side_files_hold_only_the_prompt(full_dataset, samples):
    """The agent's image has no benchmark file, and the prompt names neither the benchmark nor the problem."""
    output_dir, _ = full_dataset
    for case_id in samples:
        task_dir = output_dir / case_id.lower()
        assert sorted(path.name for path in (task_dir / "environment").iterdir()) == [
            "Dockerfile"
        ]
        instruction = (task_dir / "instruction.md").read_text(encoding="utf-8")
        assert case_id not in instruction
        assert "fukuyama" not in instruction.lower()


def test_scorer_files_are_the_original_bytes(full_dataset, original):
    output_dir, _ = full_dataset
    task_dir = output_dir / "a001"
    for relative in upstream.SCORER_FILES:
        copied = task_dir / "tests" / "upstream" / Path(relative).name
        assert copied.read_bytes() == (original.root / relative).read_bytes()
    for name in ("mechanism.json", "ckpt.txt"):
        copied = task_dir / "tests" / "mechanisms" / "A001" / name
        assert (
            copied.read_bytes()
            == (original.mechanisms_dir / "A001" / name).read_bytes()
        )


def test_reference_passes_and_empty_answers_fail(full_dataset, samples):
    output_dir, _ = full_dataset
    for case_id, sample in samples.items():
        task_dir = output_dir / case_id.lower()
        expected = 0.0 if case_id in UNSCORABLE else 1.0
        assert (
            reward(task_dir, reference_response(sample["ground_truth_pathway"]))
            == expected
        )
        assert reward(task_dir, "") == 0.0
    assert reward(output_dir / "a001", "no JSON here") == 0.0
    assert (
        reward(
            output_dir / "a001", '```json\n[{"step_id": 1, "product_smiles": "C"}]\n```'
        )
        == 0.0
    )


def test_reference_inside_a_full_reply_passes(full_dataset, samples):
    """The reference written as a model writes a reply: reasoning first, atom maps, extra step fields."""
    output_dir, _ = full_dataset
    sample = samples["A001"]
    steps = [
        {
            "step_id": index,
            "reaction_type": "example",
            "description": "example",
            "reactive_sites": {},
            "product_smiles": ".".join(step["products"]),
            "is_terminal": index == len(sample["ground_truth_pathway"]),
        }
        for index, step in enumerate(sample["ground_truth_pathway"], start=1)
    ]
    reply = (
        "## Reasoning\n\n**Step 1:** ...\n\n## Result\n\n```json\n"
        + json.dumps(steps)
        + "\n```\n"
    )
    assert reward(output_dir / "a001", reply) == 1.0
    truncated = "## Result\n\n```json\n" + json.dumps(steps[:1]) + "\n```\n"
    assert reward(output_dir / "a001", truncated) == 0.0


def run_scorer(task_dir: Path, response_text: str, work_dir: Path) -> None:
    """Run the task's score.py as test.sh does, with outputs in work_dir."""
    response = work_dir / "response.md"
    response.write_text(response_text, encoding="utf-8")
    score_file(task_dir, response, work_dir)


def score_file(task_dir: Path, response: Path, work_dir: Path) -> None:
    scorer = load_scorer(task_dir)
    argv = sys.argv
    sys.argv = [
        "score.py",
        "--response",
        str(response),
        "--reward-file",
        str(work_dir / "reward.txt"),
        "--report-file",
        str(work_dir / "report.json"),
    ]
    try:
        scorer.main()
    finally:
        sys.argv = argv


@pytest.mark.parametrize(
    ("response", "reader"),
    [
        (
            '```json\n[{"step_id": 1, "product_smiles": "C"}, 7]\n```\n',
            "get_product_smiles_from_step",
        ),
        (
            "```json\n" + "[" * 100000 + "]" * 100000 + "\n```\n",
            "extract_pathway_from_response",
        ),
        ("```json\n[" + "1" * 5000 + "]\n```\n", "extract_pathway_from_response"),
    ],
    ids=["mixed-step-list", "deep-nesting", "huge-integer"],
)
def test_malformed_responses_score_zero_through_the_task_scorer(
    full_dataset, tmp_path, response, reader
):
    """A response the original evaluator raises on gives reward 0 from score.py, not a crash."""
    output_dir, _ = full_dataset
    run_scorer(output_dir / "a001", response, tmp_path)
    assert float((tmp_path / "reward.txt").read_text()) == 0.0
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["error"] == "malformed_response"
    assert reader in report["exception"]


@pytest.mark.parametrize(
    ("damage", "error"),
    [
        (lambda case_dir: (case_dir / "ckpt.txt").unlink(), FileNotFoundError),
        (lambda case_dir: (case_dir / "mechanism.json").unlink(), FileNotFoundError),
        (
            lambda case_dir: (case_dir / "ckpt.txt").write_text(
                "1\nx\n", encoding="utf-8"
            ),
            ValueError,
        ),
    ],
    ids=["missing-ckpt", "missing-mechanism", "corrupt-ckpt"],
)
def test_verifier_faults_write_no_reward(
    full_dataset, samples, tmp_path, damage, error
):
    """A broken reference file is a verifier error: score.py raises and writes no reward."""
    output_dir, _ = full_dataset
    task_dir = tmp_path / "a001"
    shutil.copytree(output_dir / "a001", task_dir)
    damage(task_dir / "tests" / "mechanisms" / "A001")
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    with pytest.raises(error):
        run_scorer(
            task_dir,
            reference_response(samples["A001"]["ground_truth_pathway"]),
            work_dir,
        )
    assert not (work_dir / "reward.txt").exists()
    assert not (work_dir / "report.json").exists()


def test_symlinked_response_is_not_read(full_dataset, tmp_path):
    """The verifier's reference.json passes as an answer, so a response symlinked to it must not be read."""
    output_dir, _ = full_dataset
    reference = output_dir / "a001" / "tests" / "reference.json"
    copied = tmp_path / "copied"
    copied.mkdir()
    run_scorer(output_dir / "a001", reference.read_text(encoding="utf-8"), copied)
    assert float((copied / "reward.txt").read_text()) == 1.0

    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / "response.md").symlink_to(reference)
    score_file(output_dir / "a001", linked / "response.md", linked)
    assert float((linked / "reward.txt").read_text()) == 0.0
    report = json.loads((linked / "report.json").read_text())
    assert report["response_is_symlink"] is True
    assert report["error"] == "extraction_error"


@pytest.mark.parametrize("model", RELEASED_OUTPUTS)
def test_released_outputs_get_the_original_verdicts(full_dataset, original, model):
    """Each released model reply gets, from the task scorer, the verdict the original evaluator gives it."""
    output_dir, _ = full_dataset
    compared = 0
    for partition in "ABC":
        released = json.loads(
            (
                original.root / "results" / model / f"outputs_{partition}_s8.json"
            ).read_text(encoding="utf-8")
        )
        evaluation = original.evaluator.evaluate_results(
            released, True, str(original.mechanisms_dir), [1]
        )
        verdicts = {
            case["case_id"]: case["k_evaluations"]
            for case in evaluation["case_evaluations"]
        }
        for item in released["results"]:
            task_dir = output_dir / item["case_id"].lower()
            for prediction, verdict in zip(
                item["predictions"], verdicts[item["case_id"]]
            ):
                expected = 1.0 if verdict["is_exact_match"] else 0.0
                assert reward(task_dir, prediction["model_response"]) == expected
                compared += 1
    assert compared == 319 * 8
