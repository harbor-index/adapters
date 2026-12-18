"""Compare one decimal integer with the released answer."""

import os
import stat
import sys


def matches(path: str, expected: int) -> bool:
    # Reject links and special files without blocking on a pipe or reading a device.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as submission:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return False
            data = submission.read(4097)
    except OSError:
        return False
    value = data.strip()
    return (
        len(data) <= 4096
        and value.isdigit()
        and value.lstrip(b"0") == str(expected).encode()
    )


if __name__ == "__main__":
    sys.exit(0 if matches(sys.argv[1], int(sys.argv[2])) else 1)
