"""Show, from the raw database, why the 8 rows in infeasible.json have no passing plan.

Each check prints a condition every passing plan must meet and what the database offers. Only
necessary conditions are used, so meeting one of them would not make a row solvable, while
failing it proves that the row is not. Rows 2, 111 and 175 are shown with the original
evaluator, on the reference plan with other entries for the attractions between legs.
"No passing plan" means none whose entries name real places: 'Attraction: .' names nothing
and still satisfies the evaluator on rows 2, 111 and 175.

Usage: python oracle/infeasible.py CHECKOUT
"""

import itertools
import json
import math
import re
import sys
from pathlib import Path

import pandas as pd
import solve

from prefertripplan import upstream

COST = "Average Cost"


def structures(cs, row: dict, cities: list[str]):
    """Every sequence of 'Current City' entries from the origin that the evaluator accepts.

    This includes ones the solver does not use: a first day at home, or a leg left out.
    """
    stops = [row["org"], *cities]
    entries = stops + [f"from {a} to {b}" for a in stops for b in stops if a != b]
    for days in itertools.product(entries, repeat=row["days"]):
        if days[0] != row["org"] and not days[0].startswith(f"from {row['org']} "):
            continue
        plan = [{"current_city": d} for d in days]
        if (
            cs.is_reasonable_visiting_city(row, plan)[0]
            and cs.is_valid_visiting_city_number(row, plan)[0]
        ):
            yield days


def floors(official, row: dict, flights: pd.DataFrame):
    """Lowest cost of rows 157 and 165 for each day structure.

    Hotels are resolved as the evaluator does (first row whose name contains the entry, no
    minimum stay when several match). Cuisines and repeated meals are ignored, which only
    lowers the cost.
    """
    cs, people, drive = official.cs, row["people_number"], row["id"] == 157
    limits = json.loads(row["local_constraint"])
    menu, stays = {}, {}
    for city in (row["org"], row["dest"]):
        r = cs.restaurants.data[cs.restaurants.data.City == city]
        wanted = r.Cuisines.str.contains("Street Food|Mexican|Chinese")
        r = r[r[COST] >= 15] if drive else r[wanted & (r["Aggregate Rating"] >= 3)]
        menu[city] = sorted(r[COST])[:3]
        h, stays[city] = cs.accommodation.data, []
        h = h[h.city == city]
        for name in h.NAME.astype(str).str.strip().unique():
            match = h[h.NAME.astype(str).str.contains(re.escape(name))]
            x = match.iloc[0]
            night = x.price * math.ceil(people / x["maximum occupancy"])
            kind = x["room type"]
            if f"No {limits['house rule']}" in str(x.house_rules):
                continue
            if (kind == "Shared room") if drive else (kind != "Entire home/apt"):
                continue
            if drive and night / people < 100:
                continue
            nights = x["minimum nights"] if len(match) == 1 else 0
            stays[city].append((name, night, x["review rate number"], nights))

    for days in structures(cs, row, [row["dest"]]):
        best, base, driven = math.inf, 0, []
        for i, day in enumerate(days):
            if day.startswith("from "):
                a, b = day.removeprefix("from ").split(" to ")
                if drive:  # a taxi leg alone costs more than the budget
                    base += cs.googleDistanceMatrix.run_for_evaluation(a, b)["cost"]
                    driven.append(i)
                else:
                    f = flights[flights.FlightDate == row["date"][i]]
                    f = f[(f.OriginCityName == a) & (f.DestCityName == b)]
                    base += people * f.official_price.min()
            elif len(menu[day]) < 3:
                base = math.inf  # three different meals are required
            else:
                base += people * sum(menu[day])
        ends = [d.split(" to ")[-1] for d in days]
        for booked in (len(days) - 1, len(days)):
            if driven and driven[-1] >= booked:
                continue
            for stay in itertools.product(*(stays[c] for c in ends[:booked])):
                if drive and any(stay[i][2] < 4 for i in driven):
                    continue
                if not drive and sum(s[2] for s in stay) < 4 * booked:
                    continue
                if any(n < s[3] for s, n in cs.count_consecutive_values(list(stay))):
                    continue
                best = min(best, base + sum(s[1] for s in stay))
        yield days, best


def main() -> None:
    checkout = Path(sys.argv[1]).resolve()
    database = checkout / "database"
    rows = {r["id"]: r for r in upstream.load_split("test")}
    package = Path(upstream.__file__).parent
    plans = json.loads((package / "oracle_plans.json").read_text(encoding="utf-8"))
    restaurants = pd.read_csv(database / "restaurants/clean_restaurant_2025.csv")
    attractions = pd.read_csv(database / "attractions/attractions.csv")
    all_hotels = pd.read_csv(database / "accommodations/clean_accommodations_2025.csv")
    dates = {d for i in (2, 111, 157, 165, 175) for d in rows[i]["date"]}
    flights = solve.trip_flights(database, dates)
    official = solve.load_evaluator(checkout, flights)

    print("79: the lunch on every day without a leg must cost exactly 35.")
    for city in ("Philadelphia", "Richmond"):
        costs = restaurants[restaurants.City == city][COST]
        print(f"    {city} restaurants at 35: {(costs == 35).sum()}")

    print("119: the last night, in Louisville, must cost 160-240 per person.")
    h = all_hotels[all_hotels.city == rows[119]["org"]]
    person = h.price * (2 / h["maximum occupancy"]).apply(math.ceil) / 2
    print(f"    hotels in that range: {person.between(160, 240).sum()} of {len(h)}")

    for i in (157, 165):
        print(
            f"{i}: the budget is {rows[i]['budget']}. Cheapest cost per day structure:"
        )
        for days, cost in floors(official, rows[i], flights):
            print(f"    {' | '.join(days)}: {cost}")

    print(
        "188: two days between legs each need a lunch at exactly 30 and an attraction."
    )
    cities = (database / "background/citySet_with_states.txt").read_text().split("\n")
    for line in cities:
        city, state = line.split("\t")
        lunches = (restaurants[restaurants.City == city][COST] == 30).sum()
        if state == "North Carolina" and lunches:
            sights = (attractions.City == city).sum()
            print(f"    {city}: {lunches} such restaurants, {sights} attractions")

    fewest = min(
        sum(" to " not in d and d != rows[188]["org"] for d in days)
        for days in structures(official.cs, rows[188], ["Charlotte", "Raleigh"])
    )
    print(f"    days without a leg in every accepted structure: at least {fewest}")

    between = re.compile(r"(Current City: (?!from).*\n(?:.*\n){2})Attraction: .*")
    for i in (2, 111, 175):
        print(f"{i}: within(1) needs a cheap restaurant as the first stop of each day.")
        variants = {"with attractions": plans[str(i)]}
        for entry in ("-", "."):
            variants[f"with '{entry}'"] = between.sub(
                rf"\1Attraction: {entry}", plans[str(i)]
            )
        for name, plan in variants.items():
            _, detail = solve.score(official, rows[i], plan)
            broken = [k for k, v in detail["commonsense"].items() if not v[0]]
            within = [
                p["passed"]
                for p in detail["preferences"] or []
                if "within" in p["name"]
            ]
            print(f"    {name}: commonsense failures {broken}, within passed {within}")


if __name__ == "__main__":
    main()
