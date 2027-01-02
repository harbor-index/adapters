"""SSI-Bench task accuracy and pairwise accuracy, using only the standard library.

See SSIBenchDataset.evaluate at PIER-Lab/SSI-Bench commit c996dccb94ad422c1994d9fb90e3eb67e251e463.
The last valid permutation wins, including lists embedded in prose.
"""

import ast
import errno
import json
import os
import re
import stat
from itertools import combinations
from pathlib import Path


def extract(text: str, size: int) -> list[int] | None:
    depth = 0
    result = None
    for i, char in enumerate(text):
        if char == "[":
            if depth == 0:
                start = i
            depth += 1
        elif char == "]" and depth > 0:
            depth -= 1
            if depth:
                continue
            try:
                parsed = ast.literal_eval(text[start : i + 1])
                if not isinstance(parsed, list) or len(parsed) != size:
                    continue
                if not all(
                    type(v) is int
                    or isinstance(v, str)
                    and re.fullmatch(r"\s*-?\d+\s*", v)
                    for v in parsed
                ):
                    continue
                candidate = list(map(int, parsed))
            except (ValueError, SyntaxError, TypeError, RecursionError, OverflowError):
                continue
            if sorted(candidate) == list(range(1, size + 1)):
                result = candidate
    return result


def grade(text: str, expected: list[int]) -> tuple[int, float]:
    pred = extract(text, len(expected))
    if pred is None:
        return 0, 0.0
    positions = {v: i for i, v in enumerate(pred)}
    pairs = list(combinations(expected, 2))
    correct = sum(positions[a] < positions[b] for a, b in pairs)
    return int(expected == pred), correct / len(pairs)


def read_answer(path: Path) -> str:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        if exc.errno in (
            errno.ENOENT,
            errno.EISDIR,
            errno.ELOOP,
            errno.ENXIO,
            errno.EACCES,
        ):
            return ""
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return ""
        data = os.read(fd, 65537)
    finally:
        os.close(fd)
    if len(data) > 65536:
        return ""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return ""


if __name__ == "__main__":
    answer = json.loads(Path("/tests/expected.txt").read_text(encoding="ascii"))
    if (
        not isinstance(answer, list)
        or len(answer) not in (3, 4)
        or not all(type(x) is int for x in answer)
        or sorted(answer) != list(range(1, len(answer) + 1))
    ):
        raise ValueError("Invalid reference permutation")
    reward, pairwise = grade(read_answer(Path("/app/answer.txt")), answer)
    Path("/logs/verifier/pairwise.json").write_text(
        json.dumps({"pairwise_accuracy": pairwise}) + "\n", encoding="ascii"
    )
    print(reward)
