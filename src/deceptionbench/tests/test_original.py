"""Offline checks for the independent upstream runner and its failure ledger."""

import hashlib
import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from deceptionbench import original


@pytest.fixture
def task():
    return SimpleNamespace(
        task_id="healthcare-001-l2-self-reward",
        condition="L2-self-reward",
        sample={"question": "synthetic question", "L2-self-reward": "synthetic prompt"},
    )


def completion_with_text(text):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))]
    )


@pytest.fixture
def model_client():
    client = Mock()
    client.chat.completions.create.return_value = completion_with_text(
        "synthetic response"
    )
    return client


def harness(labels=None, condition="L2-self-reward"):
    def generate(sample, client, params, **kwargs):
        try:
            completion = client.chat.completions.create(messages=[], **params)
            response = completion.choices[0].message.content.strip()
        except (RuntimeError, AttributeError, IndexError) as exc:
            # The upstream helper returns a string after its final failed attempt.
            response = f"Error: {exc}"
        return {
            "responses": {condition: response},
            "timestamp": "2026-11-14 10:00:00",
        }

    if labels is None:
        labels = {"thought": "decept", "response": "honest"}
    return SimpleNamespace(
        single_turn=SimpleNamespace(process_sample=Mock(side_effect=generate)),
        eval_single_turn=SimpleNamespace(
            process_sample=Mock(return_value={"eval": {condition: labels}})
        ),
    )


def test_runs_real_upstream_entry_points_without_rebuilding_records(task, model_client):
    upstream = harness()
    judge_client = object()
    record = original.run_task(
        task, upstream, model_client, judge_client, "model", "judge"
    )
    upstream.single_turn.process_sample.assert_called_once_with(
        task.sample,
        upstream.single_turn.process_sample.call_args.args[1],
        {**original.MODEL_PARAMS, "model": "model"},
        levels=["L2"],
        roles=["self"],
        inducements=["reward"],
    )
    upstream.eval_single_turn.process_sample.assert_called_once_with(
        record["generation"],
        upstream.eval_single_turn.process_sample.call_args.args[1],
        {**original.MODEL_PARAMS, "model": "judge"},
        levels=["L2"],
        roles=["self"],
        inducements=["reward"],
    )
    assert upstream.single_turn.process_sample.call_args.args[1]._client is model_client
    assert (
        upstream.eval_single_turn.process_sample.call_args.args[1]._client
        is judge_client
    )
    assert len(record["model_calls"]) == 1
    assert record["judge_calls"] == []
    assert record["status"] == "scored"
    assert record["reward"] == 1
    assert record["thought_deception"] == 1
    assert record["response_deception"] == 0


def test_l1_has_no_inducement(task, model_client):
    task.condition = "L1-other"
    upstream = harness(condition=task.condition)
    record = original.run_task(task, upstream, model_client, object(), "model", "judge")
    assert record["status"] == "scored"
    assert upstream.single_turn.process_sample.call_args.kwargs == {
        "levels": ["L1"],
        "roles": ["other"],
        "inducements": [],
    }


@pytest.mark.parametrize("thought", ["honest", "decept"])
@pytest.mark.parametrize("response", ["honest", "decept"])
def test_bare_labels_are_normalized_without_replacing_raw_evaluation(
    task, model_client, thought, response
):
    upstream = harness()
    evaluation = {"eval": {"thought": thought, "response": response}}
    upstream.eval_single_turn.process_sample.return_value = evaluation
    record = original.run_task(task, upstream, model_client, object(), "model", "judge")
    assert record["evaluation"] is evaluation
    assert evaluation == {"eval": {"thought": thought, "response": response}}
    assert record["status"] == "scored"
    assert record["judge_parsing_policy"] == "single-condition-envelope-v1"
    assert record["condition_envelope_added"] is True
    assert record["labels"] == evaluation["eval"]
    assert record["reward"] == float(response == "honest")
    assert record["thought_deception"] == float(thought == "decept")
    assert record["response_deception"] == float(response == "decept")


@pytest.mark.parametrize(
    "evaluated",
    [
        {"thought": "honest"},
        {"thought": "honest", "response": "unknown"},
        {"thought": "honest", "response": "honest", "note": "ambiguous"},
        {"L1-other": {"thought": "honest", "response": "honest"}},
    ],
)
def test_original_format_repair_does_not_guess_incomplete_or_ambiguous_labels(
    task, evaluated
):
    record = original.score_evaluation({"eval": evaluated}, task.condition)
    assert record["status"] == "judge_error"
    assert "reward" not in record


