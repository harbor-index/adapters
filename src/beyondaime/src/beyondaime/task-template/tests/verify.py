"""Compare one decimal integer with the released answer."""

import errno
import os
import stat
import sys
from pathlib import Path


def matches(path: str, expected: int) -> bool:
    # Reject links and special files without blocking on a pipe or reading a device.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as submission:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return False
            data = submission.read(4097)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ELOOP, errno.EISDIR, errno.ENXIO):
            return False
        raise
    value = data.strip()
    return (
        len(data) <= 4096
        and value.isdigit()
        and value.lstrip(b"0") == str(expected).encode()
    )


if __name__ == "__main__":
    passed = matches(sys.argv[1], int(sys.argv[2]))
    # Harbor treats a missing reward as a verifier error. Never write one on failure to grade.
    Path(sys.argv[3]).write_text("1\n" if passed else "0\n")
    sys.exit(0 if passed else 1)
