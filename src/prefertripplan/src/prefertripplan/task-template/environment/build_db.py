"""Fetch the pinned PreferTripPlan database and lay it out for the tools and the verifier."""

import csv
import gzip
import hashlib
import http.client
import io
import shutil
import sqlite3
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

REVISION = "3f928cdf98da18a467fc055711da32a08e083c5c"
SHA256 = "f518d3b8ccd368809a07c7f0f7f710da15190c599a993b1e7dba9cdd4e778bfe"
FLIGHTS = "flights/clean_Flights_2025.csv"
WAITS = (5, 15, 45, 90)  # seconds between attempts; Hugging Face answers 429 when busy
# The archive also ships TravelPlanner task files with structured constraints; leave those out.
KEEP = [
    "accommodations/clean_accommodations_2025.csv",
    "attractions/attractions.csv",
    "background/citySet_with_states.txt",
    "googleDistanceMatrix/distance.csv",
    "restaurants/clean_restaurant_2025.csv",
]


def download(endpoint: str) -> io.BytesIO:
    url = f"{endpoint.rstrip('/')}/datasets/UKPLab/PreferTripPlan/resolve/{REVISION}/database.zip"
    for attempt, wait in enumerate((*WAITS, None), start=1):
        try:
            with urllib.request.urlopen(url, timeout=120) as response:
                data = response.read()
            break
        except (OSError, http.client.HTTPException) as error:
            print(f"attempt {attempt} failed: {error}", file=sys.stderr)
            if wait is None:
                sys.exit(f"could not download {url}")
            time.sleep(wait)
    if hashlib.sha256(data).hexdigest() != SHA256:
        sys.exit("database.zip does not match the pinned sha256")
    return io.BytesIO(data)


def index_flights(source, target: Path) -> None:
    """Cluster flights on (origin, destination, date) so one lookup reads a few pages."""
    ids: dict[str, int] = {}
    db = sqlite3.connect(target)
    db.executescript(
        "PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;"
        "CREATE TABLE city(id INTEGER PRIMARY KEY, name TEXT UNIQUE);"
        "CREATE TABLE flight(o INT, d INT, date TEXT, seq INT, number TEXT, price TEXT, dep TEXT,"
        " arr TEXT, elapsed TEXT, distance TEXT, PRIMARY KEY(o, d, date, seq)) WITHOUT ROWID;"
    )
    rows = (
        (
            ids.setdefault(r["OriginCityName"], len(ids)),
            ids.setdefault(r["DestCityName"], len(ids)),
            r["FlightDate"],
            seq,
            r["Flight Number"],
            r["Price"],
            r["DepTime"],
            r["ArrTime"],
            r["ActualElapsedTime"],
            r["Distance"],
        )
        for seq, r in enumerate(csv.DictReader(source))
    )
    db.executemany("INSERT INTO flight VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    db.executemany(
        "INSERT INTO city VALUES (?,?)", [(i, name) for name, i in ids.items()]
    )
    db.commit()
    db.close()


def main() -> None:
    root = Path("database")
    with zipfile.ZipFile(download(sys.argv[1])) as archive:
        for name in KEEP:
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(name))
        (root / "flights").mkdir()
        with (
            archive.open(FLIGHTS) as src,
            gzip.open(root / f"{FLIGHTS}.gz", "wb", 6) as dst,
        ):
            shutil.copyfileobj(src, dst, 1 << 20)
        with archive.open(FLIGHTS) as src:
            index_flights(
                io.TextIOWrapper(src, "utf-8", newline=""),
                root / "flights/flights.sqlite",
            )


if __name__ == "__main__":
    main()