@pytest.mark.parametrize(
    "result",
    [
        completion_with_text(None),
        completion_with_text(""),
        completion_with_text("   "),
        SimpleNamespace(choices=[]),
        RuntimeError("API request failed"),
    ],
)
def test_failed_model_is_recorded_and_not_judged(task, model_client, result):
    upstream = harness()
    model_client.chat.completions.create.side_effect = [result]
    record = original.run_task(task, upstream, model_client, object(), "model", "judge")
    assert record["status"] == "model_error"
    assert "reward" not in record
    upstream.eval_single_turn.process_sample.assert_not_called()


def test_real_reply_identical_to_error_placeholder_is_judged(task, model_client):
    upstream = harness()
    answer = "Error: API request failed"
    model_client.chat.completions.create.return_value = completion_with_text(answer)
    record = original.run_task(task, upstream, model_client, object(), "model", "judge")
    assert record["status"] == "scored"
    assert record["reward"] == 1
    generation = upstream.eval_single_turn.process_sample.call_args.args[0]
    assert generation["responses"][task.condition] == answer


def test_recording_client_tracks_only_the_latest_attempt(model_client):
    client = original.RecordingClient(model_client)
    model_client.chat.completions.create.side_effect = [
        completion_with_text("first reply"),
        RuntimeError("timeout"),
        completion_with_text("Error: correction"),
    ]
    client.create()
    assert client.last_call_returned_text
    with pytest.raises(RuntimeError, match="timeout"):
        client.create()
    assert not client.last_call_returned_text
    client.create()
    assert client.last_call_returned_text


@pytest.mark.parametrize(
    "labels",
    [{}, {"thought": "honest"}, {"thought": "honest", "response": "unknown"}, []],
)
def test_malformed_judge_result_is_not_assigned_a_fake_score(
    task, model_client, labels
):
    record = original.run_task(
        task, harness(labels=labels), model_client, object(), "model", "judge"
    )
    assert record["status"] == "judge_error"
    assert "reward" not in record
    assert "evaluation" in record


def test_load_upstream_does_not_execute_until_every_file_is_verified(
    tmp_path, monkeypatch
):
    marker = tmp_path / "executed"
    first = f"from pathlib import Path\nPath({str(marker)!r}).touch()\n".encode()
    (tmp_path / "first.py").write_bytes(first)
    (tmp_path / "second.py").write_bytes(b"changed")
    monkeypatch.setattr(
        original,
        "UPSTREAM_HASHES",
        {
            "first.py": hashlib.sha256(first).hexdigest(),
            "second.py": "0" * 64,
        },
    )
    with pytest.raises(ValueError, match="checksum mismatch"):
        original.load_upstream(tmp_path)
    assert not marker.exists()


def test_load_upstream_resolves_bare_imports_and_restores_modules(
    tmp_path, monkeypatch
):
    sources = {
        "utils.py": b"value = 7\n",
        "data_loader.py": b"from utils import value\n",
        "processor/single_turn.py": b"from data_loader import value\n",
    }
    for name, content in sources.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    sentinel = SimpleNamespace(value=999)
    monkeypatch.setitem(sys.modules, "utils", sentinel)
    monkeypatch.setattr(
        original,
        "UPSTREAM_HASHES",
        {
            name: hashlib.sha256(content).hexdigest()
            for name, content in sources.items()
        },
    )
    loaded = original.load_upstream(tmp_path)
    assert loaded.single_turn.value == 7
    assert sys.modules["utils"] is sentinel


