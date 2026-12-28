"""Score the submitted file with the pinned BBEH evaluator in a clean container."""

import contextlib
import io
from pathlib import Path

# Upstream evaluates eight demonstration examples at import time.
with contextlib.redirect_stdout(io.StringIO()):
    from evaluate import evaluate_correctness


def grade(answer: Path, target: Path) -> int:
    reference = target.read_text(encoding="utf-8")
    try:
        if answer.is_symlink() or not answer.is_file():
            return 0
        sample = answer.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return 0
    return int(evaluate_correctness(sample, reference))


if __name__ == "__main__":
    print(grade(Path("/workspace/answer.txt"), Path(__file__).with_name("target.txt")))
