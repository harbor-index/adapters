"""Use the generated, pinned verifier for the upstream harness's scoring step."""

import importlib.util
import tempfile
from pathlib import Path

TASKS: dict[str, Path] = {}


def score_reply(puzzle, output: str):
    from ppbench.benchmarks.strategy import StrategyResult

    from ppbench_adapter.adapter import TEMPLATE_DIR

    script = TASKS[puzzle.url] / "tests" / "verify.py"
    if script.read_bytes() != (TEMPLATE_DIR / "tests" / "verify.py").read_bytes():
        raise ValueError(f"Stale or modified verifier in {script}")
    # Load a private module instance per concurrent task. Its worker resolves
    # config.json beside this task's verify.py, exactly as it does in Harbor.
    spec = importlib.util.spec_from_file_location("ppbench_verifier", script)
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    with tempfile.TemporaryDirectory() as tmp:
        verifier.ANSWER = Path(tmp) / "answer.md"
        verifier.ANSWER.write_bytes(output.encode("utf-8"))
        details = verifier.score()

    return StrategyResult(
        is_success=details.get("is_success", False),
        parsed_moves=verifier.parse_moves(output)
        if details["parsed_move_count"]
        else [],
        raw_output=output,
        detail_data={"verifier": details},
    )