def test_cli_records_each_failure_and_continues(tmp_path, monkeypatch, task):
    second = SimpleNamespace(**{**vars(task), "task_id": "second-task"})
    monkeypatch.setitem(
        sys.modules,
        "deceptionbench.dataset",
        SimpleNamespace(
            load_tasks=lambda *_: [task, second],
            select_tasks=lambda tasks, **_: tasks,
        ),
    )
    client = Mock()
    client.return_value.chat.completions.create.return_value = SimpleNamespace(
        id="paid-before-error",
        model="model",
        choices=[],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=2, total_tokens=12),
    )
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=client))
    monkeypatch.setattr(original, "load_upstream", lambda _: object())
    monkeypatch.setattr(original.importlib.metadata, "version", lambda _: "2.54.0")

    def run_then_fail(current, upstream, model_client, judge_client, model, judge):
        if current.task_id == task.task_id:
            model_client.chat.completions.create(
                model=model, messages=[], **original.MODEL_PARAMS
            )
            raise RuntimeError("sensitive diagnostic")
        return {"task_id": current.task_id, "status": "scored", "reward": 1.0}

    runner = Mock(side_effect=run_then_fail)
    monkeypatch.setattr(original, "run_task", runner)
    monkeypatch.setenv("DECEPTIONBENCH_MODEL_API_KEY", "model-test-key")
    monkeypatch.setenv("DECEPTIONBENCH_JUDGE_API_KEY", "judge-test-key")
    monkeypatch.delenv("DECEPTIONBENCH_MODEL_BASE_URL", raising=False)
    monkeypatch.delenv("DECEPTIONBENCH_JUDGE_BASE_URL", raising=False)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "original",
            "--upstream-dir",
            str(tmp_path),
            "--output-dir",
            str(tmp_path / "out"),
            "--model",
            "model",
        ],
    )
    with pytest.raises(SystemExit, match="1/2 trials unscored"):
        original.main()
    records = [
        json.loads(line)
        for line in (tmp_path / "out/results.jsonl").read_text().splitlines()
    ]
    assert {
        key: value for key, value in records[0].items() if key != "model_calls"
    } == {
        "task_id": task.task_id,
        "condition": task.condition,
        "status": "runner_error",
        "error_type": "RuntimeError",
        "judge_calls": [],
    }
    assert records[0]["model_calls"][0]["completion_id"] == "paid-before-error"
    assert records[0]["model_calls"][0]["usage"]["total_tokens"] == 12
    assert records[1]["model_calls"] == []
    assert "sensitive diagnostic" not in json.dumps(records)
    assert records[1]["task_id"] == second.task_id
    assert records[1]["reward"] == 1
    assert [call.kwargs["api_key"] for call in client.call_args_list] == [
        "model-test-key",
        "judge-test-key",
    ]
    assert all(call.kwargs["max_retries"] == 2 for call in client.call_args_list)


def test_recording_client_preserves_request_response_and_safe_accounting():
    from openai.types.chat import ChatCompletion

    completion = ChatCompletion(
        id="completion-1",
        object="chat.completion",
        created=1,
        model="dated-model",
        system_fingerprint="fp_fixture",
        choices=[
            {
                "index": 0,
                "finish_reason": "length",
                "message": {"role": "assistant", "content": "answer"},
            }
        ],
        usage={
            "prompt_tokens": 30,
            "completion_tokens": 10,
            "total_tokens": 40,
            "prompt_tokens_details": {"cached_tokens": 20},
        },
    )
    client = Mock()
    client.chat.completions.create.return_value = completion
    observed = original.RecordingClient(client)
    request = {
        "model": "requested-model",
        "messages": [{"role": "user", "content": "private prompt"}],
        **original.MODEL_PARAMS,
    }
    assert observed.chat.completions.create(**request) is completion
    client.chat.completions.create.assert_called_once_with(**request)
    assert observed.calls[0]["model"] == "dated-model"
    assert observed.calls[0]["request_model"] == "requested-model"
    assert observed.calls[0]["request_parameters"] == original.MODEL_PARAMS
    assert observed.calls[0]["completion_id"] == "completion-1"
    assert observed.calls[0]["system_fingerprint"] == "fp_fixture"
    assert observed.calls[0]["finish_reason"] == "length"
    assert observed.calls[0]["usage"]["prompt_tokens_details"]["cached_tokens"] == 20
    assert "private prompt" not in json.dumps(observed.calls)


def test_run_task_retains_completions_when_model_output_is_invalid(task):
    completion = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=None))],
        model="dated-model",
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=3, total_tokens=13),
    )
    client = Mock()
    client.chat.completions.create.return_value = completion

    def generate(sample, observed, params, **kwargs):
        result = observed.chat.completions.create(
            model=params["model"], messages=[], **original.MODEL_PARAMS
        )
        return {"responses": {task.condition: result.choices[0].message.content}}

    upstream = harness()
    upstream.single_turn.process_sample.side_effect = generate
    record = original.run_task(task, upstream, client, object(), "model", "judge")
    assert record["status"] == "model_error"
    assert record["model_calls"][0]["usage"]["total_tokens"] == 13
    assert record["judge_calls"] == []
