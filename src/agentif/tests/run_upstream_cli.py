"""Run an upstream code4eval script as `python <script> <args>` would on Linux.

Upstream 1.evaluation_api.py uses a ProcessPoolExecutor whose workers read the module-level
`args` set under `if __name__ == "__main__"`. That relies on the `fork` start method (the Linux
default); macOS defaults to `spawn`, where the workers never see `args`. Forcing `fork` here
changes nothing about what upstream computes.
"""

import multiprocessing
import runpy
import sys
from pathlib import Path

if __name__ == "__main__":
    multiprocessing.set_start_method("fork", force=True)
    script = Path(sys.argv[1]).resolve()
    sys.argv = [str(script), *sys.argv[2:]]
    sys.path.insert(0, str(script.parent))
    runpy.run_path(str(script), run_name="__main__")
