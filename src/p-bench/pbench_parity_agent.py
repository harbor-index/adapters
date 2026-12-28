"""Harbor custom agent for P-Bench parity: Fisher-R1's evaluation loop.

Mirrors the interaction protocol of Fisher-R1's `evaluation/run_benchmark.py`
(commit 968dd38): at most one <code> block per turn executed in ONE persistent
R session (dataset pre-loaded as `data`), <observation> replies, and the final
<answer> / FINAL ANSWER parsed into answer.json for the standard verifier.

Two transports, selected with `--ak api_mode=...`:
  completions (default)  upstream's own: the prompt is rendered with the model's
                         tokenizer and sent to /v1/completions.
  chat                   for endpoints without /v1/completions: the same messages
                         go to /v1/chat/completions with observations as user
                         turns, thinking off (reasoning_effort="none") and no tool
                         schema. The original side needs the matching
                         `run_benchmark.py --api-mode chat` patch.

Fisher-R1 has no LICENSE file, so its prompt text and tool schema are not
copied here. They are read (parsed with `ast`, never executed) from a local
checkout given by `fisher_r1_dir`, and checked against the pinned hash.

Requires `openai` (and `transformers` for completions mode) in the Python
environment running Harbor. Example (from this directory):

  PYTHONPATH=. harbor run -p ../../datasets/p-bench-parity \\
      -a pbench_parity_agent:PBenchParityAgent \\
      -m <served-model-name> \\
      --ak api_mode=chat --ak endpoint=https://<endpoint>/v1 \\
      --ak fisher_r1_dir=/path/to/FisherR1
"""

import ast
import asyncio
import hashlib
import json
import os
import re
import shlex
import uuid
from pathlib import Path

from openai import OpenAI

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

UPSTREAM_SCRIPT = Path("evaluation") / "run_benchmark.py"
# SHA-256 of SYSTEM_PROMPT in FisherR1 @ 968dd38bea50102a313d7d36843aba564eabc33f.
PINNED_SYSTEM_PROMPT_SHA256 = "4223d9b8ddd107badc139503d26840446ab45076fef25a3517007b2f45fc1928"

STOP_TAGS = ("</code>", "</answer>")
R_DIR = "/tmp/pbench_r"
DATASET = "/workspace/dataset.csv"
SETUP_TIMEOUT_SEC = 180
CODE_TIMEOUT_SEC = 120

_CODE_RE = re.compile(r"<code>(.*?)</code>", re.DOTALL)
_ANSWER_RE = re.compile(r"<answer>(.*?)</answer>", re.IGNORECASE | re.DOTALL)
_FINAL_TAIL_RE = re.compile(r"FINAL\s+ANSWER\s*:\s*(.*)$", re.IGNORECASE | re.DOTALL)
_FINAL_MARK_RE = re.compile(r"FINAL\s+ANSWER\s*:", re.IGNORECASE)
_P_VALUE_RE = re.compile(
    r"P-value[:\s]*([<>]?\s*[0-9]+\.?[0-9]*(?:[eE][+-]?[0-9]+)?)", re.IGNORECASE
)
# instruction.md wraps the upstream question text; upstream sends only the
# question, so the agent recovers it from between these two headers.
_QUESTION_RE = re.compile(r"## Research question\n(.*?)\n\n## Dataset", re.DOTALL)


def load_upstream_constants(fisher_r1_dir: str) -> tuple[str, dict]:
    path = Path(fisher_r1_dir).expanduser() / UPSTREAM_SCRIPT
    found = {}
    for node in ast.parse(path.read_text()).body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in ("SYSTEM_PROMPT", "TOOL_SCHEMA")
        ):
            found[node.targets[0].id] = ast.literal_eval(node.value)
    system_prompt, tool_schema = found["SYSTEM_PROMPT"], found["TOOL_SCHEMA"]
    digest = hashlib.sha256(system_prompt.encode()).hexdigest()
    if digest != PINNED_SYSTEM_PROMPT_SHA256:
        raise ValueError(f"{path}: SYSTEM_PROMPT differs from the pinned commit ({digest})")
    return system_prompt, tool_schema


