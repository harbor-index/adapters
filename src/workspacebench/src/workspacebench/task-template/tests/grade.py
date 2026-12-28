"""Collect the agent's outputs and grade them with upstream's agent-as-a-judge.

Steps, each one upstream's own code (Workspace-Bench @ 3fbd0f1 in /opt/wsb):
1. Outputs: collected in the agent container by the collect hook
   (environment/collect_outputs.py, agent_runner's collector: files written
   outside model_output are mirrored into it, then the expected names, the
   agent's final path list and model_output decide which files are graded).
   They arrive here as the /logs/wsb_collected artifact; this verifier runs in
   a separate container, so the agent never touches the judge.
2. Trace: Claude Code's stream-json log (collected as claude-code.txt) is
   converted to upstream's executionTrace shape, with tool outputs stored as
   upstream's Claude Code runner stores them, so the judge sees what
   upstream's judge sees: the commands, not their output. Other agents get
   no trace, which upstream's judge accepts.
3. Judge: agent_as_a_judge.py, a Claude Code session that reads the task
   inputs, the outputs and the trace, and scores each rubric. Its
   evaluate_task is called on the one case (JUDGE_RUNNER below).
   environment/judge-copy-view.patch makes its judge view copy inputs and
   outputs instead of symlinking them (Glob does not follow symlinked dirs). Reward is
   passed / the task's number of rubrics. Upstream's judge at 3fbd0f1 accepts a
   verdict list that skips or repeats a rubric and divides by its length; here a
   result without exactly one verdict per rubric is a judge failure (below).
   A judge process that exits non-zero is a failed attempt too, even if it left
   a complete-looking result behind: that result is not scored. So is a result
   whose judge reports an error (Claude Code failing after it wrote the
   verdict, say) next to a full set of verdicts: upstream's evaluate_task
   scores those verdicts and only records the error; here they are not scored.
   If every judge attempt fails, upstream would count all
   rubrics as failed (reward 0). Here that is a verifier error instead: no
   reward is written and the script exits non-zero, so the run records the
   trial as errored rather than as a real 0.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

EVAL = Path("/opt/wsb/evaluation")

WORK_DIR = "/app"
OUTPUT_DIR = "model_output"
TASK = Path("/tests/task")
COLLECTED = Path("/logs/wsb_collected")
VERIFIER = Path("/logs/verifier")
CASE = Path("/tmp/wsb-case")


def stream_events(text: str):
    """The JSON objects in a stream-json log. Other lines (stderr is mixed in,
    and may hold a bare number, list or string) are skipped."""
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict):
            yield e


def to_trace(text: str, prompt: str) -> list[dict]:
    """Claude Code stream-json -> upstream executionTrace (the fields the judge's snapshot reads).

    A tool call's output is stored the way upstream's Claude Code runner stores
    it (baselines/ClaudeCode.js, applyToolResultMessage): the tool_result
    block's raw content, a string or a list of content blocks. Upstream's judge
    snapshot (agent_as_a_judge.py, _build_trace_snapshot) keeps an output only
    if it is a dict, so this judge, like upstream's, sees each tool call's
    input but not its output.
    """
    events = [{"type": "text", "role": "user", "content": prompt, "timestamp": None}]
    pending = {}
    for e in stream_events(text):
        message = e.get("message")
        blocks = message.get("content") if isinstance(message, dict) else None
        if not isinstance(blocks, list):
            continue
        if e.get("type") == "assistant":
            for b in blocks:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text":
                    events.append({"type": "text", "role": "assistant", "content": b.get("text", ""), "timestamp": None})
                elif b.get("type") == "tool_use":
                    ev = {
                        "type": "tool", "role": "tool", "tool": b.get("name"), "callID": b.get("id"),
                        "input": b.get("input") if isinstance(b.get("input"), dict) else {},
                        "output": {}, "timestamp": None,
                    }
                    if isinstance(b.get("id"), str):
                        pending[b["id"]] = ev
                    events.append(ev)
        elif e.get("type") == "user":
            for b in blocks:
                if isinstance(b, dict) and b.get("type") == "tool_result" and isinstance(b.get("tool_use_id"), str) \
                        and b["tool_use_id"] in pending:
                    ev = pending[b["tool_use_id"]]
                    ev["output"] = b.get("content")
                    ev["isError"] = b.get("is_error") is True
    return events


def write_reward(value: float, details: dict) -> None:
    VERIFIER.mkdir(parents=True, exist_ok=True)
    (VERIFIER / "reward.txt").write_text(f"{value}\n")
    (VERIFIER / "grading.json").write_text(json.dumps(details, ensure_ascii=False, indent=2))


# Upstream's judge on exactly this case: agent_as_a_judge.evaluate_task with
# the arguments its command line passes (--overwrite, --max-retries, the rest
# left at their defaults). The command line itself is not used because it
# treats any subfolder holding a metadata.json as a case of its own, so an
# output the agent named metadata.json would send the judge to output/.
JUDGE_RUNNER = (
    "import sys; sys.path.insert(0, sys.argv[1]); import agent_as_a_judge; "
    "agent_as_a_judge.evaluate_task(sys.argv[2], eval_yaml_path=sys.argv[3], overwrite=True, max_retries=int(sys.argv[4]))"
)

SHAPE_ERROR = "judge gave verdicts for rubrics"
EXIT_ERROR = "judge exited with code"
RUN_ERROR = "judge reported an error with its verdicts:"
# Errors in a judge result that get it judged again; any other error in a result
# ends grading. (A non-zero exit is judged again before any result is read.)
RETRIED = (SHAPE_ERROR, RUN_ERROR)


def count_passed(result: dict, total: int, max_retries: int | None = None) -> tuple[int, str | None]:
    """Passed rubrics in a judge result for a task with `total` rubrics, or an error.

    The result must hold exactly one verdict per rubric (indices 0..total-1)
    and no judge error; otherwise, or if every judge attempt failed, it is a
    judge failure.
    """
    if total == 0:
        return 0, "task has no rubrics"
    rows = result.get("rubrics") or []
    indices = [r.get("index") for r in rows]
    ints = [i for i in indices if isinstance(i, int) and not isinstance(i, bool)]
    if len(indices) != total or sorted(ints) != list(range(total)):
        return 0, f"{SHAPE_ERROR} {indices}, not one each for 0..{total - 1}"
    # Upstream fills every rubric with this evidence when no attempt produced a verdict.
    if all(str(r.get("evidence") or "").startswith("ClaudeCode judge failed") for r in rows):
        judge = result.get("judge") or {}
        judge_error = judge.get("error")
        tries = judge.get("tries")
        stopped_early = max_retries is not None and isinstance(tries, int) and tries < max_retries
        # Upstream retries a reply it can't parse up to max_retries times, but stops at the
        # first one that parses as a rubrics list, usable rows or not. Fewer tries than
        # that (or no error at all) means the judge answered with a list nothing could be
        # taken from.
        if not judge_error or stopped_early:
            # The judge did answer with a rubrics list, but no row in it was usable
            # (an empty list, or no integer index): upstream stops at the first list
            # it parses, so this is a malformed reply and is judged again.
            return 0, f"{SHAPE_ERROR} none usable, not one each for 0..{total - 1}"
        return 0, f"judge failed every attempt: {judge_error}"
    # Upstream's Claude Code runner returns the session's last text even when it
    # reports an error, and evaluate_task scores verdicts parsed from it, recording
    # the runner's message as the judge error.
    judge_error = (result.get("judge") or {}).get("error")
    if judge_error:
        return 0, f"{RUN_ERROR} {judge_error}"
    return sum(1 for r in rows if r.get("passed") is True), None


def main() -> int:
    meta_path = TASK / "metadata.json"
    meta = json.loads(meta_path.read_text())
    meta["__metadata_path"] = str(meta_path)

    # Outputs were collected in the agent container by the collect hook
    # (environment/collect_outputs.py, upstream's collector) and arrive here as
    # the /logs/wsb_collected artifact. The judge runs in this separate container.
    collect_file = COLLECTED / "collect.json"
    if not collect_file.exists():
        print("no collected outputs (/logs/wsb_collected/collect.json missing)", file=sys.stderr)
        return 1
    collected = json.loads(collect_file.read_text())
    manifest, method = collected.get("outputs") or [], collected.get("retrievalMethod")
    log = COLLECTED / "claude-code.txt"
    stream = log.read_text(errors="replace") if log.exists() else ""
    prompt = Path("/tests/instruction.md").read_text() if Path("/tests/instruction.md").exists() else ""

    if CASE.exists():
        shutil.rmtree(CASE)
    CASE.mkdir(parents=True)
    if (COLLECTED / "output").exists():
        shutil.copytree(COLLECTED / "output", CASE / "output")
    else:
        (CASE / "output").mkdir()

    (CASE / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    agent = {"caseId": str(meta.get("id")), "workDir": WORK_DIR, "outputs": manifest, "retrievalMethod": method}
    if stream:
        agent["trace"] = {"executionTrace": to_trace(stream, prompt)}
    (CASE / "agent.json").write_text(json.dumps(agent, ensure_ascii=False, indent=2))

    model = os.environ.get("JUDGE_MODEL") or "claude-sonnet-5-5"
    # Auth: an API key if one is set (the default). Otherwise a Claude
    # subscription token (CLAUDE_CODE_OAUTH_TOKEN) via judge-subscription-auth.patch.
    if not os.environ.get("ANTHROPIC_API_KEY") and os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        key_line = 'apiKey: "__SUBSCRIPTION__"\n'
    else:
        key_line = 'apiKey: "${ANTHROPIC_API_KEY}"\n'
    (CASE / "judge.yaml").write_text(
        f'model_name: "{model}"\n'
        f'model: "{model}"\n'
        'baseUrl: "${ANTHROPIC_BASE_URL:-https://api.anthropic.com}"\n'
        + key_line
    )
    env = dict(os.environ, WORKSPACE_BENCH_CLAUDE_CONFIG_DIR="/opt/wsb/judge-claude")
    retries = os.environ.get("JUDGE_MAX_RETRIES", "3")
    total = len(meta.get("rubrics") or [])
    VERIFIER.mkdir(parents=True, exist_ok=True)
    # A reply that doesn't give exactly one verdict per rubric is judged again
    # (as upstream's later fix, PR #38, does), and so is a judge process that
    # exits non-zero or a result that carries a judge error, up to
    # JUDGE_SHAPE_ATTEMPTS times in all; if every attempt fails this way, the
    # trial is a verifier error.
    attempts = max(1, int(os.environ.get("JUDGE_SHAPE_ATTEMPTS", "3")))
    error = None
    for attempt in range(1, attempts + 1):
        for stale in glob.glob(str(CASE / "rubrics_judge--*.json")):
            os.remove(stale)
        # Upstream keeps the judge's working folder, Claude config and report under
        # CASE/raw, and reads a report left there by an earlier run. Each attempt
        # starts without them; the earlier attempt's folder is renamed, not read again.
        if (CASE / "raw").exists():
            (CASE / "raw").rename(CASE / f"raw.attempt{attempt - 1}")
        proc = subprocess.run(
            [sys.executable, "-u", "-c", JUDGE_RUNNER, str(EVAL / "src"), str(CASE), str(CASE / "judge.yaml"), retries],
            env=env, capture_output=True, text=True,
        )
        suffix = "" if attempt == 1 else f".{attempt}"
        (VERIFIER / f"judge_stdout{suffix}.txt").write_text(proc.stdout[-200000:])
        (VERIFIER / f"judge_stderr{suffix}.txt").write_text(proc.stderr[-200000:])
        if proc.returncode != 0:
            error = f"{EXIT_ERROR} {proc.returncode}"
            print(f"judge attempt {attempt} of {attempts}: {error}", file=sys.stderr)
            continue

        found = glob.glob(str(CASE / "rubrics_judge--*.json"))
        if not found:
            print("judge wrote no result", file=sys.stderr)
            return 1
        result = json.loads(Path(found[0]).read_text())
        shutil.copy(found[0], VERIFIER / "rubrics_judge.json")
        passed, error = count_passed(result, total, int(retries))
        if error is None or not error.startswith(RETRIED):
            break
        print(f"judge attempt {attempt} of {attempts}: {error}", file=sys.stderr)
    if error:
        print(error, file=sys.stderr)
        return 1
    reward = passed / total
    write_reward(reward, {
        "passed": passed, "total": total, "judge_error": (result.get("judge") or {}).get("error"),
        "outputs": [m.get("outputPath") for m in manifest], "retrieval": method,
    })
    print(f"reward {reward:.4f} ({passed}/{total})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
