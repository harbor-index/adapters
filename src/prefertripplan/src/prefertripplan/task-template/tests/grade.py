"""Score /app/travel_plan.txt with the unmodified upstream PreferTripPlan evaluator.

Reward is the benchmark's per-task "Final Pass Rate (incl. Preferences)": 1 when every
commonsense constraint, every hard constraint and every stated preference passes, else 0.

Only the plan can earn a 0. If the verifier itself fails (a file cannot be read or written, or
memory runs out), it exits with an error and writes no reward, so the failure is not scored.
"""

import csv
import gzip
import io
import json
import re
import signal
import sys
import traceback
import types
from pathlib import Path

import pandas as pd

TESTS = Path(__file__).resolve().parent
UPSTREAM = TESTS / "upstream"
DATABASE = Path("/opt/tripdb/database")
PLAN = Path("/app/travel_plan.txt")
LOGS = Path("/logs/verifier")
METRIC = "Final Pass Rate (incl. Preferences)"
MAX_PLAN_BYTES = 200_000
TIME_LIMIT_SEC = 200  # below the verifier timeout, so a pathological plan scores 0


def read_plan(path: Path) -> tuple[str, str | None]:
    """Return (text, problem). A missing or unusable file is an undelivered plan."""
    if path.is_symlink() or not path.is_file():
        return "", "no regular file at /app/travel_plan.txt"
    if path.stat().st_size > MAX_PLAN_BYTES:
        return "", f"plan file is larger than {MAX_PLAN_BYTES} bytes"
    return path.read_text(encoding="utf-8", errors="replace"), None


def flights_named_in(text: str) -> pd.DataFrame:
    """Rows of the flight table whose number occurs in the plan.

    The evaluator only ever looks flights up by number, so this subset answers every lookup
    exactly as the 4.5M-row table does, without loading that table three times.
    """
    wanted = {n.encode() for n in re.findall(r"[A-Za-z0-9]+", text)}
    path = DATABASE / "flights" / "clean_Flights_2025.csv.gz"
    with gzip.open(path) as raw, io.BufferedReader(raw, 1 << 20) as f:
        header = next(f)
        rows = [line for line in f if line.split(b",", 1)[0] in wanted]
    columns = next(csv.reader([header.decode()]))
    if not rows:
        return pd.DataFrame(columns=columns)
    return pd.read_csv(io.BytesIO(header + b"".join(rows)))


def load_evaluator(flights: pd.DataFrame):
    """Import upstream eval.py. Its two unused heavy imports are replaced by empty stubs."""
    sys.modules["gradio"] = types.SimpleNamespace(Error=Exception)
    sys.modules["datasets"] = types.SimpleNamespace(load_dataset=None)
    if not (UPSTREAM / "database").exists():
        (UPSTREAM / "database").symlink_to(DATABASE)
    for path in (UPSTREAM, UPSTREAM / "travelplanner-ports", UPSTREAM / "evaluation"):
        sys.path.insert(0, str(path))
    from tools.flights import apis

    def use_subset(self, path=None):
        self.path, self.data = path, flights

    apis.Flights.__init__ = use_subset
    import convert_plans
    import eval as evaluator

    return evaluator, convert_plans


class PlanTimeout(Exception):
    """The plan took too long to evaluate. Not an OSError, unlike the built-in TimeoutError."""


def on_timeout(signum, frame):
    raise PlanTimeout(f"evaluation took longer than {TIME_LIMIT_SEC} s")


def main() -> None:
    reward_file = LOGS / "reward.txt"
    reward_file.unlink(missing_ok=True)
    row = json.loads((TESTS / "row.json").read_text(encoding="utf-8"))
    text, problem = read_plan(PLAN)
    # A failure up to here is an infrastructure error: exit without a reward.
    evaluator, convert_plans = load_evaluator(flights_named_in(text))
    evaluator.load_queries = lambda *_: [row]

    report = {"reward": 0, "problem": problem}
    signal.signal(signal.SIGALRM, on_timeout)
    signal.alarm(TIME_LIMIT_SEC)
    try:
        days = convert_plans.convert_plan_text(text, day_base=1)
        plans, details = LOGS / "plan.jsonl", LOGS / "details.jsonl"
        plans.write_text(
            json.dumps({"id": row["id"], "plan": days}) + "\n", encoding="utf-8"
        )
        metrics, _ = evaluator.eval_score("local", "test", plans, detailed_out=details)
        report.update(
            reward=int(metrics[METRIC] == 1),
            metrics=metrics,
            detail=json.loads(details.read_text()),
        )
    except (OSError, MemoryError):
        raise  # the verifier's own failure says nothing about the plan
    except Exception:  # noqa: BLE001 - any other upstream crash means the plan cannot pass
        # The evaluator itself choked on a malformed plan; that plan cannot pass.
        report["problem"] = traceback.format_exc()
    finally:
        signal.alarm(0)
    (LOGS / "report.json").write_text(
        json.dumps(report, indent=2, default=str), encoding="utf-8"
    )
    # Last, so a reward exists only when everything before it worked.
    reward_file.write_text(f"{report['reward']}\n")
    print(f"reward: {report['reward']}", report["problem"] or "")


if __name__ == "__main__":
    main()
