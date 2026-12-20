"""Grade one AgenticDataBench task the way upstream does.

Mirrors testbed/evaluate.py and testbed/da_agent/evaluators/evaluation.py
(AgenticDataBench @ 7587cd6, v1.2.1): every eval_func string from the task
config is run with its gold and output file names replaced by full paths, each
check scores 0.0-1.0, and the task score is their mean. A check that raises
scores 0 and the other checks still run; on a timeout the checks not yet run
score 0. A score that is a bool or not a finite number counts as 0. The whole
task has upstream's default 120 s evaluation timeout. Upstream's trajectory
bookkeeping is left out: it does not affect the score.

Runs in its own container (task.toml: environment_mode = "separate"). Reads the
agent's files from /workspace, where the artifacts copied out of the agent's
container are placed (upstream reads them from the mounted work dir by base
name), and the gold files from /tests/gold. Writes the score to
/logs/verifier/reward.txt and the per-check details to /logs/verifier/details.json.
"""

import json
import logging
import math
import re
import sys
import traceback
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))

from da_utils import timeout  # noqa: E402
from metrics import *  # noqa: E402,F401,F403  (eval_func strings call these by name)

WORK_DIR = Path("/workspace")
GOLD_DIR = TESTS_DIR / "gold"
LOG_DIR = Path("/logs/verifier")
EVAL_TIMEOUT_SEC = 120  # testbed/evaluate.py --timeout_seconds default


def as_list(value):
    return value if isinstance(value, list) else [value]


def bind_paths(func: str, names: dict[str, str]) -> str:
    """Replace each quoted file name in an eval_func string with its full path."""
    for name, path in names.items():
        pattern = rf"(['\"]){re.escape(name)}\1"
        if len(re.findall(pattern, func)) > 1:
            raise ValueError(f"Found multiple matches for {name}")
        func = re.sub(pattern, lambda m, p=path: m.group(1) + p + m.group(1), func)
    return func


def main() -> None:
    config = json.loads((TESTS_DIR / "task_config.json").read_text(encoding="utf-8"))
    gold = {n: (GOLD_DIR / Path(n).name).as_posix() for n in as_list(config["gold_file_name"])}
    output = {n: (WORK_DIR / Path(n).name).as_posix() for n in as_list(config["output_file_name"])}
    funcs = []
    for func in as_list(config["eval_func"]):
        funcs.append(bind_paths(bind_paths(func, gold), output))
    if not funcs:
        # Upstream scores such a task 0; every task here has a check, so a config without
        # one is a generation bug, and the trial should error rather than score 0.
        raise ValueError(f"task {config['id']} has no eval_func")

    scores, info = [], []
    try:
        with timeout(EVAL_TIMEOUT_SEC, "Action execution time exceeded!"):
            for func in funcs:
                try:
                    result = eval(func)
                except TimeoutError:
                    raise
                except FileNotFoundError as e:
                    logging.error(f"File not found! Error: {e}")
                    scores.append(0.0)
                    info.append({"score": 0.0, "errors": [f"File not found: {e}"]})
                    continue
                except Exception as e:
                    # One failing check scores 0; the task's other checks still run.
                    logging.error(f"Error in task {config['id']} check {func}: {e}")
                    traceback.print_exc()
                    scores.append(0.0)
                    info.append({"score": 0.0, "errors": [str(e)]})
                    continue
                if isinstance(result, dict):
                    scores.append(result.get("score", 0.0))
                    info.append(result)
                else:
                    scores.append(result)
                    info.append({"score": result})
    except Exception as e:  # TimeoutError included
        # The checks that did not get to run score 0, so the mean keeps its denominator.
        logging.error(f"Error in task {config['id']}: {e}")
        traceback.print_exc()
        remaining = max(1, len(funcs) - len(scores))
        scores.extend([0.0] * remaining)
        info.append({"score": 0.0, "errors": [str(e)]})

    scores = [
        float(s) if isinstance(s, (int, float)) and not isinstance(s, bool) and math.isfinite(s) else 0.0
        for s in scores
    ]
    total = sum(scores) / len(scores) if scores else 0.0

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    details = {"id": config["id"], "total_score": total, "scores": scores, "info": info}
    (LOG_DIR / "details.json").write_text(json.dumps(details, indent=2, default=str))
    (LOG_DIR / "reward.txt").write_text(f"{total}\n")
    print(f"{config['id']}: score {total:.4f} from checks {[round(float(s), 4) for s in scores]}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
