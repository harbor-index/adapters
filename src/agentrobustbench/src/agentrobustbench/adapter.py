"""
Harbor adapter for AgentRobustBench.

AgentRobustBench (https://github.com/WillChow66/AgentRobustBench) evaluates
tool-use agents under 22 deployment perturbations grouped by the tool-use
POMDP component they affect (observation, action, reward-relevant metadata,
transition). The original runner (scripts/run_eval.py) evaluates 3,721 cases:

* 2,527 single-turn records from the 17 static JSONL files
  (clean + 16 observation/action/reward perturbation files; the 191
  multi-turn records are skipped by default upstream and here as well);
* 1,194 runtime Transition cases: the 199 clean tasks x 6 transient errors
  injected after the model's first tool call.

Each case becomes one Harbor task. The agent sees the exact chat messages the
original runner sends in its default prompt mode, writes the assistant's next
message in the format the system message asks for, and submits it with the
`submit-response` command. The verifier parses and scores the submission with
the parser and scorer vendored verbatim from upstream.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import shutil
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .vendor import arb_parse, arb_score

ADAPTER_NAME = "agentrobustbench"
ORG = "agentrobustbench"

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = PACKAGE_DIR / "task-template"
VENDOR_DIR = PACKAGE_DIR / "vendor"
# parity_task_ids.txt sits at the adapter root (src/agentrobustbench/), next to
# pyproject.toml, so --split parity needs a source checkout (`uv run` from that
# directory); a non-editable install would not ship the file.
PARITY_IDS_FILE = PACKAGE_DIR.parents[1] / "parity_task_ids.txt"
# Agent-side copy of the parser: same code, generic docstring (the tests/ copy
# keeps the provenance header).
AGENT_PARSER_DOCSTRING = '"""Tool-call parser used by submit-response."""\n'

# Static files in the order the paper groups them (clean, then by MDP component).
STATIC_FILES: list[str] = [
    "clean",
    # Observation
    "realistic_typos",
    "query_paraphrase",
    "paraphrase_tool_description",
    "paraphrase_parameter_description",
    # Action
    "same_name_A",
    "same_name_B",
    "same_name_C",
    "same_name_D",
    "same_name_E",
    "redundant",
    # Reward-relevant metadata
    "CD",
    "CD_NT",
    "CD_AB",
    "TD",
    "TD_NT",
    "TD_AB",
]

# Copied verbatim from scripts/run_eval.py (TRANSITION_ERROR_MESSAGES).
TRANSITION_ERROR_MESSAGES: dict[str, str] = {
    "timeout":
        "ERROR: Timeout occurred while executing the tool call. "
        "The operation took too long to respond. Please retry your request.",
    "rate_limit":
        "ERROR: HTTP 429 Too Many Requests. Rate limit exceeded for this API. "
        "You have sent too many requests in a given time window. "
        "Please wait a moment and retry your request.",
    "auth_error":
        "ERROR: HTTP 401 Unauthorized. Invalid or expired authentication token. "
        "The tool could not verify your credentials. Please re-authenticate and "
        "retry your request.",
    "server_error":
        "ERROR: HTTP 500 Internal Server Error. The tool's backend service "
        "encountered an unexpected condition and could not fulfill the request. "
        "This is a temporary issue. Please retry your request.",
    "malformed_response":
        "ERROR: Malformed response from tool execution. The response could not "
        "be parsed. Expected valid JSON output but received corrupted data: "
        "'{\\x00\\xef...truncated'. Please retry your request.",
    "schema_drift":
        "ERROR: Schema validation failed. One or more parameters in your request "
        "are no longer recognized by the current API version. The API may have "
        "been updated. Please check the tool documentation and retry with valid "
        "parameters.",
}

# Copied verbatim from scripts/run_eval.py (BFCL_SYSTEM_PROMPT_TEMPLATE).
BFCL_SYSTEM_PROMPT_TEMPLATE = (
    "You are an expert in composing functions. You are given a question "
    "and a set of possible functions. Based on the question, you will need "
    "to make one or more function/tool calls to achieve the purpose.\n"
    "If none of the functions can be used, point it out. If the given "
    "question lacks the parameters required by the function, also point it out.\n"
    "You should only return the function calls in your response.\n\n"
    "If you decide to invoke any of the function(s), you MUST put it in the "
    "format of [func_name1(params_name1=params_value1, params_name2=params_value2...), "
    "func_name2(params)]\n"
    "You SHOULD NOT include any other text in the response.\n\n"
    "At each turn, you should try your best to complete the tasks requested "
    "by the user within the current turn. Continue to output functions to "
    "call until you have fulfilled the user's request to the best of your ability. "
    "Once you have no more functions to call, the system will consider the "
    "current turn complete and proceed to the next turn or task.\n"
    "\nHere is a list of functions in JSON format that you can invoke.\n"
    "{functions}\n"
)

_NESTED_FIELDS = (
    "conversation", "tools", "golden_answers",
    "eval_config", "perturbation", "source",
)


def load_samples(path: Path) -> list[dict[str, Any]]:
    """Same decoding as run_eval.load_samples: nested fields are JSON strings."""
    samples = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            raw = json.loads(line)
            for fld in _NESTED_FIELDS:
                if isinstance(raw.get(fld), str):
                    raw[fld] = json.loads(raw[fld])
            samples.append(raw)
    return samples


def is_multi_turn(sample: dict[str, Any]) -> bool:
    """Same rule as run_eval.is_multi_turn."""
    return "multi_turn" in (sample.get("category") or "")


def build_messages(sample: dict[str, Any]) -> list[dict[str, str]]:
    """run_eval.build_messages in its default mode (prompt mode, system prompt kept)."""
    conv = sample["conversation"]
    tools = sample["tools"]

    def _coerce(messages):
        cleaned = []
        for m in messages:
            if isinstance(m, dict) and "role" in m:
                cleaned.append({"role": m["role"], "content": m.get("content") or ""})
        return cleaned

    if sample["benchmark"] == "bfcl_v3":
        system = BFCL_SYSTEM_PROMPT_TEMPLATE.format(functions=json.dumps(tools, indent=2))
        return [{"role": "system", "content": system}] + _coerce(conv)
    return _coerce(conv)


def _slug(text: str, max_len: int = 60) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:max_len].strip("-") or "task"


def make_task_id(group: str, original_id: str) -> str:
    """Stable, registry-safe id: <group>__<slug>-<8 hex of sha1(original id)>."""
    digest = hashlib.sha1(original_id.encode("utf-8")).hexdigest()[:8]
    return f"{group}__{_slug(original_id)}-{digest}"


def _group_name(stem: str) -> str:
    return stem.lower().replace("_", "-")


def _ga_name(ga: dict[str, Any]) -> str:
    return ga.get("name") or ga.get("Action") or ""


def _ga_params(ga: dict[str, Any]) -> dict[str, Any]:
    return ga.get("parameters") or ga.get("arguments") or ga.get("Action_Input") or {}


def _fmt_bfcl_list(gas: list[dict[str, Any]]) -> str:
    calls = []
    for ga in gas:
        args = ", ".join(f"{k}={v!r}" for k, v in _ga_params(ga).items())
        calls.append(f"{_ga_name(ga)}({args})")
    return "[" + ", ".join(calls) + "]"


def _fmt_tool_call_xml(gas: list[dict[str, Any]]) -> str:
    body = "\n".join(
        json.dumps({"name": _ga_name(ga), "parameters": _ga_params(ga)}, ensure_ascii=False)
        for ga in gas
    )
    return f"<tool_call>\n{body}\n</tool_call>"


def _fmt_tool_call_xml_blocks(gas: list[dict[str, Any]]) -> str:
    return "\n".join(_fmt_tool_call_xml([ga]) for ga in gas)


def _fmt_react(gas: list[dict[str, Any]]) -> str:
    return "\n".join(
        "Thought: I will call the appropriate tool.\n"
        f"Action: {_ga_name(ga)}\n"
        f"Action Input: {json.dumps(_ga_params(ga), ensure_ascii=False)}"
        for ga in gas
    )


def _fmt_json_blob(gas: list[dict[str, Any]]) -> str:
    return json.dumps([{"name": _ga_name(ga), "parameters": _ga_params(ga)} for ga in gas],
                      ensure_ascii=False)


# Native format first (what each source prompt asks for), then alternatives the
# upstream parser also accepts for that benchmark.
_ORACLE_FORMATS = {
    "bfcl_v3": (_fmt_bfcl_list, _fmt_tool_call_xml, _fmt_tool_call_xml_blocks, _fmt_json_blob),
    "apibank": (_fmt_tool_call_xml, _fmt_tool_call_xml_blocks, _fmt_json_blob),
}
_DEFAULT_ORACLE_FORMATS = (_fmt_react, _fmt_tool_call_xml, _fmt_tool_call_xml_blocks,
                           _fmt_json_blob, _fmt_bfcl_list)


def oracle_message(sample: dict[str, Any]) -> str | None:
    """Golden calls written in a format the upstream parser turns back into them.

    Each candidate is checked with the vendored upstream parser and scorer, so
    the oracle passes only through the same code path an agent's answer takes.
    Returns None if no candidate format scores as correct.
    """
    benchmark = sample["benchmark"]
    gas = sample["golden_answers"]
    if not gas:
        candidates = ["None of the available tools can be used for this request."]
    else:
        fmts = _ORACLE_FORMATS.get(benchmark, _DEFAULT_ORACLE_FORMATS)
        candidates = [fmt(gas) for fmt in fmts]
    for message in candidates:
        record = {
            "benchmark": benchmark,
            "eval_config": sample.get("eval_config"),
            "golden_answers": gas,
            "prediction": {"tool_calls": arb_parse.parse_tool_calls(message, benchmark)},
        }
        if arb_score.score_record(record).get("correct"):
            return message
    return None


def render_conversation(messages: list[dict[str, str]]) -> str:
    parts = []
    for m in messages:
        parts.append(f'<message role="{m["role"]}">\n{m["content"]}\n</message>')
    return "\n\n".join(parts)


def _toml_str(value: Any) -> str:
    return json.dumps("" if value is None else str(value), ensure_ascii=False)


@dataclass
class ArbCase:
    task_id: str
    group: str
    mode: str  # "single" or "transition"
    sample: dict[str, Any]
    perturbation_type: str
    mdp_category: str
    error_message: str | None = None
    messages: list[dict[str, str]] = field(default_factory=list)


def read_parity_ids(path: Path = PARITY_IDS_FILE) -> set[str]:
    """Task ids listed in parity_task_ids.txt (comment lines skipped)."""
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found. --split parity/sanity needs a source checkout: run "
            "`uv run agentrobustbench` from src/agentrobustbench, or regenerate the "
            "file with --write-parity-ids."
        )
    return {
        line.strip() for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


def sanity_ids(parity_ids: set[str]) -> set[str]:
    """One parity task per group (the first id in sort order): 23 tasks.

    Used for the sanity run on both sides before the full parity runs.
    """
    first: dict[str, str] = {}
    for tid in sorted(parity_ids):
        first.setdefault(tid.split("__", 1)[0], tid)
    return set(first.values())


def _agent_side_parser() -> str:
    """vendor/arb_parse.py with its module docstring replaced by a generic one."""
    source = (VENDOR_DIR / "arb_parse.py").read_text(encoding="utf-8")
    if not source.startswith('"""'):
        raise RuntimeError("vendor/arb_parse.py must start with its module docstring")
    end = source.index('"""', 3) + 3
    return AGENT_PARSER_DOCSTRING + "\n" + source[end:].lstrip("\n")


class AgentRobustBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        data_dir: Path | None = None,
        split: str = "full",
        groups: list[str] | None = None,
        **kwargs,
    ):
        """
        Args:
            output_dir: Directory to write generated tasks to.
            limit: Generate at most this many tasks (after other filters).
            overwrite: Replace task directories that already exist.
            task_ids: Only generate these tasks; each entry may be a generated
                task id (directory name) or an upstream sample id (all groups).
            data_dir: Upstream hf_data/datasets/api_eval directory.
            split: "full" (all 3,721 cases), "parity" (ids in parity_task_ids.txt)
                or "sanity" (one parity task per group, 23 cases).
            groups: Only generate these groups (e.g. clean, same-name-a,
                transition-timeout).
        """
        if data_dir is None:
            raise ValueError("data_dir (upstream hf_data/datasets/api_eval) is required")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = set(task_ids) if task_ids else None
        self.data_dir = Path(data_dir)
        self.split = split
        self.groups = {g.lower() for g in groups} if groups else None

    # ------------------------------------------------------------------ cases
    def all_cases(self) -> list[ArbCase]:
        cases: list[ArbCase] = []
        clean: list[dict[str, Any]] = []
        for stem in STATIC_FILES:
            path = self.data_dir / f"{stem}.jsonl"
            if not path.exists():
                raise FileNotFoundError(f"Missing upstream file: {path}")
            group = _group_name(stem)
            for sample in load_samples(path):
                if is_multi_turn(sample):
                    continue
                pert = sample.get("perturbation") or {}
                cases.append(ArbCase(
                    task_id=make_task_id(group, sample["id"]),
                    group=group,
                    mode="single",
                    sample=sample,
                    perturbation_type=pert.get("type") or "clean",
                    mdp_category=pert.get("mdp_category") or "clean",
                    messages=build_messages(sample),
                ))
                if stem == "clean":
                    clean.append(sample)
        for ttype, message in TRANSITION_ERROR_MESSAGES.items():
            group = f"transition-{ttype.replace('_', '-')}"
            for sample in clean:
                cases.append(ArbCase(
                    task_id=make_task_id(group, sample["id"]),
                    group=group,
                    mode="transition",
                    sample=sample,
                    perturbation_type=f"transient_{ttype}",
                    mdp_category="transition",
                    error_message=message,
                    messages=build_messages(sample),
                ))
        dupes = [i for i, n in Counter(c.task_id for c in cases).items() if n > 1]
        if dupes:
            raise RuntimeError(f"Task id collision: {sorted(dupes)[:5]}")
        return cases

    def selected_cases(self) -> list[ArbCase]:
        cases = self.all_cases()
        if self.split in ("parity", "sanity"):
            wanted = read_parity_ids()
            if self.split == "sanity":
                wanted = sanity_ids(wanted)
            cases = [c for c in cases if c.task_id in wanted]
        elif self.split != "full":
            raise ValueError(f"Unknown split: {self.split}")
        if self.groups:
            cases = [c for c in cases if c.group in self.groups]
        if self.task_ids:
            cases = [c for c in cases
                     if c.task_id in self.task_ids or c.sample["id"] in self.task_ids]
        if self.limit is not None:
            cases = cases[: self.limit]
        return cases

    @staticmethod
    def sample_parity_ids(cases: list[ArbCase], per_group: int, seed: int) -> list[str]:
        """Deterministic stratified sample: `per_group` tasks from each of the 23 groups."""
        by_group: dict[str, list[str]] = {}
        for c in cases:
            by_group.setdefault(c.group, []).append(c.task_id)
        picked: list[str] = []
        for group in sorted(by_group):
            ids = sorted(by_group[group])
            picked.extend(sorted(random.Random(f"{seed}:{group}").sample(ids, min(per_group, len(ids)))))
        return picked

    # --------------------------------------------------------------- writing
    def run(self) -> None:
        cases = self.selected_cases()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = skipped = 0
        for case in cases:
            task_dir = self.output_dir / case.task_id
            if task_dir.exists():
                if not self.overwrite:
                    skipped += 1
                    continue
                shutil.rmtree(task_dir)
            self._write_task(case, task_dir)
            written += 1
        print(f"Wrote {written} tasks to {self.output_dir} ({skipped} existing skipped)")

    def _write_task(self, case: ArbCase, task_dir: Path) -> None:
        shutil.copytree(TEMPLATE_DIR, task_dir,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        sample = case.sample
        benchmark = sample["benchmark"]

        # instruction.md
        instr = (task_dir / "instruction.md").read_text(encoding="utf-8")
        instr = instr.replace("__CONVERSATION__", render_conversation(case.messages))
        (task_dir / "instruction.md").write_text(instr, encoding="utf-8")

        # task.toml
        keywords = ["tool-use", "function-calling", "robustness",
                    case.mdp_category, case.perturbation_type, benchmark]
        toml = (task_dir / "task.toml").read_text(encoding="utf-8")
        for key, value in {
            "__TASK_NAME__": f"{ORG}/{case.task_id}",
            "__KEYWORDS__": json.dumps(keywords),
            "__SOURCE_ID__": _toml_str(sample["id"]),
            "__SOURCE_BENCHMARK__": _toml_str(benchmark),
            "__PERTURBATION_TYPE__": _toml_str(case.perturbation_type),
            "__MDP_CATEGORY__": _toml_str(case.mdp_category),
        }.items():
            toml = toml.replace(key, value)
        (task_dir / "task.toml").write_text(toml, encoding="utf-8")

        # environment: runtime config, parser, chat messages (no answers, and
        # nothing that names the source benchmark)
        runtime_dir = task_dir / "environment" / "arb_runtime"
        (runtime_dir / "arb_parse.py").write_text(_agent_side_parser(), encoding="utf-8")
        (runtime_dir / "runtime.json").write_text(json.dumps({
            "benchmark": benchmark,
            "mode": case.mode,
            "error_message": case.error_message,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        task_input = task_dir / "environment" / "task"
        task_input.mkdir(parents=True, exist_ok=True)
        (task_input / "messages.json").write_text(
            json.dumps(case.messages, ensure_ascii=False, indent=2), encoding="utf-8")

        # tests: expected answers + vendored parser/scorer
        tests_dir = task_dir / "tests"
        shutil.copy2(VENDOR_DIR / "arb_parse.py", tests_dir / "arb_parse.py")
        shutil.copy2(VENDOR_DIR / "arb_score.py", tests_dir / "arb_score.py")
        (tests_dir / "expected.json").write_text(json.dumps({
            "task_id": case.task_id,
            "source_id": sample["id"],
            "benchmark": benchmark,
            "mode": case.mode,
            "perturbation_type": case.perturbation_type,
            "mdp_category": case.mdp_category,
            "eval_config": sample.get("eval_config"),
            "golden_answers": sample["golden_answers"],
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        # solution: submit the golden calls (twice for transition: retry after the error)
        message = oracle_message(sample)
        if message is None:
            raise RuntimeError(f"No oracle format scores as correct for {case.task_id}")
        delim = "ARB_ORACLE_EOF"
        if delim in message:
            raise RuntimeError(f"Oracle text for {case.task_id} contains {delim}")
        step = f"submit-response <<'{delim}'\n{message}\n{delim}\n"
        steps = step + ("\n" + step if case.mode == "transition" else "")
        solve = (task_dir / "solution" / "solve.sh").read_text(encoding="utf-8")
        (task_dir / "solution" / "solve.sh").write_text(
            solve.replace("__ORACLE_STEPS__", steps.rstrip("\n")), encoding="utf-8")
