"""Oracle: report sensor readings outside each machine's normal range."""

import asyncio
import csv
import json
from pathlib import Path

from apps import App
from openpyxl import load_workbook

REPORT = Path.cwd() / "anomaly_report.csv"
BUCKET = "iot_anomaly_reports"
PAGE = 1000


async def readings(cloud: App) -> list[dict]:
    rows, offset = [], 0
    while True:
        text = await cloud.text(
            "bigquery_run_query",
            query=(
                "SELECT timestamp, machine_id, sensor_type, reading "
                "FROM `machine_operating.live_sensor` "
                "WHERE timestamp >= '2025-08-19 11:30:00' "
                "AND timestamp <= '2025-08-19 12:30:00' "
                "ORDER BY timestamp, machine_id, sensor_type "
                f"LIMIT {PAGE} OFFSET {offset}"
            ),
            max_results=PAGE,
        )
        page = json.loads(text[text.index("\n[") :]) if "\n[" in text else []
        rows += page
        offset += PAGE
        if len(page) < PAGE:
            return rows


def normal_ranges() -> dict[tuple[str, str], tuple[float, float]]:
    book = load_workbook("machine_operating_parameters.xlsx", data_only=True)
    header, *rows = book["Operating Parameters"].values
    records = (dict(zip(header, row, strict=True)) for row in rows)
    return {
        (r["machine_id"], r["sensor_type"]): (r["min_value"], r["max_value"])
        for r in records
    }


async def main() -> None:
    ranges = normal_ranges()
    async with App("google_cloud") as cloud:
        found = 0
        with REPORT.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                ["timestamp", "machine_id", "sensor_type", "reading", "normal_range"]
            )
            for r in await readings(cloud):
                low, high = ranges[r["machine_id"], r["sensor_type"]]
                if not low <= r["reading"] <= high:
                    normal = f"{low:.2f} - {high:.2f}"
                    writer.writerow(
                        [
                            r["timestamp"],
                            r["machine_id"],
                            r["sensor_type"],
                            r["reading"],
                            normal,
                        ]
                    )
                    found += 1
        if BUCKET not in await cloud.text("storage_list_buckets"):
            await cloud.text("storage_create_bucket", bucket_name=BUCKET)
        await cloud.text(
            "storage_upload_file",
            bucket_name=BUCKET,
            source_file_path=str(REPORT),
            destination_blob_name=REPORT.name,
        )
    print(f"Reported {found} anomalies")


asyncio.run(main())
