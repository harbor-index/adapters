"""Oracle: compute conversion rates in BigQuery and act on the winner."""

import asyncio
import csv
import json
from pathlib import Path
from statistics import mean

from apps import App

DATASET = "ab_testing"
# SQLite, which backs the simulated BigQuery, allows 500 SELECTs in one query.
BATCH = 400


async def query(cloud: App, sql: str, limit: int) -> list[dict]:
    text = await cloud.text("bigquery_run_query", query=sql, max_results=limit)
    if "\n[" not in text:
        raise RuntimeError(text)
    return json.loads(text[text.index("\n[") :])


async def table_names(cloud: App) -> list[str]:
    names = await query(
        cloud, f"SELECT table_name FROM `{DATASET}.INFORMATION_SCHEMA.TABLES`", 100_000
    )
    return sorted(row["table_name"] for row in names)


async def totals(cloud: App, tables: list[str]) -> list[dict]:
    rows = []
    for start in range(0, len(tables), BATCH):
        parts = [
            f"SELECT '{t}' AS name, SUM(A_clicks) AS ac, SUM(A_store_views) AS av, "
            f"SUM(B_clicks) AS bc, SUM(B_store_views) AS bv FROM `{DATASET}.{t}`"
            for t in tables[start : start + BATCH]
        ]
        rows += await query(cloud, " UNION ALL ".join(parts), BATCH)
    return rows


async def main() -> None:
    async with App("google_cloud") as cloud:
        rows = await totals(cloud, await table_names(cloud))
        rates = {
            row["name"].removeprefix("ab_"): (
                row["av"] / row["ac"] * 100,
                row["bv"] / row["bc"] * 100,
            )
            for row in rows
        }
        a, b = (mean(rate[side] for rate in rates.values()) for side in (0, 1))
        rates["overall (total_store_views/total_clicks)"] = (a, b)

        record = Path("record.csv")
        header = record.read_text(encoding="utf-8").splitlines()[0].split(",")
        with record.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(header)
            for name, pair in rates.items():
                writer.writerow([name, *(f"{rate:.3f}%" for rate in pair)])

        if b > a:
            await cloud.text("storage_create_bucket", bucket_name="promo-assets-for-b")
        else:
            message = (
                "{'status': 'AB_Test_Concluded', 'winner': 'A', 'action': 'No_Change'}"
            )
            await cloud.text(
                "logging_write_log", log_name="abtesting_logging", message=message
            )
    print(f"{len(rows)} scenarios, A {a:.3f}% and B {b:.3f}%")


asyncio.run(main())
