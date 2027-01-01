#!/usr/local/bin/python3
"""Command-line front end for the upstream PreferTripPlan database tools.

Tool names, arguments, results and rendering are those of the upstream agentic planner
(db_tools.py and schemas.py, unmodified). Only the flight table is swapped for an indexed
copy, because loading the CSV would cost every call about ten seconds and 2 GB.
"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _paths
import db_tools
import schemas


def search_flights(origin: str, destination: str, date: str) -> list[dict]:
    path = _paths.DB_DIR / "flights" / "flights.sqlite"
    with sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True) as db:
        rows = db.execute(
            "SELECT number, price, dep, arr, elapsed, distance FROM flight"
            " WHERE o = (SELECT id FROM city WHERE name = ?)"
            " AND d = (SELECT id FROM city WHERE name = ?) AND date = ? ORDER BY seq",
            (origin, destination, date),
        ).fetchall()
    return [
        {
            "flight_number": number,
            "price": float(price),
            "dep_time": dep,
            "arr_time": arr,
            "elapsed": elapsed,
            "date": date,
            "origin_city": origin,
            "dest_city": destination,
            "distance": float(distance) if distance else None,
        }
        for number, price, dep, arr, elapsed, distance in rows
    ]


db_tools.search_flights = search_flights


def filters(text: str) -> list[dict]:
    value = json.loads(text)
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise argparse.ArgumentTypeError(
            "expected a JSON list of {field, op, value} objects"
        )
    return value


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(
        prog="tripdb", description="Query the travel database."
    )
    sub = top.add_subparsers(dest="tool", required=True)
    about = {
        t["function"]["name"]: t["function"]["description"]
        for t in schemas.SEARCH_TOOLS + schemas.FILTER_TOOLS
    }

    def add(name: str, *positional: str, page: bool = False) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=about[name], description=about[name])
        for arg in positional:
            p.add_argument(arg)
        if page:
            p.add_argument("--limit", type=int, default=schemas.MAX_LIMIT)
            p.add_argument("--offset", type=int, default=0)
        return p

    add("get_trip_dates").add_argument("dates", nargs="+", metavar="YYYY-MM-DD")
    add("get_cities_in_state", "state")
    for name in ("search_attractions", "search_restaurants", "search_accommodations"):
        add(name, "city", page=True)
    add("search_flights", "origin", "destination", "date", page=True)
    add("get_ground_transport", "origin", "destination").add_argument(
        "mode", choices=["self-driving", "taxi"]
    )
    for p in (
        add("filter_items", "entity", page=True),
        add("aggregate_items", "entity", "field", "op"),
    ):
        for arg in ("city", "origin", "destination", "date"):
            p.add_argument(f"--{arg}", default="")
        p.add_argument(
            "--filters",
            type=filters,
            help='e.g. \'[{"field": "cost", "op": "<=", "value": 75}]\'',
        )
        p.add_argument("--sort-by")
        p.add_argument("--desc", action="store_true")
    p.add_argument(
        "--limit", type=int, help="aggregate only the first k rows after sorting"
    )
    return top


def run(a: argparse.Namespace) -> str:
    def page(rows: list[dict], total: int, header: str) -> str:
        limit, offset = (
            min(a.limit or schemas.MAX_LIMIT, schemas.MAX_LIMIT),
            max(a.offset, 0),
        )
        return schemas.render_records(
            rows, total=total, offset=offset, limit=limit, header=header
        )

    if a.tool == "get_trip_dates":
        return schemas.render_scalar({"dates": db_tools.get_trip_dates(a.dates)})
    if a.tool == "get_cities_in_state":
        cities = db_tools.get_cities_in_state(a.state)
        extra = {} if cities else {"reason": "unknown_state"}
        return schemas.render_scalar({"state": a.state, "cities": cities, **extra})
    if a.tool == "search_flights":
        rows = search_flights(a.origin, a.destination, a.date)
        return page(
            rows,
            len(rows),
            f"Flights {a.origin}->{a.destination} on {a.date}: {len(rows)}",
        )
    if a.tool == "get_ground_transport":
        return schemas.render_scalar(
            db_tools.get_ground_transport(a.origin, a.destination, a.mode)
        )
    if a.tool.startswith("search_"):
        rows = getattr(db_tools, a.tool)(a.city)
        return page(
            rows, len(rows), f"{a.tool.split('_')[1].title()} in {a.city}: {len(rows)}"
        )
    where = {
        k: getattr(a, k)
        for k in ("city", "origin", "destination", "date", "filters", "sort_by", "desc")
    }
    if a.tool == "aggregate_items":
        return schemas.render_scalar(
            db_tools.aggregate_items(a.entity, a.field, a.op, limit=a.limit, **where)
        )
    r = db_tools.filter_items(a.entity, **where)
    if "error" in r:
        return schemas.render_scalar(r)
    header = f"{r['entity']}: {r['matched']} of {r['total']} match ({r['dropped']} filtered out)"
    return page(r["records"], r["matched"], header)


if __name__ == "__main__":
    try:
        print(run(parser().parse_args()))
    except ValueError as error:
        sys.exit(f"tripdb: {error}")