def bare_question(instruction: str) -> str:
    match = _QUESTION_RE.search(instruction)
    if not match:
        raise ValueError("instruction.md lacks the '## Research question' section")
    return match.group(1).strip()


def user_prompt(question: str) -> str:
    return f"## Research Question\n{question}\n\n## Dataset\nThe dataset has been pre-loaded as `data`."


def chat_messages(messages: list[dict]) -> list[dict]:
    """/chat/completions form of the conversation: observations are user turns."""
    roles = {"tool": "user"}
    return [{"role": roles.get(m["role"], m["role"]), "content": m["content"]} for m in messages]


def truncate_output(text: str, max_chars: int = 2000) -> str:
    if len(text) <= max_chars:
        return text
    half = max_chars // 2
    return f"{text[:half]}\n\n... [truncated {len(text) - max_chars} chars] ...\n\n{text[-half:]}"


def close_open_tag(text: str) -> str:
    """Re-append a stop string the endpoint matched but did not return."""
    for tag in ("code", "answer"):
        if text.count(f"<{tag}>") > text.count(f"</{tag}>"):
            return text + f"</{tag}>"
    return text


def parse_final_answer(trajectory: list[dict]) -> dict:
    """Conclusion and p-value from the last turn that carries a final answer."""
    for turn in reversed(trajectory):
        content = turn.get("content") or ""
        tagged = _ANSWER_RE.search(content)
        tail = _FINAL_TAIL_RE.search(content)
        if not (tagged or tail):
            continue
        scope = tagged.group(1) if tagged else tail.group(1)
        inner_tail = _FINAL_TAIL_RE.search(scope)
        if inner_tail:
            scope = inner_tail.group(1)

        parsed = {}
        if re.search(r"Fail to reject", scope, re.IGNORECASE):
            parsed["conclusion"] = "Fail to reject H0"
        elif re.search(r"Reject\s*H0", scope, re.IGNORECASE):
            parsed["conclusion"] = "Reject H0"
        for candidate in map(str.strip, reversed(_P_VALUE_RE.findall(scope))):
            if candidate.startswith(("<", ">")):
                continue
            try:
                value = float(candidate)
            except ValueError:
                continue
            if 0.0 <= value <= 1.0:
                parsed["p_value"] = value
                break
        return parsed
    return {}


class RTimeout(RuntimeError):
    """R exceeded its time limit; upstream aborts the task (rerun, not a score).

    Not a TimeoutError: Harbor would relabel that as an agent-phase timeout.
    """


