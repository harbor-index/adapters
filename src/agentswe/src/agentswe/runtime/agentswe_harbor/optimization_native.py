from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from .optimization_native_engine import SOCKET

START_SEC = 60


def main() -> None:
    """optimization_native <log directory> <command...>: the container's command, once the Engine API endpoint that
    upstream's OSWorld runtime reaches through DOCKER_HOST (optimization_native_engine.py) is up."""
    log_dir, command = Path(sys.argv[1]), sys.argv[2:]
    log_dir.mkdir(parents=True, exist_ok=True)
    with (log_dir / "engine.log").open("ab") as log:
        subprocess.Popen([sys.executable, "-m", "agentswe_harbor.optimization_native_engine"], stdout=log,
                         stderr=subprocess.STDOUT, start_new_session=True)
    deadline = time.monotonic() + START_SEC
    while not SOCKET.exists():
        if time.monotonic() > deadline:
            raise RuntimeError(f"the Engine API endpoint did not start; see {log_dir / 'engine.log'}")
        time.sleep(0.2)
    os.execvp(command[0], command)


if __name__ == "__main__":
    main()
