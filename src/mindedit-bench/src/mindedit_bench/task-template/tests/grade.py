"""Score one final option. See MindEdit-Bench, Appendix E."""

import os
import re
import stat
from pathlib import Path

# The paper specifies final-letter extraction but does not publish its regex.
# Accept a single final line (including common formatting), never a list of guesses.
OPTION = re.compile(
    r"(?:(?i:(?:final\s+)?answer)\s*[:：]\s*)?"
    r"(?:\(([A-X])\)|\[([A-X])\]|([A-X]))[.!。]?"
)


def extract(text: str) -> str | None:
    result = None
    for line in text.strip().splitlines():
        if not line.strip():
            continue
        match = OPTION.fullmatch(line.strip().replace("*", "").replace("`", ""))
        if match and result:
            return None
        if match:
            result = next(value for value in match.groups() if value)
        elif result:
            return None
    return result


def score(path: Path, expected: str) -> int:
    # Do not follow a link into /tests, block on a FIFO, or read unbounded data.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except (FileNotFoundError, IsADirectoryError, PermissionError):
        return 0
    except OSError as exc:
        import errno

        if exc.errno in (errno.ELOOP, errno.ENXIO):
            return 0
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return 0
        data = os.read(fd, 65537)
    finally:
        os.close(fd)
    if len(data) > 65536:
        return 0
    try:
        return int(extract(data.decode("utf-8")) == expected)
    except UnicodeDecodeError:
        return 0


if __name__ == "__main__":
    gold = Path("/tests/expected.txt").read_text(encoding="ascii").strip()
    if not re.fullmatch("[A-X]", gold):
        raise ValueError("Missing or invalid reference label")
    reward = score(Path("/app/answer.txt"), gold)
    print(reward)
