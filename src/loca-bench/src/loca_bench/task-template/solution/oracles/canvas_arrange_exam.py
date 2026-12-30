"""Oracle: collect every final exam from Canvas announcements and the inbox."""

import asyncio
import re
from datetime import datetime

from apps import App
from openpyxl import load_workbook

TODAY = datetime(2025, 1, 15)
SCHEDULE = "exam_schedule.xlsx"


def field(text: str, label: str) -> str:
    return re.search(rf"{label}:[ \t]*(.+)", text).group(1).strip()


def strip_suffix(value: str) -> str:
    return re.sub(r"-\d+$", "", value)


async def exam_emails() -> dict[str, dict]:
    """Final exam emails, keyed by course name."""
    found, page = {}, 1
    async with App("email") as mail:
        while True:
            inbox = await mail.json("get_emails", page=page, page_size=50)
            if not inbox["emails"]:
                return found
            for item in inbox["emails"]:
                if not item["subject"].startswith("Final Exam"):
                    continue
                body = item["body"]
                lines = body.splitlines()
                place = lines[
                    next(i for i, s in enumerate(lines) if "Exam Location" in s) + 1
                ]
                found[field(body, "Course Name")] = {
                    "start": f"{field(body, 'Exam Date')} {field(body, 'Exam Time')}",
                    "minutes": int(field(body, "Duration").split()[0]),
                    "place": place.strip(),
                    "source": "Email",
                }
            page += 1


def announced_exam(message: str) -> dict:
    date = datetime.strptime(field(message, "Date"), "%B %d, %Y")
    start = field(message, "Time").split(" - ")[0]
    return {
        "start": f"{date:%Y-%m-%d} {start}",
        "minutes": int(field(message, "Duration").split()[0]),
        "place": field(message, "Location"),
        "source": "Announcement",
    }


async def main() -> None:
    emails = await exam_emails()
    rows = []
    async with App("canvas") as canvas:
        for course in await canvas.json("canvas_list_courses"):
            posts = await canvas.json(
                "canvas_list_announcements", course_id=course["id"]
            )
            welcome = next(p for p in posts if p["title"].startswith("Welcome to"))
            final = next(
                (p for p in posts if p["title"].startswith("Final Exam")), None
            )
            name = strip_suffix(course["name"])
            if final and "does not have a final exam" in final["message"]:
                continue
            # The emails cut course names at the first hyphen ("Real-time ..." -> "Real").
            key = name.split("-")[0]
            exam = announced_exam(final["message"]) if final else emails[key]
            start = datetime.strptime(exam["start"], "%Y-%m-%d %H:%M")
            if start < TODAY:
                continue
            row = [
                strip_suffix(course["course_code"]),
                name,
                course["teacher_name"],
                course["teacher_email"],
                field(welcome["message"], "Exam Type"),
                f"{start:%m/%d/%Y}",
                f"{start:%H:%M}",
                exam["minutes"],
                exam["place"],
                exam["source"],
                int(field(welcome["message"], "Credits")),
            ]
            rows.append((start, row))

    book = load_workbook(SCHEDULE)
    for _, row in sorted(rows, key=lambda r: r[0]):
        book.active.append(row)
    book.save(SCHEDULE)
    print(f"Wrote {len(rows)} exams")


asyncio.run(main())
