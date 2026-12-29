"""Turn EEGAgentBench scenarios (T1, T2, T4, T5, T6) into Harbor tasks."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import subprocess
import tempfile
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

# T3 is left out: the Bonn recordings may only be used for research and teaching.
TASKS = ("T1", "T2", "T4", "T5", "T6")
AGENT_TIMEOUT_SEC = {"T1": 900, "T2": 1800, "T4": 3600, "T5": 10800, "T6": 10800}
# eeg-tools keeps the whole recording in memory, and some providers count the
# main container and eeg-tools together.
RESOURCES = {"T1": (1, 2048), "T2": (2, 4096), "T4": (2, 4096), "T5": (2, 8192), "T6": (2, 8192)}
# Parity subset: this many per gold class (the answer letter in T1, seizure or
# none in T5; T6 has one class). 85 of the 884 tasks, 9.6 %.
PARITY_PER_CLASS = {"T1": 3, "T2": 6, "T4": 5, "T5": 10, "T6": 20}

# Upstream numbers the records in order. In T2 the number gives the class and in T4
# it is the subject number of the public dataset, so every task gets the same id.
RECORD_ID = {"T2": "EPOCH_00001", "T4": "EEG_0001", "T5": "EEG_0001", "T6": "EEG_0001"}
T6_SOURCE = re.compile(r"Sleep-EDFx, Sleep (?:Cassette|Telemetry) ")

NOTE = """\
The EEG recording for this task is not in your container. You can only look at it through the tools of the `eeg-tools` MCP server.

Call those tools directly, with the record ID given below. When you are done, call `submit_final_answer` on the same server and pass your answer as its arguments, following the output schema below. If the answer does not fit the schema, the tool tells you what is wrong and you can call it again. Only the accepted answer counts.

The text below also explains how to call tools and how to answer with JSON blocks. Nothing reads those blocks here, so use the MCP tools instead."""
NOTE_T1 = """\
Give your answer by calling `submit_final_answer` on the `eeg-tools` MCP server, with the option letter as `answer`. This task has no recording and no other tools.

