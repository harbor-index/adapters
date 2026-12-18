"""Faults for the verifier integration tests, loaded only via their PYTHONPATH."""

import os
import signal
import sys
import threading
from pathlib import Path


def inject(fault):
    from javascript import connection
    from ppbench import Puzzle

    original = Puzzle.from_url
    loads = 0

    def from_url(cls, *args, **kwargs):
        nonlocal loads
        loads += 1
        if loads == 1 and fault == "replace":
            # Only change the independent replay. Upstream still scores the
            # golden moves on its own puzzle and sees no blocked commands.
            puzzle = original(*args, **kwargs)
            puzzle.send_move = lambda move: Puzzle.send_move(puzzle, "newboard,1,1")
            return puzzle
        if loads == 2:
            marker = Path("/tmp/fault-injected")
            if fault == "pipe_always" or not marker.exists():
                marker.touch()
                if fault in ("pipe_once", "pipe_always"):
                    raise BrokenPipeError("injected during extract_result")
                if fault == "stall":
                    puzzle = original(*args, **kwargs)
                    node = connection.proc.pid
                    os.kill(node, signal.SIGSTOP)
                    threading.Timer(15, os.kill, (node, signal.SIGCONT)).start()
                    return puzzle
        return original(*args, **kwargs)

    Puzzle.from_url = classmethod(from_url)


# Only the worker loads the bridge. Leave the supervisor process alone.
if len(sys.argv) == 2 and sys.argv[0] == "/tests/verify.py":
    inject(os.environ["PPBENCH_TEST_FAULT"])
