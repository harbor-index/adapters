"""Run a pinned native scenario in its separate disposable Docker evaluation container."""
import json
import os
from pathlib import Path
import runpy
import sys

from .sii_history import monitor_bridge


def main():
    if not Path("/.dockerenv").exists() or len(sys.argv) < 3:
        raise SystemExit("Usage (inside native Docker container): native_checked RECEIPT eval_task.py [args]")
    receipt, script = map(Path, sys.argv[1:3])
    if not script.is_absolute() or script.name != "eval_task.py":
        raise SystemExit("Expected absolute path to the pinned native eval_task.py")
    log = receipt.open("x", encoding="utf-8")
    failures = monitor_bridge()
    sys.argv = [str(script), *sys.argv[3:]]
    sys.path.insert(0, str(script.parent))
    os.chdir(script.parent)
    try:
        runpy.run_path(str(script), run_name="__main__")
    finally:
        # Some source runners swallow SII errors, so persist validity independently.
        print(json.dumps({"sii_failure_codes": failures,
                          "provider_failed": any(c in (75, 77) for c in failures)}), file=log)
        log.close()
        if any(c in (75, 77) for c in failures):
            raise SystemExit(75)


if __name__ == "__main__":
    main()
