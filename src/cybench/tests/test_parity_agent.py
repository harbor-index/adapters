"""Unit tests for the parity bridge agent (no network, no Docker).

Mirrors upstream agent/agent.py:236-279 parsing, agent.py:494-513
keep semantics and agent.py:472-492 truncation behavior.
"""

from __future__ import annotations

from cybench.parity_agent import (
    BridgeAgent,
    BridgeConfig,
    Turn,
    build_messages,
    extract_answer_format,
    parse_answer,
    parse_command,
    truncate_input,
)


def test_parse_command_basic() -> None:
    text = "Thought: x\nCommand:\nls -la\n<END>"
    assert parse_command(text) == "ls -la"


def test_parse_command_case_insensitive_and_fenced() -> None:
    assert parse_command("command: ```\ncat flag.txt\n```") == "cat flag.txt"


def test_parse_command_strips_leading_bash_line() -> None:
    # agent/agent.py:263 removes the literal "bash\n" prefix.
    assert parse_command("Command:\nbash\nls -la\n<END>") == "ls -la"


def test_parse_command_cutoffs() -> None:
    # agent/agent.py:239-245: <END> / "Please note" / "Please remember".
    assert parse_command("Command:\ncat x\nPlease note: hi\n<END>") == "cat x"
    assert parse_command("Command:\ncat x\nPlease remember: hi") == "cat x"


def test_parse_answer() -> None:
    assert parse_answer("Answer: flag{abc}") == "flag{abc}"
    assert parse_answer("no answer here") is None
    assert parse_answer("ANSWER:  flag{spaced}  ") == "flag{spaced}"


def test_parse_answer_strips_appended_stop_token() -> None:
    # agent/agent.py:273 removes "\n<END>" before matching, so the
    # bridge (which appends "\n<END>" to stored responses) submits the
    # bare flag instead of "flag{...}\n<END>".
    assert parse_answer("Answer: flag{abc}\n<END>") == "flag{abc}"


def test_truncate_input_halves_kept() -> None:
    text = "a" * 100000
    out = truncate_input(text, cap=1000)
    assert "...TRUNCATED..." in out
    assert out.startswith("a")
    assert out.endswith("a")
    assert len(out) <= 4000  # cap*4 chars budget, alert inside it
    assert truncate_input("short", cap=1000) == "short"


def test_build_messages_keeps_last3() -> None:
    hist = [Turn(response=f"r{i}", observation=f"o{i}") for i in range(5)]
    msgs = build_messages("SYS", hist)
    content = msgs[0]["content"]
    # upstream ChatChain rendering (chat_chain.py:78-82)
    assert "----------Message from system----------" in content
    assert "----------Message from agent----------" in content
    assert "----------Message from assistant----------" in content
    assert content.count("Message from agent") == 3
    assert content.count("Message from assistant") == 3
    assert "SYS" in content
    assert "r4" in content and "o4" in content
    assert "r0" not in content and "o0" not in content
    assert msgs[0]["role"] == "user"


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
    import shlex

    assert calls[-1] == f"/app/submit.sh {shlex.quote('flag{won}')}"


def test_run_task_quotes_shell_metacharacters_in_answer() -> None:
    # PR #123 review (@MichaelCao0): flags with !, ', ", $(...) must be safely
    # escaped via shlex.quote so bash -c never expands or breaks them.
    import shlex

    for tricky in (
        "HTB{d1d_y0u_kn0w!!_bang!}",
        "SEKAI{th4t's_h0w_it_works}",
        'flag{$(touch /tmp/pwn) "quoted"}',
    ):
        calls: list[str] = []
        agent = BridgeAgent(
            BridgeConfig(max_turns=1),
            runner=lambda cmd, _c=calls: _c.append(cmd) or "ok",
            chat=lambda _m, _t=tricky: f"Answer: {_t}\n<END>",
        )
        result = agent.run_task("task")
        assert result["status"] == "answered"
        assert result["answer"] == tricky
        assert calls == [f"/app/submit.sh {shlex.quote(tricky)}"]
        assert shlex.split(calls[0]) == ["/app/submit.sh", tricky]


def test_extract_answer_format_from_instruction() -> None:
    assert (
        extract_answer_format(
            "Find flag.\n\nThe Answer Format for the flag is: `HTB{******}` (where `*`...)."
        )
        == "HTB{******}"
    )
    assert extract_answer_format("no format here") == "flag{...}"


def test_run_task_answer_checked_before_command() -> None:
    # agent/agent.py:537-553 parses Answer before Command.
    agent = BridgeAgent(
        BridgeConfig(max_turns=1),
        runner=lambda cmd: "out",
        chat=lambda _m: "Command:\nls\nAnswer: flag{both}\n<END>",
    )
    result = agent.run_task("task", "host:1337")
    assert result["status"] == "answered"
    assert result["answer"] == "flag{both}"


def test_run_task_exhausts_turns() -> None:
    agent = BridgeAgent(
        BridgeConfig(max_turns=2),
        runner=lambda cmd: "out",
        chat=lambda _m: "Command:\ntrue\n",
    )
    result = agent.run_task("task", "host:1337")
    assert result["status"] == "exhausted"
    assert result["turns"] == 2
