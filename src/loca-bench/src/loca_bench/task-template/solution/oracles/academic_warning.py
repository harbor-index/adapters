"""Oracle: compare the latest quiz with each student's average over all past tests."""

import asyncio
import csv
import json
from collections import defaultdict
from statistics import mean

from apps import App

PAGE = 1000


async def query(cloud: App, sql: str) -> list[dict]:
    """Run a query page by page; the tool prints a header before the JSON rows."""
    rows, offset = [], 0
    while True:
        text = await cloud.text(
            "bigquery_run_query",
            query=f"{sql} LIMIT {PAGE} OFFSET {offset}",
            max_results=PAGE,
        )
        page = json.loads(text[text.index("\n[") :]) if "\n[" in text else []
        rows += page
        offset += PAGE
        if len(page) < PAGE:
            return rows


async def main() -> None:
    with open("latest_quiz_scores.csv", encoding="utf-8", newline="") as f:
        latest = list(csv.DictReader(f))

    past = defaultdict(list)
    async with App("google_cloud") as cloud:
        tables = await query(
            cloud, "SELECT table_name FROM `academic_warning.INFORMATION_SCHEMA.TABLES`"
        )
        for table in tables:
            name = f"`academic_warning.{table['table_name']}`"
            sql = f"SELECT student_id, score FROM {name} ORDER BY student_id"
            for row in await query(cloud, sql):
                past[row["student_id"]].append(float(row["score"]))

        flagged = []
        for student in latest:
            average = mean(past[student["student_id"]])
            drop = (average - float(student["score"])) / average
            if drop > 0.25:
                flagged.append((drop, average, student))
        flagged.sort(key=lambda row: -row[0])

        for drop, average, student in flagged:
            if drop > 0.45:
                await cloud.text(
                    "logging_write_log",
                    log_name="exam_log",
                    severity="CRITICAL",
                    message=(
                        f"Academic warning: {student['name']} "
                        f"(student ID {student['student_id']}) dropped {drop:.1%}"
                    ),
                )

    with open("bad_student.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["student_id", "name", "score", "hist_avg", "drop_ratio"])
        for drop, average, s in flagged:
            writer.writerow([s["student_id"], s["name"], s["score"], average, drop])
    print(f"Flagged {len(flagged)} students")


asyncio.run(main())
