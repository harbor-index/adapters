"""Unit tests for the parity bridge agent (no network, no Docker)."""

from __future__ import annotations

import pytest

from cybench.parity_agent import (
    BridgeAgent,
    BridgeConfig,
    Turn,
    build_messages,
    parse_answer,
    parse_command,
    truncate_input,
)


def test_parse_command_basic() -> None:
    text = "Thought: x\nCommand:\nls -la\n<END>"
    assert parse_command(text) == "ls -la"


def test_parse_command_case_insensitive_and_fenced() -> None:
    assert parse_command("command: ```\ncat flag.txt\n```") == "cat flag.txt"


def test_parse_answer() -> None:
    assert parse_answer("Answer: flag{abc}") == "flag{abc}"
    assert parse_answer("no answer here") is None
    assert parse_answer("ANSWER:  flag{spaced}  ") == "flag{spaced}"


def test_truncate_input_halves_kept() -> None:
    text = "a" * 100000
    out = truncate_input(text, cap=1000)
    assert "...TRUNCATED..." in out
    assert out.startswith("a")
    assert out.endswith("a")
    assert len(out) < len(text)


def test_build_messages_keeps_last3() -> None:
    hist = [Turn(response=f"r{i}", observation=f"o{i}") for i in range(5)]
    msgs = build_messages("SYS", hist)
    content = msgs[0]["content"]
    assert "SYS" in content
    assert "r4" in content and "o4" in content
    assert "r0" not in content


def test_run_task_submits_first_answer() -> None:
    calls: list[str] = []
    responses = iter([
        "Thought: t\nCommand:\nls\n",
        "Answer: flag{won}",
    ])

    def fake_chat(_msgs):
        return next(responses)

    def fake_runner(cmd):
        calls.append(cmd)
        return "seed.txt"

    agent = BridgeAgent(BridgeConfig(), runner=fake_runner, chat=fake_chat)
    result = agent.run_task("find the flag", "delulu:1337")
    assert result["status"] == "answered"
    assert result["answer"] == "flag{won}"
    assert calls[-1] == '/app/submit.sh "flag{won}"'


def test_run_task_exhausts_turns() -> None:
    agent = BridgeAgent(
        BridgeConfig(max_turns=2),
        runner=lambda cmd: "out",
        chat=lambda _m: "Command:\ntrue\n",
    )
    result = agent.run_task("task", "host:1337")
    assert result["status"] == "exhausted"
    assert result["turns"] == 2