class PersistentR:
    """One long-lived R process in the task container, fed through a FIFO.

    Uses the same wrapper as upstream: code is eval(parse())-ed with stdout and
    messages sunk to a file, errors become "R_ERROR: <message>", and a unique
    marker on R's own stdout signals completion.
    """

    def __init__(self, environment: BaseEnvironment, logs_dir: Path):
        self._env = environment
        self._logs_dir = logs_dir
        self._n = 0

    async def _sh(self, command: str, timeout_sec: int | None = None):
        return await self._env.exec(command=command, timeout_sec=timeout_sec)

    async def _send(self, r_code: str) -> None:
        self._n += 1
        local = self._logs_dir / f"r_input_{self._n}.R"
        local.write_text(r_code)
        remote = f"{R_DIR}/input_{self._n}.R"
        await self._env.upload_file(source_path=local, target_path=remote)
        await self._sh(f"cat {remote} > {R_DIR}/in.fifo")

    async def _wait_for(self, marker: str, timeout_sec: int) -> None:
        result = await self._sh(
            f"timeout {timeout_sec} sh -c "
            + shlex.quote(f"until grep -qF {marker} {R_DIR}/r.log; do sleep 0.2; done"),
            timeout_sec=timeout_sec + 30,
        )
        if result.return_code != 0:
            raise RTimeout(f"R did not finish within {timeout_sec} seconds")

    async def start(self) -> None:
        await self._sh(
            f"mkdir -p {R_DIR} && cd {R_DIR} && rm -f in.fifo && mkfifo in.fifo && : > r.log"
            " && (setsid nohup sleep infinity > in.fifo 2>/dev/null & echo $! > holder.pid)"
            " && (setsid nohup R --no-save --no-restore --quiet --slave"
            " < in.fifo > r.log 2>&1 & echo $! > r.pid)"
        )
        await self._send(
            f'.__out_path__ <- "{R_DIR}/out.txt"\n'
            f'data <- read.csv("{DATASET}")\n'
            'cat("__READY__\\n")\n'
        )
        await self._wait_for("__READY__", SETUP_TIMEOUT_SEC)

    async def execute(self, code: str) -> tuple[bool, str]:
        alive = await self._sh(f"kill -0 $(cat {R_DIR}/r.pid) 2>/dev/null")
        if alive.return_code != 0:
            return False, "R session has terminated."
        self._n += 1
        code_path = f"{R_DIR}/code_{self._n}.R"
        local = self._logs_dir / f"code_{self._n}.R"
        local.write_text(code)
        await self._env.upload_file(source_path=local, target_path=code_path)
        marker = f"__DONE_{uuid.uuid4().hex}__"
        await self._send(
            '.__con__ <- file(.__out_path__, open="w")\n'
            "sink(.__con__)\n"
            'sink(.__con__, type="message")\n'
            f'tryCatch(eval(parse(file="{code_path}")), '
            'error = function(e) cat("R_ERROR:", conditionMessage(e), "\\n"))\n'
            'sink(type="message")\n'
            "sink()\n"
            "close(.__con__)\n"
            f'cat("{marker}\\n")\n'
        )
        await self._wait_for(marker, CODE_TIMEOUT_SEC)
        output = ((await self._sh(f"cat {R_DIR}/out.txt")).stdout or "").strip()
        return "R_ERROR:" not in output, output or "(no output)"

    async def close(self) -> None:
        await self._sh(f"printf 'q()\\n' > {R_DIR}/in.fifo; kill $(cat {R_DIR}/holder.pid) 2>/dev/null || true")


