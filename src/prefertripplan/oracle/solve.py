"""Rebuild src/prefertripplan/oracle_plans.json, the reference plans of the test split.

The solver searches the travel database for a real itinerary per task and is guided by the
upstream preference classes. It never reads a reference solution (upstream publishes none), and
the final word is the unmodified upstream eval_score(). Rows it cannot solve keep their best
itinerary and are reported as failing; see infeasible.py for why.

The search is seeded, but it stops on a time limit, so a slower machine can end on a different
valid plan for the hardest rows.

Usage: python oracle/solve.py CHECKOUT [--ids 1 2] [--workers 4] [--seconds 60] [--output FILE]
CHECKOUT is the directory "upstream" that parity/prepare.py creates.
"""

import argparse
import contextlib
import io
import json
import sys
import tempfile
import types
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd
import solver

from prefertripplan import upstream

METRIC = "Final Pass Rate (incl. Preferences)"
context: dict = {}


def trip_flights(database: Path, dates: set[str]) -> pd.DataFrame:
    """Flights on trip dates, with the price upstream charges for each flight number."""
    table = pd.read_csv(database / "flights" / "clean_Flights_2025.csv")
    first = table.drop_duplicates("Flight Number").set_index("Flight Number")["Price"]
    table = table[table.FlightDate.isin(dates)].copy()
    table["official_price"] = table["Flight Number"].map(first)
    return table


def load_evaluator(checkout: Path, flights: pd.DataFrame) -> types.SimpleNamespace:
    """Import the upstream evaluator; gradio and datasets are only used by its CLI."""
    sys.modules["gradio"] = types.SimpleNamespace(Error=Exception)
    sys.modules["datasets"] = types.SimpleNamespace(load_dataset=None)
    for path in (checkout, checkout / "travelplanner-ports", checkout / "evaluation"):
        sys.path.insert(0, str(path))
    with contextlib.redirect_stdout(io.StringIO()):
        from tools.flights import apis

        def share(self, path=None):
            self.path, self.data = path, flights

        apis.Flights.__init__ = share
        import commonsense_constraint
        import convert_plans
        import eval as evaluator
        import evaluate_preferences
    return types.SimpleNamespace(
        cs=commonsense_constraint,
        ep=evaluate_preferences,
        cp=convert_plans,
        ev=evaluator,
    )


def score(official: types.SimpleNamespace, row: dict, plan: str) -> tuple[dict, dict]:
    """The official metrics and per-row detail of one plan."""
    official.ev.load_queries = lambda *_: [row]
    with tempfile.TemporaryDirectory() as tmp:
        plans, details = Path(tmp, "plans.jsonl"), Path(tmp, "details.jsonl")
        days = official.cp.convert_plan_text(plan, day_base=1)
        plans.write_text(json.dumps({"id": row["id"], "plan": days}) + "\n")
        sink = io.StringIO()
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            metrics, _ = official.ev.eval_score(
                "local", "test", plans, detailed_out=details
            )
        return metrics, json.loads(details.read_text())


def start(checkout: Path, flights: pd.DataFrame, seconds: float) -> None:
    context["official"] = load_evaluator(checkout, flights)
    context["world"] = solver.World(context["official"], flights)
    context["seconds"] = seconds


def solve(row: dict) -> tuple[int, str | None, bool]:
    result = solver.solve(context["world"], row, context["seconds"])
    if not result.get("plan"):
        return row["id"], None, False
    metrics, _ = score(context["official"], row, result["plan"])
    return row["id"], result["plan"], metrics[METRIC] == 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--ids", type=int, nargs="+")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--seconds", type=float, default=60, help="time limit per row")
    parser.add_argument("--output", type=Path, default=Path("oracle_plans.json"))
    args = parser.parse_args()

    rows = upstream.load_split("test")
    if args.ids:
        rows = [r for r in rows if r["id"] in args.ids]
    checkout = args.checkout.resolve()
    flights = trip_flights(checkout / "database", {d for r in rows for d in r["date"]})
    plans, failed = {}, []
    with ProcessPoolExecutor(
        args.workers, initializer=start, initargs=(checkout, flights, args.seconds)
    ) as pool:
        for number, plan, passed in pool.map(solve, rows):
            if plan:
                plans[str(number)] = plan
            if not passed:
                failed.append(number)
                print(f"{number}: no passing plan found", flush=True)
    args.output.write_text(json.dumps(plans, ensure_ascii=False, indent=1) + "\n")
    print(f"{len(rows) - len(failed)} of {len(rows)} plans pass the official evaluator")


if __name__ == "__main__":
    main()
