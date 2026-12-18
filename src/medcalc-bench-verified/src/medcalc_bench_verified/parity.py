"""Freeze sampled or full task IDs and run the original controller in Docker.

This module has no API side effects without the explicit run-original command.
An approved plan is required; blank approvals/model configuration fail closed.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import random
from pathlib import Path
from urllib.parse import urlsplit
from .source import load_source, REVISION
from .grading import load_scorer, score_answer
from .native_runtime import ChatAPI, run_controller, validate_image


STARTER_SIZE = 50
CALCULATOR_SAMPLE_SIZE = 55
FORMAL_SAMPLING_SEED = 1331887535
PILOT_IDS = ('8', '45', '998', '25', '68')
SAMPLE_SIZE = 110
FULL_TEST_SIZE = 1100


def read_rows(cache):
    src = load_source(Path(cache))
    return list(csv.DictReader(io.StringIO(src["datasets/test_data.csv"].read_text()))), src


def select_ids(rows, per_calculator=2):
    groups = {}
    for row in rows:
        groups.setdefault(row["Calculator ID"], []).append(row)
    selected = []
    for group in groups.values():
        if len(group) < per_calculator:
            raise ValueError("Too few cases in stratum")
        ranked = sorted(group, key=lambda r: hashlib.sha256(("medcalc-parity-v1:"+r["Row Number"]).encode()).hexdigest())
        selected.extend(r["Row Number"] for r in ranked[:per_calculator])
    return sorted(selected, key=int)


def select_starter_ids(rows, pilot_ids):
    lookup = {row["Row Number"]: row for row in rows}
    representatives = {
        lookup[row_id]["Calculator ID"]: row_id for row_id in select_ids(rows, per_calculator=1)
    }
    for row_id in pilot_ids:
        representatives[lookup[row_id]["Calculator ID"]] = row_id

    ranked = sorted(representatives.values(), key=lambda row_id: hashlib.sha256(
        ("medcalc-starter-v1:" + lookup[row_id]["Calculator ID"]).encode()
    ).hexdigest())
    selected = set(pilot_ids)
    categories = {lookup[row_id]["Category"] for row_id in selected}
    for row_id in ranked:
        category = lookup[row_id]["Category"]
        if category not in categories:
            selected.add(row_id)
            categories.add(category)
    remaining = [row_id for row_id in ranked if row_id not in selected]
    if len(selected) + len(remaining) < STARTER_SIZE or len(selected) > STARTER_SIZE:
        raise ValueError("Cannot assemble the starter sample")
    selected.update(remaining[:STARTER_SIZE - len(selected)])
    return sorted(selected, key=int)


def sample_calculator_ids(rows, seed):
    groups = {}
    for row in rows:
        groups.setdefault(row["Calculator ID"], []).append(row["Row Number"])
    if len(groups) != CALCULATOR_SAMPLE_SIZE or any(len(ids) != 20 for ids in groups.values()):
        raise ValueError("Expected 55 calculator groups of 20 cases each")
    rng = random.Random(seed)
    return [rng.choice(sorted(groups[calculator], key=int)) for calculator in sorted(groups, key=int)]


def validate_plan(plan):
    for name in ["approved_by", "approval_reference", "model", "base_url", "image"]:
        if not isinstance(plan.get(name), str) or not plan[name].strip() or "<" in plan[name]:
            raise ValueError(f"Missing approved plan field: {name}")
    if plan.get("source_revision") != REVISION or plan.get("runs_per_side") != 3:
        raise ValueError("Wrong source revision or run count")
    base = urlsplit(plan["base_url"])
    if base.scheme != "https" or not base.hostname or base.username or base.password or base.query or base.fragment:
        raise ValueError("Use the agreed HTTPS API base without credentials, query or fragment")
    validate_image(plan["image"])
    pilot = plan.get("pilot_ids", [])
    ids = plan.get("task_ids", [])
    if len(ids) not in (STARTER_SIZE, CALCULATOR_SAMPLE_SIZE, SAMPLE_SIZE, FULL_TEST_SIZE) or len(set(ids)) != len(ids):
        raise ValueError("Expected 50, 55, 110 or 1,100 unique frozen test cases")
    if len(pilot) != 5 or len(set(pilot)) != 5:
        raise ValueError("Expected five distinct pilot IDs")
    if len(ids) == CALCULATOR_SAMPLE_SIZE:
        if type(plan.get("sampling_seed")) is not int:
            raise ValueError("Expected an integer sampling seed for the 55-case sample")
    elif not set(pilot) <= set(ids):
        raise ValueError("Pilot IDs must be included in this sample")


def validate_plan_rows(plan, rows):
    known_ids = {row["Row Number"] for row in rows}
    ids = set(plan["task_ids"])
    if (ids | set(plan["pilot_ids"])) - known_ids:
        raise ValueError("Plan references unknown upstream rows")
    if len(ids) == CALCULATOR_SAMPLE_SIZE and plan["task_ids"] != sample_calculator_ids(rows, plan["sampling_seed"]):
        raise ValueError("The 55-case plan does not match its recorded random draw")
    if len(ids) == FULL_TEST_SIZE and ids != known_ids:
        raise ValueError("Full test plan must contain every pinned upstream row")


def run_original(plan, rows, sources, output, run_index, pilot=False):
    validate_plan(plan)
    validate_plan_rows(plan, rows)
    if not os.environ.get("OPENAI_API_KEY"):
        raise ValueError("OPENAI_API_KEY is required")
    output.mkdir(parents=True, exist_ok=False)
    ids = plan["pilot_ids"] if pilot else plan["task_ids"]
    lookup = {r["Row Number"]: r for r in rows}
    source = sources["evaluation/generate_code_prompt.py"].read_text()
    scorer = load_scorer(sources["evaluation/evaluate.py"].read_text())
    records = []
    for row_id in ids:
        row = lookup[row_id]
        case = output / f"case-{row_id}"
        case.mkdir()
        request = {"question": row["Question"], "patient_note": row["Patient Note"]}
        api = ChatAPI(plan["model"], plan["base_url"], os.environ["OPENAI_API_KEY"])
        trace = run_controller(source, request, plan["model"], api, plan["image"])
        (case / "native-trace.json").write_text(json.dumps(trace, indent=2))
        answer = trace["answer"]
        reward = score_answer(answer.strip(), row, scorer) if len(answer.encode()) <= 128 else 0
        records.append({"row_id": row_id, "reward": reward})
        (case / "score.json").write_text(json.dumps(records[-1]))
    (output/"result.json").write_text(json.dumps({"side":"original", "run_index":run_index, "cases":records,
       "score":sum(r["reward"] for r in records)/len(records), "source_revision":REVISION}, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["prepare", "run-original"])
    parser.add_argument("--cache-dir", type=Path, default=Path.home()/".cache"/"harbor-medcalc")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--run-index", type=int, choices=[1,2,3], default=1)
    parser.add_argument("--pilot", action="store_true")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--full-test", action="store_true", help="Freeze all 1,100 cases in prepare mode")
    selection.add_argument("--starter-50", action="store_true", help="Freeze a 50-case starter sample")
    selection.add_argument("--calculator-55", action="store_true", help="Draw one case per calculator")
    parser.add_argument("--sampling-seed", type=int, help="Recorded seed for --calculator-55")
    args = parser.parse_args()
    if (args.full_test or args.starter_50 or args.calculator_55) and args.command != "prepare":
        parser.error("Case selection flags are only available with prepare")
    if args.calculator_55 != (args.sampling_seed is not None):
        parser.error("--calculator-55 and --sampling-seed must be used together")
    rows, sources = read_rows(args.cache_dir)
    if args.command == "prepare":
        lookup = {row["Row Number"]: row for row in rows}
        if args.calculator_55:
            ids = sample_calculator_ids(rows, args.sampling_seed)
            pilot = list(PILOT_IDS)
        else:
            ids = select_ids(rows)
            # Preserve the exploratory pilot selection for existing plans.
            pilot = [next(i for i in ids if lookup[i]["Output Type"] == kind)
                     for kind in ("decimal", "integer", "date")]
            for i in ids:
                if len(pilot) == 5:
                    break
                if lookup[i]["Calculator ID"] not in {lookup[j]["Calculator ID"] for j in pilot}:
                    pilot.append(i)
        if args.full_test:
            ids = sorted(lookup, key=int)
            if len(rows) != FULL_TEST_SIZE or len(ids) != FULL_TEST_SIZE:
                raise ValueError("Expected 1,100 distinct pinned test rows")
        elif args.starter_50:
            ids = select_starter_ids(rows, pilot)
        plan = {"source_revision":REVISION,"model":"", "base_url":"", "image":"",
                "approved_by":"", "approval_reference":"", "runs_per_side":3,
                "agent":"medcalc-native@"+REVISION+"+bridge-0.2", "task_ids":ids, "pilot_ids":pilot,
                "status":"proposal; no model calls executed",
                "api_calls_upper_bound": (3 * 2 * len(ids) + 2 * len(pilot)) * 20}
        if args.calculator_55:
            plan["sampling_seed"] = args.sampling_seed
        with args.output.open("x") as handle:
            json.dump(plan, handle, indent=2)
    else:
        if args.plan is None:
            parser.error("--plan is required")
        run_original(json.loads(args.plan.read_text()), rows, sources, args.output, args.run_index, args.pilot)


if __name__ == "__main__":
    main()
