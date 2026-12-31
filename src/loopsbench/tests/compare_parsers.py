"""Compare a ledger of archived raw verification logs with LoopsBench f44331c."""
import argparse
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

from loopsbench.handlers.trial_handler import Task
from loopsbench.harness.harness import Harness
from loopsbench.parsers._text_utils import normalize_terminal_text
from loopsbench.parsers.base_parser import ParseContext
from loopsbench.parsers.parser_factory import ParserFactory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jobs", type=Path)
    parser.add_argument("tasks", type=Path)
    args = parser.parse_args()
    template = Path(__file__).resolve().parents[1] / "src/loopsbench/task-template/tests"
    spec = importlib.util.spec_from_file_location("grader", template / "loopsbench_grade.py")
    grader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(grader)
    harness = object.__new__(Harness)
    index = {re.sub("[^a-z0-9]+", "-", p.name[5:].lower()): p for p in args.tasks.glob("task_*")}
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["task", "job", "log_sha256", "exit", "summary_only", "cases", "original", "harbor"])
    evidence = Path(__file__).resolve().parents[1] / "evidence"
    with (evidence / "oracle-74e0a92.csv").open() as stream:
        entries = {r["task"]: r for r in csv.DictReader(stream)}
    with (evidence / "parser-differential.csv").open() as stream:
        jobs = {r["task"]: r["job"] for r in csv.DictReader(stream)}
    if jobs.keys() != entries.keys() or len(jobs) != 104:
        raise ValueError("Incomplete archive index")
    for name, row in sorted(entries.items()):
        task = Task.from_yaml(index[name] / "task.yaml")
        source, = task.get_result_sources()
        if source.format != "terminal-text" or source.path != "post-test.txt":
            raise ValueError(f"{name} requires {source}")
        trial, = (args.jobs / jobs[name]).glob(name + "__*")
        if json.loads((trial / "lock.json").read_text())["task"]["digest"] != row["package_digest"]:
            raise ValueError(f"Lock mismatch for {name}")
        raw = (trial / "verifier/post-test.txt").read_bytes()
        text = raw.decode(errors="replace")
        code = json.loads((trial / "verifier/loopsbench_result.json").read_text())["exit_code"]
        lines = normalize_terminal_text(text).splitlines()
        log = "\n".join(line for line in lines if not re.fullmatch(r"__EXIT__-?\d+", line.strip()))
        log = log.rstrip() + f"\n__EXIT__{code}\n"
        parsed = ParserFactory.get_parser(source.format).parse(ParseContext(
            source_name="terminal", format=source.format, raw_text=log, task_id=index[name].name,
            is_fallback=source.fallback))
        original = harness._merge_result_sets([parsed]) or {}
        merged = {k: v.value for k, v in original.items()}
        port = grader.merge_results(*grader.parse(log))
        resolved = code != 124 and harness._is_resolved(original)
        result = grader.grade(text, code)
        if merged != port or resolved != result["resolved"] or resolved != bool(int(row["reward"])):
            raise ValueError(f"Differential mismatch on {name}")
        cases = sum(k not in {grader.TAIL_CASE_ID, "__summary__"} for k in merged)
        writer.writerow([name, trial.parent.name, hashlib.sha256(raw).hexdigest(), code,
                         int(parsed.is_summary_only), cases, int(resolved), int(result["resolved"])])


if __name__ == "__main__":
    main()
