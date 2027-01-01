"""Check the task image: its tools answer like upstream's, and it holds no answers.

Tool answers inside the image are compared with the unmodified upstream db_tools.py running
here on the full flight table. Then the image is searched for anything a planner must not see.

Usage: python tests/environment_check.py --upstream CHECKOUT --image TAG
"""

import argparse
import json
import random
import subprocess
import sys
from pathlib import Path

from prefertripplan import upstream

ASK = """
import json, sys
sys.path.insert(0, "/opt/tripdb")
import tripdb
for line in sys.stdin:
    name, args, kwargs = json.loads(line)
    print(json.dumps(getattr(tripdb.db_tools, name)(*args, **kwargs)))
"""
# Column names that only exist in dataset rows, the verifier's files and typical answer paths.
FORBIDDEN = (
    "preferences_json|preferences_shorthand|local_constraint|solution_information"
)
SEARCH = f"""
ls -d /tests /solution /logs/verifier 2>/dev/null
find / -xdev -name '*ref_info*' -o -xdev -name 'travelplanner_test*' -o -xdev \
    -name 'evaluate_preferences*' -o -xdev -name 'hard_constraint*' -o -xdev \
    -name 'preferences.py' -o -xdev -name '*prefertripplan_test*'
grep -rlE '{FORBIDDEN}' /opt/tripdb /app /usr/local/bin
"""


def questions(rows: list[dict], db_tools) -> list[list]:
    rng = random.Random(0)
    asked = []
    for state, cities in db_tools._get("cities").items():
        asked.append(["get_cities_in_state", [state], {}])
        for city in cities:
            for tool in ("attractions", "restaurants", "accommodations"):
                asked.append([f"search_{tool}", [city], {}])
    for row in rows:
        origin, date = row["org"], row["date"]
        cities = db_tools._get("cities").get(row["dest"]) or [row["dest"]]
        city = rng.choice(cities)
        for a, b, day in ((origin, city, date[0]), (city, origin, date[-1])):
            asked.append(["search_flights", [a, b, day], {}])
            for mode in ("self-driving", "taxi"):
                asked.append(["get_ground_transport", [a, b, mode], {}])
        cheap = {"filters": [{"field": "cost", "op": "<=", "value": 60}]}
        asked.append(["filter_items", ["restaurants"], {"city": city, **cheap}])
        leg = {"origin": origin, "destination": city, "date": date[0]}
        asked.append(["filter_items", ["flights"], {**leg, "sort_by": "price"}])
        asked.append(["aggregate_items", ["flights", "price", "min"], leg])
        asked.append(["get_trip_dates", [date], {}])
    return asked


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--image", required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.upstream.resolve() / "plan-generation" / "agentic"))
    import db_tools

    asked = questions(upstream.load_split("test"), db_tools)
    docker = ["docker", "run", "--rm", "--network", "none"]
    run = subprocess.run(
        [*docker, "-i", args.image, "python3", "-c", ASK],
        input="".join(json.dumps(q) + "\n" for q in asked),
        capture_output=True,
        text=True,
        check=True,
    )
    answers = [json.loads(x) for x in run.stdout.splitlines()]
    different, empty = 0, 0
    for (name, a, kw), answer in zip(asked, answers, strict=True):
        expected = json.loads(json.dumps(getattr(db_tools, name)(*a, **kw)))
        empty += expected in ([], {}, None)
        if expected != answer:
            different += 1
            print("DIFFERENT", name, a, kw)
    print(f"{len(asked)} tool calls compared, {different} differ, {empty} are empty")

    leaks = subprocess.run(
        [*docker, args.image, "bash", "-c", SEARCH],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    print(f"answers or grading files in the image: {leaks or 'none'}")
    sys.exit(bool(different or leaks))


if __name__ == "__main__":
    main()