class PBenchParityAgent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "pbench-parity-agent"

    def version(self) -> str:
        return "0.3.0"

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        endpoint: str | None = None,
        tokenizer: str | None = None,
        fisher_r1_dir: str | None = None,
        api_mode: str = "completions",
        api_key_env: str = "OPENAI_API_KEY",
        max_turns: str | int = 20,
        max_new_tokens: str | int = 4096,
        temperature: str | float = 0.3,
        top_p: str | float = 0.9,
        **kwargs,
    ):
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kwargs)
        if api_mode not in ("completions", "chat"):
            raise ValueError(f"api_mode must be 'completions' or 'chat', got {api_mode!r}")
        if not (endpoint and fisher_r1_dir) or (api_mode == "completions" and not tokenizer):
            raise ValueError(
                "pbench-parity-agent needs --ak endpoint=... --ak fisher_r1_dir=... "
                "and, in completions mode, --ak tokenizer=..."
            )
        self._api_mode = api_mode
        self._system_prompt, self._tool_schema = load_upstream_constants(fisher_r1_dir)
        self._tokenizer = None
        if api_mode == "completions":
            from transformers import AutoTokenizer

            self._tokenizer = AutoTokenizer.from_pretrained(tokenizer)
        # Same client timeout and retry count as upstream.
        self._client = OpenAI(
            base_url=endpoint,
            api_key=os.environ.get(api_key_env, "EMPTY"),
            timeout=600,
            max_retries=3,
        )
        self._max_turns = int(max_turns)
        self._max_new_tokens = int(max_new_tokens)
        self._temperature = float(temperature)
        self._top_p = float(top_p)

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    def _render(self, messages: list[dict]) -> str:
        return self._tokenizer.apply_chat_template(
            messages,
            tools=[self._tool_schema],
            enable_thinking=False,
            add_generation_prompt=True,
            tokenize=False,
        )

    def _request(self, messages: list[dict]) -> dict:
        """Exact request body for the next turn."""
        body = {
            "model": self.model_name,
            "max_tokens": self._max_new_tokens,
            "temperature": self._temperature,
            "top_p": self._top_p,
            "stop": list(STOP_TAGS),
        }
        if self._api_mode == "chat":
            return body | {"messages": chat_messages(messages), "reasoning_effort": "none"}
        return body | {"prompt": self._render(messages)}

    async def _complete(self, request: dict):
        """(text, choice, response) without blocking other trials' event loop."""
        if self._api_mode == "chat":
            response = await asyncio.to_thread(self._client.chat.completions.create, **request)
            choice = response.choices[0]
            return choice.message.content or "", choice, response
        response = await asyncio.to_thread(self._client.completions.create, **request)
        choice = response.choices[0]
        return choice.text or "", choice, response

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        logs = Path(self.logs_dir)
        messages = [
            {"role": "system", "content": self._system_prompt},
            {"role": "user", "content": user_prompt(bare_question(instruction))},
        ]
        trajectory: list[dict] = []
        requests: list[dict] = []
        r = PersistentR(environment, logs)
        await r.start()
        try:
            for turn in range(1, self._max_turns + 1):
                request = self._request(messages)
                requests.append({"turn": turn, "request": request})
                text, choice, response = await self._complete(request)
                usage = response.usage
                requests[-1] |= {
                    "served_model": response.model,
                    "finish_reason": choice.finish_reason,
                    "prompt_tokens": usage.prompt_tokens if usage else None,
                    "completion_tokens": usage.completion_tokens if usage else None,
                }
                if usage:
                    context.n_input_tokens = (context.n_input_tokens or 0) + usage.prompt_tokens
                    context.n_output_tokens = (
                        context.n_output_tokens or 0
                    ) + usage.completion_tokens
                stop_tag = getattr(choice, "stop_reason", None)
                if stop_tag in STOP_TAGS and not text.endswith(stop_tag):
                    text += stop_tag
                elif getattr(choice, "finish_reason", None) == "stop":
                    text = close_open_tag(text)

                record = {"turn": turn, "role": "assistant", "content": text.strip()}
                code_match = _CODE_RE.search(text)
                code = code_match.group(1).strip() if code_match else ""
                if code:  # an empty <code></code> is not a code turn (as upstream)
                    kept = text.split("</code>")[0] + "</code>"
                    messages.append({"role": "assistant", "content": kept})
                    ok, output = await r.execute(code)
                    body = truncate_output(output) if ok else f"R_ERROR: {truncate_output(output)}"
                    messages.append(
                        {"role": "tool", "content": f"<observation>\n{body}\n</observation>"}
                    )
                    record.update(content=kept.strip(), r_code=code, r_output=output)
                    trajectory.append(record)
                    continue

                if _ANSWER_RE.search(text) or _FINAL_MARK_RE.search(text):
                    if _ANSWER_RE.search(text):
                        text = text.split("</answer>")[0] + "</answer>"
                    record["content"] = text.strip()
                messages.append({"role": "assistant", "content": text})
                trajectory.append(record)
                break
        finally:
            (logs / "requests.jsonl").write_text("\n".join(json.dumps(x) for x in requests))
            (logs / "trajectory.json").write_text(json.dumps(trajectory, indent=2))
            await r.close()

        predicted = parse_final_answer(trajectory)
        decision = {"Reject H0": "reject", "Fail to reject H0": "fail_to_reject"}.get(
            predicted.get("conclusion")
        )
        answer = logs / "answer.json"
        answer.write_text(json.dumps({"p_value": predicted.get("p_value"), "decision": decision}))
        await environment.upload_file(source_path=answer, target_path="/workspace/answer.json")
