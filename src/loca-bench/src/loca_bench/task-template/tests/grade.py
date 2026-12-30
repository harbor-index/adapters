"""Grade the collected task state with LOCA-bench's own `step("claim_done")`.

The grading rules are upstream's, except for the fixes in patches/.
"""

import importlib
import json
import os
import sys
from pathlib import Path

REPO = os.environ.get("LOCA_REPO", "/opt/loca-bench")
TASK_DIR = os.environ.get("LOCA_TASK_DIR", "/loca/task")
REWARD = Path(os.environ.get("LOCA_REWARD_FILE", "/logs/verifier/reward.txt"))


def main() -> int:
    config = json.loads(Path(__file__).with_name("task_config.json").read_text())
    if not (Path(TASK_DIR) / "local_db").is_dir():
        raise SystemExit(f"Task state was not collected: {TASK_DIR}")
    # Some upstream graders start a subprocess, so set PYTHONPATH as well.
    os.environ["PYTHONPATH"] = REPO
    sys.path.insert(0, REPO)
    module_name, cls_name = config["env_class"].rsplit(".", 1)
    env_class = getattr(importlib.import_module(module_name), cls_name)
    module = sys.modules[env_class.__module__]
    # Some graders import siblings (e.g. `helper`) through a path entry that upstream's
    # generation step adds earlier in the same process.
    sys.path.append(str(Path(module.__file__).parent))

    # The upstream constructor wipes the task directory and regenerates it. Keep only
    # the attribute setup, so step() grades the state the agent left behind.
    if not hasattr(module, "nfs_safe_rmtree"):
        raise SystemExit("LOCA-bench changed how it resets the task directory")
    module.nfs_safe_rmtree = lambda *_, **__: None
    grader = type(cls_name, (env_class,), {"reset": lambda self, seed=None: ("", {})})
    env = grader(task_dir=TASK_DIR, **config["env_params"])

    _, reward, _, _, info = env.step("claim_done")
    print(json.dumps({"reward": reward, "info": info}, default=str)[:20000])
    REWARD.write_text(f"{float(reward)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
