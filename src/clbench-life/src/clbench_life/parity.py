"""What the parity runs need on each side.

Harbor side: parity_agent.py sends the conversation in the task's message files, as
infer.py sends the one in the JSONL file. The job sets TAMPERING_CHECK=false, so both sides
are scored by upstream's rules.

Original side: CL-bench's infer.py and eval.py run unchanged on the parity tasks:

    uv run clbench-life-parity parity.jsonl
    python infer.py --input parity.jsonl --output outputs/run1.jsonl --model <model>
    python eval.py --input outputs/run1.jsonl --judge-model gpt-5.1-2025-11-13 --reasoning-effort high
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from .adapter import parity_ids
from .upstream import load_tasks

MESSAGE_FILE = re.compile(r"(\d+)_(user|assistant)\.md")


def read_messages(folder: Path) -> list[dict[str, str]]:
    """Turn a task's message files back into upstream's list of messages."""
    found = sorted((int(m[1]), m[2], path) for path in folder.iterdir() if (m := MESSAGE_FILE.fullmatch(path.name)))
    if not found or [number for number, _, _ in found] != list(range(1, len(found) + 1)):
        raise ValueError(f"the message files in {folder} are not complete")
    return [{"role": role, "content": path.read_bytes().decode("utf-8")} for _, role, path in found]


def write_original_subset(path: Path, upstream_dir: Path | None = None) -> int:
    """Copy the parity tasks out of upstream's file, unchanged and in the same order."""
    tasks = load_tasks(upstream_dir)
    chosen = parity_ids(tasks)
    lines = [task.line for task in tasks if task.task_id in chosen]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return len(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the parity tasks for CL-bench's infer.py and eval.py.")
    parser.add_argument("output", type=Path, help="the JSONL file to write")
    parser.add_argument("--upstream-dir", type=Path, metavar="DIR", help='folder with "CL-bench Life.jsonl"')
    args = parser.parse_args()
    try:
        count = write_original_subset(args.output, args.upstream_dir)
    except (OSError, ValueError) as error:
        parser.exit(1, f"clbench-life-parity: {error}\n")
    print(f"Wrote {count} tasks to {args.output}")


if __name__ == "__main__":
    main()
