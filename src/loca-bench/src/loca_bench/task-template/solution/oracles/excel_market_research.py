"""Oracle: convert raw sales to an internal category and compute yearly growth."""

import re
from pathlib import Path

from openpyxl import Workbook, load_workbook


def growth(current: float, previous: float) -> float:
    return (current - previous) / previous * 100 if previous else 0


def main() -> None:
    task = Path("task_specific.md").read_text(encoding="utf-8")
    target = re.search(r"\*\*Target Category:\*\* (.+)", task)[1].strip()
    first, last = map(int, re.search(r"Range:\*\* (\d+) to (\d+)", task).groups())

    book = load_workbook("Market_Data.xlsx", data_only=True)
    header, *rows = book["Methodology"].values
    weights = next(
        dict(zip(header[1:], row[1:], strict=True)) for row in rows if row[0] == target
    )
    header, *rows = book["RawData"].values
    columns = [re.fullmatch(r"(.+) \((mn|bn) USD\)", name) for name in header[1:]]
    names = [column[1] for column in columns]
    millions = [1000 if column[2] == "bn" else 1 for column in columns]
    sales = {
        int(row[0]): [value * unit for value, unit in zip(row[1:], millions)]
        for row in rows
    }
    totals = {
        year: sum(value * weights[name] for value, name in zip(values, names))
        for year, values in sales.items()
    }

    output = Workbook()
    sheet = output.active
    sheet.title = "GrowthRate"
    sheet.append(["Year", *(f"{name} %" for name in names), "Growth Rate %"])
    for year in range(first, last + 1):
        raw = [growth(*pair) for pair in zip(sales[year], sales[year - 1])]
        sheet.append([year, *raw, growth(totals[year], totals[year - 1])])
    output.save("growth_rate.xlsx")
    print(f"Wrote {last - first + 1} years for {target}")


main()
