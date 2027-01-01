"""Compare the Harbor verifier with the original evaluator on the same plans.

The original side runs in this process against the full upstream checkout and the complete
flight table. The Harbor side runs each task's own tests/test.sh inside the task image with
no network. Every field of the per-row output is compared, not only the reward.

Usage: python tests/differential.py --upstream CHECKOUT --tasks DIR --image TAG [--ids 1 2 3]
CHECKOUT is the pinned upstream repository with database.zip unpacked in ./database, and the
interpreter needs numpy 1.26.4, pandas 2.2.3, requests and tqdm.
"""

import argparse
import contextlib
import csv
import functools
import io
import json
import random
import re
import subprocess
import sys
import tempfile
import types
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

METRIC = "Final Pass Rate (incl. Preferences)"


def sub(pattern: str, new: str, plan: str, count: int = 1) -> str:
    out = re.sub(pattern, new, plan, count=count, flags=re.MULTILINE)
    assert out != plan, f"mutation {pattern!r} changed nothing"
    return out


def mutations(plan: str) -> dict[str, str | bytes | None]:
    """The reference plan and broken variants of it. None means no file at all."""
    first, *_ = re.findall(r"^Current City: from (.+) to (.+)$", plan, re.MULTILINE)
    origin, city = first
    days = plan.strip().split("\n\n")
    lunches = re.findall(r"^Lunch: (?!-)(.+)$", plan, re.MULTILINE)
    return {
        "reference": plan,
        "json envelope": json.dumps({"travel_plan": plan}),
        "missing file": None,
        "empty file": "",
        "invalid json": '{"travel_plan": ',
        "prose only": "I could not find a plan.",
        "invalid utf-8": b"\xff\xfe\x00Day 1:\n\x80",
        "wrong city": plan.replace(city, "Nome"),
        "unknown city": plan.replace(city, "Atlantis"),
        "wrong origin": plan.replace(origin, "Nome"),
        "fabricated flight": sub(
            r"^Transportation: (?!-).*",
            f"Transportation: Flight Number: F9999999, from {origin} to {city}, "
            "Departure Time: 08:00, Arrival Time: 10:00",
            plan,
        ),
        "fabricated hotel": sub(
            r"^Accommodation: (?!-).*", f"Accommodation: The Grand Mirage, {city}", plan
        ),
        "fabricated restaurant": sub(
            r"^Lunch: (?!-).*", f"Lunch: Chez Nobody, {city}", plan
        ),
        "fabricated attraction": sub(
            r"^Attraction: (?!-).*", f"Attraction: Moon Palace, {city};", plan
        ),
        "missing day": "\n\n".join(days[:-1]) + "\n",
        "extra day": plan
        + "\n"
        + days[-1].replace(f"Day {len(days)}", f"Day {len(days) + 1}"),
        "missing accommodation": sub(
            r"^Accommodation: (?!-).*\n", "", plan + "\n", count=1
        ),
        "no transportation line": sub(r"^Transportation: .*\n", "", plan),
        "no attractions": sub(r"^Attraction: .*", "Attraction: -", plan, count=0),
        "repeated restaurant": sub(r"^Dinner: (?!-).*", f"Dinner: {lunches[0]}", plan),
        "shuffled labels": plan.replace("Lunch:", "Tmp:")
        .replace("Dinner:", "Lunch:")
        .replace("Tmp:", "Dinner:"),
    }


