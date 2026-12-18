"""Top-level Oracle solution dispatcher across all 107 Commerce Agent Bench tasks."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from .oracle_shard1 import write_shard1_solution
from .oracle_shard2 import write_shard2_solution
from .oracle_shard3 import write_shard3_solution
from .oracle_shard4 import write_shard4_solution
from .oracle_shard5 import write_shard5_solution

if TYPE_CHECKING:
    from .generation import ParsedTask


def write_oracle_solution(
    *,
    task: "ParsedTask",
    repo_dir: Path,
    solution_dir: Path,
) -> None:
    """Write `oracle_solve.py` and `oracle_payload.json` for a Harbor task."""
    _ = repo_dir
    tid = task.task_id
    handled = (
        write_shard1_solution(tid, task.case_dir, solution_dir)
        or write_shard2_solution(tid, solution_dir)
        or write_shard3_solution(tid, solution_dir)
        or write_shard4_solution(tid, task.case_dir, solution_dir)
        or write_shard5_solution(tid, task.case_dir, solution_dir)
    )
    if not handled:
        raise ValueError(f"No Oracle solution registered for task_id={tid!r}")
    solve_py = solution_dir / "oracle_solve.py"
    if solve_py.is_file():
        os.chmod(solve_py, 0o755)
