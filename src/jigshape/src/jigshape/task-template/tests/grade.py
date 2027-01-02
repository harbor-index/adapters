"""JigShape Appendix D metrics. Piece accuracy is the Harbor reward."""

import errno
import json
import os
import stat
from pathlib import Path

ZERO = {
    "piece_accuracy": 0.0,
    "exact_match": 0,
    "adjacency_accuracy": 0.0,
    "shape_compatibility": 0.0,
    "valid_grid": False,
}
MAX_SIZE = 128 * 1024


def object_without_duplicates(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("Repeated JSON key")
        obj[k] = v
    return obj


def reject_constant(name):
    raise ValueError(f"Not JSON: {name}")


def parse(text: str, n: int) -> dict[str, tuple[int, int]]:
    try:
        data = json.loads(
            text,
            object_pairs_hook=object_without_duplicates,
            parse_constant=reject_constant,
        )
    except (ValueError, RecursionError):
        return {}
    keys = {str(i) for i in range(n * n)}
    if not isinstance(data, dict) or not data.keys() <= keys:
        return {}
    return {
        k: tuple(v)
        for k, v in data.items()
        if isinstance(v, list)
        and len(v) == 2
        and all(type(i) is int and 0 <= i < n for i in v)
    }


def neighbors(board, n):
    for (r, c), p in board.items():
        if c + 1 < n:
            yield p, board[r, c + 1], "right", "left"
        if r + 1 < n:
            yield p, board[r + 1, c], "bottom", "top"


def grade(text: str, reference: dict) -> dict:
    n = reference["grid_size"]
    gold = {k: tuple(v) for k, v in reference["id_to_position"].items()}
    prediction = parse(text, n)
    if not prediction:
        return ZERO.copy()
    # PA and AA have fixed denominators. A missing placement cannot contribute.
    # SC requires a complete board to define the internal edges.
    correct = sum(prediction.get(k) == pos for k, pos in gold.items())
    solved = {v: k for k, v in gold.items()}
    adjacency = 0
    for p, q, _, _ in neighbors(solved, n):
        if p in prediction and q in prediction:
            r, c = prediction[p]
            x, y = prediction[q]
            adjacency += abs(r - x) + abs(c - y) == 1
    board = {v: k for k, v in prediction.items()}
    valid = len(board) == n * n
    compatible = 0
    if valid:
        shapes = reference["edge_signatures"]
        for p, q, a, b in neighbors(board, n):
            compatible += {shapes[p][a], shapes[q][b]} == {"tab", "blank"}
    edges = 2 * n * (n - 1)
    return {
        "piece_accuracy": correct / (n * n),
        "exact_match": int(correct == n * n),
        "adjacency_accuracy": adjacency / edges,
        "shape_compatibility": compatible / edges,
        "valid_grid": valid,
    }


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
        data = os.read(fd, MAX_SIZE + 1)
    finally:
        os.close(fd)
    if len(data) > MAX_SIZE:
        return ""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return ""


if __name__ == "__main__":
    reference = json.loads(Path("/tests/reference.json").read_text(encoding="utf-8"))
    metrics = grade(read_answer(Path("/app/answer.json")), reference)
    Path("/logs/verifier/metrics.json").write_text(
        json.dumps(metrics) + "\n", encoding="ascii"
    )
    print(metrics["piece_accuracy"])