def swaps(plan: str, database: Path, seed: int, n: int) -> dict[str, str]:
    """Replace real entities with other real ones, which breaks budgets, rules and preferences."""
    rng = random.Random(seed)
    tables = {
        "Accommodation": (
            "accommodations/clean_accommodations_2025.csv",
            "NAME",
            "city",
        ),
        "Lunch": ("restaurants/clean_restaurant_2025.csv", "Name", "City"),
        "Dinner": ("restaurants/clean_restaurant_2025.csv", "Name", "City"),
        "Attraction": ("attractions/attractions.csv", "Name", "City"),
    }
    pools: dict[tuple, list[dict]] = {}
    for field, (path, name, city) in tables.items():
        for r in read_table(database / path):
            pools.setdefault((field, r[city]), []).append({**r, "_name": r[name]})
    out = {}
    for k in range(n):
        field = "costliest hotel" if k == 0 else rng.choice([*tables, "all hotels"])
        key = "Accommodation" if "hotel" in field else field
        chosen: dict[str, str] = {}

        def replace(m, field=field, key=key, chosen=chosen):
            city = m[2].rsplit(", ", 1)[-1].rstrip(";")
            pool = pools.get((key, city))
            if not pool:
                return m[0]
            if field == "costliest hotel":
                chosen[city] = max(pool, key=lambda r: float(r["price"] or 0))["_name"]
            elif city not in chosen or "hotel" not in field:
                chosen[city] = rng.choice(pool)["_name"]
            end = ";" if key == "Attraction" else ""
            return f"{m[1]}{chosen[city]}, {city}{end}"

        out[f"swap {k}: {field}"] = re.sub(
            rf"^({key}: )(?!-)(.+)$", replace, plan, flags=re.MULTILINE
        )
    return out


