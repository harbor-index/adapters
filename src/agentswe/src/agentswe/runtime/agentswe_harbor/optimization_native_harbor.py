from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from . import optimization_harbor

# Harbor 0.20.0 with upstream's site patch profile, installed in the TerminalBench images (optimization_tbench.py).
SITE_HARBOR = "/opt/agentswe-harbor-site/bin/harbor"


def native(argv: list[str]) -> bool:
    """A command of upstream's TerminalBench controller (`harbor task migrate`, and `harbor run` of a nested job
    with its own agent) rather than one of adapter.py's per-case jobs, whose agent is Harbor's oracle."""
    if argv[:1] == ["task"]:
        return True
    if argv[:2] != ["run", "--config"]:
        return False
    config = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
    return any("import_path" in agent for agent in config["agents"])


def main() -> int:
    argv = sys.argv[1:]
    if native(argv):
        os.execv(SITE_HARBOR, [SITE_HARBOR, *argv])
    return optimization_harbor.main()


if __name__ == "__main__":
    raise SystemExit(main())
