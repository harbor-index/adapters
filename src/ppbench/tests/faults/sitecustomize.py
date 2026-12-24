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
            attempt = int(marker.read_text()) + 1 if marker.exists() else 1
            marker.write_text(str(attempt))
            failures = {
                "pipe_once": 1,
                "pipe_twice": 2,
                "pipe_thrice": 3,
                "pipe_always": 4,
            }
            if attempt <= failures.get(fault, 0):
                raise BrokenPipeError("injected during extract_result")
            if fault == "stall" and attempt == 1:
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