The text below asks for a JSON block at the end of your reply. Nothing reads that block here, so call the tool instead."""


def task_name(scenario_id: str, display_id: str) -> str:
    """Upstream ids contain the T2 class and the source recording, so use a hash."""
    return f"{display_id.lower()}-{hashlib.sha256(scenario_id.encode()).hexdigest()[:8]}"


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def hide_source(display_id: str, line: str) -> str:
    """Take the numbered record id and the T6 dataset name out of a scenario or runtime line.

    parity_subset.py applies the same change to the files for the original side, so
    both sides get the same prompt.
    """
    row = json.loads(line)
    if display_id == "T1":
        return line
    if len(row["records"]) != 1:
        raise ValueError(f"{row['scenario_id']}: expected one record, got {len(row['records'])}")
    record = row["records"][0]
    record["record_id"] = RECORD_ID[display_id]
    if display_id == "T6" and "input" in row:
        context, found = T6_SOURCE.subn("", row["input"]["clinical_context"])
        if found != 1:
            raise ValueError(f"{row['scenario_id']}: unexpected clinical context")
        row["input"]["clinical_context"] = context
        for metadata in (record["metadata"], row["input"]["metadata"]):
            metadata.pop("source", None)
    return json.dumps(row, ensure_ascii=False, separators=(",", ":"))


def fetch_upstream(cache_dir: Path) -> Path:
    """Clone the pinned commit once. It only lands in the cache after the checkout worked."""
    repo = cache_dir / f"EEGAgentBenchmark-{UPSTREAM_COMMIT[:12]}"
    if not repo.is_dir():
        cache_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache_dir, ignore_cleanup_errors=True) as tmp:
            clone = Path(tmp) / "repo"
            try:
                subprocess.run(["git", "clone", "--quiet", UPSTREAM_REPO, str(clone)], check=True)
                subprocess.run(["git", "-C", str(clone), "checkout", "--quiet", UPSTREAM_COMMIT], check=True)
            except (OSError, subprocess.CalledProcessError) as error:
                raise RuntimeError(f"could not get {UPSTREAM_REPO} at {UPSTREAM_COMMIT[:12]} ({error}). "
                                   "Clone it yourself and pass --source-dir.") from error
            shutil.move(str(clone), str(repo))
    check_commit(repo)
    return repo


def check_commit(repo: Path) -> None:
    try:
        head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                              check=True, capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as error:
        raise RuntimeError(f"{repo} is not a git checkout of {UPSTREAM_REPO}") from error
    if head != UPSTREAM_COMMIT:
        raise RuntimeError(f"{repo} is at {head}, expected {UPSTREAM_COMMIT}. "
                           "Delete it or pass another --source-dir.")


def read_jsonl(path: Path) -> dict[str, str]:
    """scenario_id -> the exact JSON line from the upstream file."""
    lines = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            lines[json.loads(line)["scenario_id"]] = line
    return lines


def oracle_answer(display_id: str, gold: dict) -> dict:
    if display_id == "T1":
        return {"answer": gold["answer"]}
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
    """A fixed subset: within each gold class, the ids with the smallest sha256."""
    groups = defaultdict(list)
    for sid, gold in golds.items():
        groups[gold[{"T1": "answer", "T5": "has_seizure"}.get(display_id, "label")]].append(sid)
    chosen = []
    for key in sorted(groups, key=str):
        ranked = sorted(groups[key], key=lambda s: hashlib.sha256(s.encode()).hexdigest())
        chosen += ranked[: PARITY_PER_CLASS[display_id]]
    return sorted(chosen)


class EegAgentBenchAdapter:
    def __init__(self, output_dir: Path, source_dir: Path, tasks=TASKS, task_ids=None,
                 limit=None, overwrite=False, split="full"):
        self.output_dir = Path(output_dir)
        self.source_dir = Path(source_dir)
        self.tasks = tuple(tasks)
        self.task_ids = set(task_ids) if task_ids else None
        self.limit = limit
        self.overwrite = overwrite
        self.split = split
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
        # Written under a temporary name first, so an interrupted run leaves no half task behind.
        final_dir, task_dir = task_dir, self.output_dir / f".{name}.tmp"
        shutil.rmtree(task_dir, ignore_errors=True)
        shutil.copytree(TEMPLATE, task_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

        # Docker takes a context file for unchanged if its path, size and mtime match the last build.
        # Two tasks can agree in size and mtime, so the files that differ get the task's hash in their name.
        key = name.rsplit("-", 1)[1]
        tests = task_dir / "tests"
        public_line = hide_source(display_id, public_line)
        write(tests / f"scenario-{key}.jsonl", public_line + "\n")
        write(tests / f"answer_key-{key}.jsonl", key_line + "\n")
        scenario = load_scenarios(tests / f"scenario-{key}.jsonl")[0]
        if display_task_id(scenario.task_id) != display_id:
            raise ValueError(f"{sid}: task id {scenario.task_id} is not {display_id}")

        # The prompt as the upstream runtime builds it for this scenario, after a short note.
        task = get_task_bundle(scenario.task_id).task
        messages = task.build_messages(scenario, self.registry.list_for_scenario(scenario))
        roles = [m["role"] for m in messages]
        if roles != ["system", "user"]:
            raise ValueError(f"{sid}: unexpected message roles {roles}")
        parts = {"note": NOTE_T1 if display_id == "T1" else NOTE,
                 "system_prompt": messages[0]["content"], "user_prompt": messages[1]["content"]}
        instruction = task_dir / "instruction.md"
        write(instruction, re.sub(r"\{(note|system_prompt|user_prompt)\}", lambda m: parts[m[1]],
                                  instruction.read_text(encoding="utf-8")))

        cpus, memory_mb = RESOURCES[display_id]
        values = {"task_name": name, "task_key": scenario.task_name, "display_id": display_id,
                  "dataset": scenario.dataset, "scenario_id": sid,
                  "agent_timeout": f"{AGENT_TIMEOUT_SEC[display_id]:.1f}",
                  "cpus": str(cpus), "memory_mb": str(memory_mb)}
        toml = task_dir / "task.toml"
        write(toml, re.sub(r"\{(\w+)\}", lambda m: values[m[1]], toml.read_text(encoding="utf-8")))

        # eeg-tools gets the recording under a neutral name.
        tools = task_dir / "environment" / "eeg-tools"
        runtime = json.loads(hide_source(display_id, runtime_line))
        signal = None
        if display_id != "T1":
            path = runtime["records"][0]["data_path"]
            file = "recording" + Path(path).suffix
            runtime["records"][0]["data_path"] = file
            signal = {"repo": HF_REPO, "revision": HF_REVISION, "path": path, "file": file, **SIGNAL_FILES[path]}
        write(tools / f"scenario-{key}.jsonl", public_line + "\n")
        write(tools / f"runtime-{key}.jsonl", json.dumps(runtime) + "\n")
        write(tools / f"signal-{key}.json", json.dumps(signal, indent=2) + "\n")
        write(tools / "tools.yaml", (self.source_dir / "configs" / "tools.yaml").read_text(encoding="utf-8"))

        oracle = {"record_id": RECORD_ID.get(display_id), "answer": oracle_answer(display_id, json.loads(key_line)["gold"])}
        write(task_dir / "solution" / "oracle_answer.json", json.dumps(oracle, indent=2) + "\n")
        return task_dir.rename(final_dir)
