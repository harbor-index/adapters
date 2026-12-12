"""Turn EEGAgentBench scenarios (T2, T4, T5, T6) into Harbor tasks."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path

from eeg_agent_bench.core.scenario import load_scenarios
from eeg_agent_bench.tasks.registry import display_task_id, get_task_bundle
from eeg_agent_bench.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

UPSTREAM_REPO = "https://github.com/528why/EEGAgentBenchmark.git"
UPSTREAM_COMMIT = "279601a3b689437f2484f50b025ea0fefcbb83ef"
HF_REPO = "whhhy123/EEGAgentBenchmark"
HF_REVISION = "7df779ac14573a61be9eb29c6ba2f84bc890c0d0"

PACKAGE = Path(__file__).resolve().parent
TEMPLATE = PACKAGE / "task-template"
SIGNAL_FILES = json.loads((PACKAGE / "signal_files.json").read_text(encoding="utf-8"))

# T1 has no recording and T3 (Bonn) data may not be used commercially.
TASKS = ("T2", "T4", "T5", "T6")
AGENT_TIMEOUT_SEC = {"T2": 1800, "T4": 3600, "T5": 10800, "T6": 10800}
# Parity subset: balanced by gold class, 87 of 846 tasks (about 10 percent).
PARITY_PER_CLASS = {"T2": 10, "T4": 3, "T5": 14, "T6": 20}


def task_name(scenario_id: str, display_id: str) -> str:
    # CHB-MIT has both chb02_16 and chb02_16+, so "+" must survive as a word.
    slug = re.sub(r"[^a-z0-9]+", "-", scenario_id.lower().replace("+", "-plus")).strip("-")
    return f"{display_id.lower()}-{slug}"


def fetch_upstream(cache_dir: Path) -> Path:
    repo = cache_dir / f"EEGAgentBenchmark-{UPSTREAM_COMMIT[:12]}"
    if not (repo / "benchmark").is_dir():
        repo.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--quiet", UPSTREAM_REPO, str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "checkout", "--quiet", UPSTREAM_COMMIT], check=True)
    check_commit(repo)
    return repo


def check_commit(repo: Path) -> None:
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          check=True, capture_output=True, text=True).stdout.strip()
    if head != UPSTREAM_COMMIT:
        raise RuntimeError(f"{repo} is at {head}, expected {UPSTREAM_COMMIT}")


def read_jsonl(path: Path) -> dict[str, str]:
    """scenario_id -> the exact JSON line from the upstream file."""
    lines = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            lines[json.loads(line)["scenario_id"]] = line
    return lines


def oracle_answer(display_id: str, gold: dict) -> dict:
    if display_id in ("T2", "T4"):
        return {"classification": gold["label"]}
    if display_id == "T5":
        return {"seizure_events": [{"onset_sec": a, "offset_sec": b} for a, b in gold["seizure_events"]]}
    labels = gold["epoch_labels_aasm"]
    rle, start = [], 0
    for i in range(1, len(labels) + 1):
        if i == len(labels) or labels[i] != labels[start]:
            rle.append({"start_epoch": start, "end_epoch": i - 1, "stage": labels[start]})
            start = i
    return {"hypnogram_rle": rle, "architecture": gold["architecture"]}


def parity_ids(display_id: str, golds: dict[str, dict]) -> list[str]:
    """A fixed, balanced subset: within each gold class, the ids with the smallest sha256."""
    groups = defaultdict(list)
    for sid, gold in golds.items():
        key = gold["has_seizure"] if display_id == "T5" else gold["label"]
        groups[key].append(sid)
    chosen = []
    for key in sorted(groups, key=str):
        ranked = sorted(groups[key], key=lambda s: hashlib.sha256(s.encode()).hexdigest())
        chosen += ranked[: PARITY_PER_CLASS[display_id]]
    return sorted(chosen)


class EegAgentBenchAdapter:
    def __init__(self, output_dir: Path, source_dir: Path, tasks=TASKS, task_ids=None,
                 limit=None, overwrite=False, split="full", agent_network="allowlist"):
        self.output_dir = Path(output_dir)
        self.source_dir = Path(source_dir)
        self.tasks = tuple(tasks)
        self.task_ids = set(task_ids) if task_ids else None
        self.limit = limit
        self.overwrite = overwrite
        self.split = split
        self.agent_network = agent_network
        self.registry = ToolRegistry.from_config(self.source_dir / "configs" / "tools.yaml")

    def scenarios(self):
        bench = self.source_dir / "benchmark"
        for display_id in self.tasks:
            public = read_jsonl(bench / "scenarios" / f"{display_id}.jsonl")
            runtime = read_jsonl(bench / "runtime" / f"{display_id}.jsonl")
            keys = read_jsonl(bench / "answer_keys" / f"{display_id}.jsonl")
            golds = {sid: json.loads(line)["gold"] for sid, line in keys.items()}
            wanted = parity_ids(display_id, golds) if self.split == "parity" else sorted(public)
            for sid in wanted:
                name = task_name(sid, display_id)
                if self.task_ids and sid not in self.task_ids and name not in self.task_ids:
                    continue
                yield display_id, sid, name, public[sid], runtime[sid], keys[sid]

    def run(self) -> list[Path]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        items = list(self.scenarios())
        names = [item[2] for item in items]
        if len(set(names)) != len(names):
            raise ValueError("two scenarios map to the same task name")
        if self.task_ids:
            found = {i[1] for i in items} | {i[2] for i in items}
            missing = self.task_ids - found
            if missing:
                raise ValueError(f"unknown task ids: {sorted(missing)}")
        if self.limit is not None:
            items = items[: self.limit]
        written = [self.generate(*item) for item in items]
        logger.info("Wrote %d tasks to %s", len(written), self.output_dir)
        return written

    def generate(self, display_id, sid, name, public_line, runtime_line, key_line) -> Path:
        task_dir = self.output_dir / name
        if task_dir.exists():
            if not self.overwrite:
                logger.info("Skipping %s (exists; pass --overwrite)", name)
                return task_dir
            shutil.rmtree(task_dir)
        shutil.copytree(TEMPLATE, task_dir)

        work = task_dir / "tests"
        (work / "scenario.jsonl").write_text(public_line + "\n", encoding="utf-8")
        (work / "answer_key.jsonl").write_text(key_line + "\n", encoding="utf-8")
        scenario = load_scenarios(work / "scenario.jsonl")[0]
        if display_task_id(scenario.task_id) != display_id:
            raise ValueError(f"{sid}: task id {scenario.task_id} is not {display_id}")

        # The prompt exactly as the upstream runtime builds it for this scenario.
        task = get_task_bundle(scenario.task_id).task
        messages = task.build_messages(scenario, self.registry.list_for_scenario(scenario))
        roles = [m["role"] for m in messages]
        if roles != ["system", "user"]:
            raise ValueError(f"{sid}: unexpected message roles {roles}")
        # task-template/instruction.md is a short note followed by the two prompts.
        instruction = task_dir / "instruction.md"
        head, _, rest = instruction.read_text(encoding="utf-8").partition("{system_prompt}")
        middle, _, end = rest.partition("{user_prompt}")
        instruction.write_text(head + messages[0]["content"] + middle + messages[1]["content"] + end,
                               encoding="utf-8")

        toml = task_dir / "task.toml"
        toml.write_text(
            toml.read_text(encoding="utf-8")
            .replace("{task_name}", name)
            .replace("{task_key}", scenario.task_name)
            .replace("{display_id}", display_id)
            .replace("{dataset}", scenario.dataset)
            .replace("{scenario_id}", sid)
            .replace("{agent_timeout}", f"{AGENT_TIMEOUT_SEC[display_id]:.1f}"),
            encoding="utf-8",
        )
        if self.agent_network == "public":
            text = toml.read_text(encoding="utf-8")
            marker = 'allowed_hosts = ["eeg-tools"]\n'
            start = text.index("# Upstream agents only see the tools.")
            end = text.index(marker) + len(marker)
            toml.write_text(text[:start] + text[end:], encoding="utf-8")

        tools = task_dir / "environment" / "eeg-tools"
        (tools / "scenario.jsonl").write_text(public_line + "\n", encoding="utf-8")
        (tools / "runtime.jsonl").write_text(runtime_line + "\n", encoding="utf-8")
        shutil.copy(self.source_dir / "configs" / "tools.yaml", tools / "tools.yaml")
        main = task_dir / "environment"
        (main / "scenario.jsonl").write_text(public_line + "\n", encoding="utf-8")
        shutil.copy(self.source_dir / "configs" / "tools.yaml", main / "tools.yaml")
        records = json.loads(runtime_line)["records"]
        if len(records) != 1:
            raise ValueError(f"{sid}: expected one record, got {len(records)}")
        path = records[0]["data_path"]
        signal = {"repo": HF_REPO, "revision": HF_REVISION, "path": path, **SIGNAL_FILES[path]}
        (tools / "signal.json").write_text(json.dumps(signal, indent=2) + "\n", encoding="utf-8")

        gold = json.loads(key_line)["gold"]
        oracle = {"record_id": records[0]["record_id"], "answer": oracle_answer(display_id, gold)}
        (task_dir / "solution" / "oracle_answer.json").write_text(
            json.dumps(oracle, indent=2) + "\n", encoding="utf-8"
        )
        return task_dir