@functools.cache
def read_table(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def failures(result: dict) -> list[str]:
    """Names of the checks the original evaluator marked as failed."""
    if "crash" in result:
        return ["crash"]
    detail, out = result["detail"], []
    for group in ("commonsense", "hard"):
        for name, value in (detail.get(group) or {}).items():
            if value and value[0] is False:
                out.append(f"{group}:{name}")
    for p in detail.get("preferences") or []:
        if not p["passed"]:
            out.append(f"preference:{p['paradigm']}")
    return out or (["undelivered"] if not detail.get("commonsense") else [])


def original(upstream: Path):
    """Import the untouched evaluator. gradio/datasets are only needed by its CLI paths."""
    sys.modules["gradio"] = types.SimpleNamespace(Error=Exception)
    sys.modules["datasets"] = types.SimpleNamespace(load_dataset=None)
    for path in (upstream, upstream / "travelplanner-ports", upstream / "evaluation"):
        sys.path.insert(0, str(path))
    with contextlib.redirect_stdout(io.StringIO()):
        from tools.flights import apis

        # The evaluator builds the 2 GB flight table three times; load it once and share it.
        table = apis.Flights()

        def share(self, path=None):
            self.path, self.data = path, table.data

        apis.Flights.__init__ = share
        import convert_plans
        import eval as evaluator

    # Building the lookup tables takes seconds and does not depend on the plan.
    database = evaluator._PrefDB()
    evaluator._PrefDB = lambda *a, **k: database

    def score(row: dict, plan: str | bytes | None) -> dict:
        if isinstance(plan, bytes):
            plan = plan.decode("utf-8", errors="replace")
        evaluator.load_queries = lambda *_: [row]
        with tempfile.TemporaryDirectory() as tmp:
            plans, details = Path(tmp, "p.jsonl"), Path(tmp, "d.jsonl")
            sink = io.StringIO()
            try:
                days = convert_plans.convert_plan_text(plan or "", day_base=1)
                plans.write_text(json.dumps({"id": row["id"], "plan": days}) + "\n")
                with (
                    contextlib.redirect_stdout(sink),
                    contextlib.redirect_stderr(sink),
                ):
                    metrics, _ = evaluator.eval_score(
                        "local", "test", plans, detailed_out=details
                    )
            except Exception as error:  # noqa: BLE001 - crashes are compared too
                return {"crash": type(error).__name__}
            return {"metrics": metrics, "detail": json.loads(details.read_text())}

    return score


HARBOR_SIDE = r"""
import json, pathlib, shutil, subprocess
plan, logs = pathlib.Path("/app/travel_plan.txt"), pathlib.Path("/logs/verifier")
shutil.copytree("/task/tests", "/tests")
out = {}
for case in sorted(pathlib.Path("/cases").iterdir()):
    shutil.rmtree(logs, ignore_errors=True)
    plan.unlink(missing_ok=True)
    if case.suffix == ".txt":
        shutil.copy(case, plan)
    run = subprocess.run(["bash", "/tests/test.sh"], capture_output=True, text=True)
    reward = logs / "reward.txt"
    out[case.stem] = {
        "exit": run.returncode,
        "reward": reward.read_text().strip() if reward.exists() else None,
        "report": json.loads((logs / "report.json").read_text()) if reward.exists() else run.stderr[-500:],
    }
print(json.dumps(out))
"""


def harbor(image: str, task: Path, cases: dict) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        for i, plan in enumerate(cases.values()):
            if plan is None:
                Path(tmp, f"{i:02d}.absent").touch()
            else:
                data = plan if isinstance(plan, bytes) else plan.encode()
                Path(tmp, f"{i:02d}.txt").write_bytes(data)
        run = subprocess.run(
            ["docker", "run", "--rm", "--network", "none", "--cpus", "1"]
            + [
                "--memory",
                "2g",
                "-v",
                f"{task.resolve()}:/task:ro",
                "-v",
                f"{tmp}:/cases:ro",
            ]
            + [image, "python3", "-c", HARBOR_SIDE],
            capture_output=True,
            text=True,
            check=True,
        )
    results = json.loads(run.stdout)
    return {name: results[f"{i:02d}"] for i, name in enumerate(cases)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--ids", type=int, nargs="+", default=[1, 76, 151])
    parser.add_argument(
        "--swaps",
        type=int,
        help="compare the reference plan and this many random entity swaps per task "
        "instead of the hand-written broken plans",
    )
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    score = original(args.upstream.resolve())
    jobs = {}
    for i in args.ids:
        task = args.tasks / f"prefertripplan-{i:03d}"
        plan = (task / "solution" / "travel_plan.txt").read_text(encoding="utf-8")
        if args.swaps is None:
            cases = mutations(plan)
        else:
            database = args.upstream.resolve() / "database"
            cases = {"reference": plan, **swaps(plan, database, i, args.swaps)}
        jobs[i] = (task, cases)
    with ThreadPoolExecutor(args.workers) as pool:
        ours = dict(
            zip(jobs, pool.map(lambda j: harbor(args.image, *j), jobs.values()))
        )

    lines, differences, failed = [], 0, Counter()
    for i, (task, cases) in jobs.items():
        row = json.loads((task / "tests" / "row.json").read_text(encoding="utf-8"))
        for name, plan in cases.items():
            want, got = score(row, plan), ours[i][name]
            report = got["report"]
            broken = failures(want)
            failed.update(broken)
            if "crash" in want:
                expected = "0"
                same = got["reward"] == "0" and want["crash"] in str(report["problem"])
            else:
                want = json.loads(json.dumps(want, default=str))
                expected = str(int(want["metrics"][METRIC] == 1))
                same = got["reward"] == expected and all(
                    want[k] == report.get(k) for k in ("metrics", "detail")
                )
            differences += not same
            line = {
                "id": i,
                "case": name,
                "original": expected,
                "harbor": got["reward"],
                "identical": same,
                "failed": broken,
            }
            lines.append(line)
            if args.swaps is None or not same:
                print(line)
    print("checks failed by the original evaluator:", dict(failed.most_common()))
    passing = sum(x["original"] == "1" for x in lines)
    print(f"reward 1 on {passing}, reward 0 on {len(lines) - passing}")
    print(f"{len(lines)} plans compared, {differences} differ")
    if args.output:
        args.output.write_text("".join(json.dumps(x) + "\n" for x in lines))
    sys.exit(bool(differences))


if __name__ == "__main__":
    main()
