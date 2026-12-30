"""Oracle: count back-to-back games per team by home/away pattern."""

import asyncio
import csv
from collections import Counter, defaultdict
from datetime import date

from apps import App

NAME = "nhl_b2b_analysis"
HEADER = ["Team", "HA", "AH", "HH", "AA", "Total"]


def count_sets(games: list[dict]) -> list[list]:
    schedule = defaultdict(list)
    for game in games:
        day = date.fromisoformat(game["Date"])
        schedule[game["Visitor"]].append((day, "A"))
        schedule[game["Home"]].append((day, "H"))
    rows = []
    for team in sorted(schedule):
        played = sorted(schedule[team], key=lambda item: item[0])
        sets = Counter(
            first + second
            for (day, first), (next_day, second) in zip(played, played[1:])
            if (next_day - day).days == 1
        )
        rows.append([team, *(sets[k] for k in HEADER[1:5]), sets.total()])
    return rows


async def main() -> None:
    async with App("google_sheet") as sheets:
        books = {b["title"]: b["id"] for b in await sheets.json("list_spreadsheets")}
        source = books["NHL Regular 2024-2025"]
        [tab] = await sheets.json("list_sheets", spreadsheet_id=source)
        data = await sheets.json("get_sheet_data", spreadsheet_id=source, sheet=tab)
        header, *games = data["valueRanges"][0]["values"]
        rows = count_sets([dict(zip(header, game)) for game in games])
        table = [HEADER, *rows]

        with open(f"{NAME}.csv", "w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows(table)

        book = await sheets.json("create_spreadsheet", title=NAME)
        target = book["spreadsheetId"]
        [tab] = await sheets.json("list_sheets", spreadsheet_id=target)
        await sheets.text(
            "update_cells",
            spreadsheet_id=target,
            sheet=tab,
            range=f"A1:F{len(table)}",
            data=table,
        )
    print(f"Counted {len(rows)} teams")


asyncio.run(main())
