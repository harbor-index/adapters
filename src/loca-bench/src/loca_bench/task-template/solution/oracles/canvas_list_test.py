"""Oracle: list open assignments and quizzes, leaving out exempted courses."""

import asyncio
import csv
import json
import re
from pathlib import Path

from apps import App


def exam_scores() -> dict[str, int]:
    """Qualification and placement test scores from the user's memory file, by course code."""
    person = json.loads(Path("memory/memory.json").read_text(encoding="utf-8"))
    scores = {}
    for note in person["observations"]:
        if note.startswith("Score for the "):
            score = int(re.search(r": (\d+)\.", note)[1])
            scores[re.search(r"(\S+-\d+)\.$", note)[1]] = score
    return scores


def is_exempt(code: str, posts: list[dict], scores: dict[str, int]) -> bool:
    for post in posts:
        required = re.search(r"Minimum Required Score: (\d+)", post["message"])
        if required and code in scores:
            return scores[code] >= int(required[1])
    return False


async def has_submission(canvas: App, course: dict, assignment: dict) -> bool:
    text = await canvas.text(
        "canvas_get_submission",
        course_id=course["id"],
        assignment_id=assignment["id"],
    )
    return '"submitted_at"' in text


def save(name: str, rows: list[dict]) -> None:
    path = Path(name)
    with path.open(encoding="utf-8", newline="") as f:
        header = next(csv.reader(f))
    rows.sort(key=lambda r: (r["deadline"], r["course_code"]))
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


async def main() -> None:
    scores = exam_scores()
    assignments, quizzes = [], []
    async with App("canvas") as canvas:
        for course in await canvas.json("canvas_list_courses"):
            args = {"course_id": course["id"]}
            code = course["course_code"]
            common = {"course_code": code, "course_name": course["name"]}
            posts = await canvas.json("canvas_list_announcements", **args)
            if is_exempt(code, posts, scores):
                continue
            for item in await canvas.json("canvas_list_assignments", **args):
                if not await has_submission(canvas, course, item):
                    title = {"assignment_title": item["name"]}
                    assignments.append(
                        item | common | title | {"deadline": item["due_at"]}
                    )
            for quiz in await canvas.json("canvas_list_quizzes", **args):
                extra = {
                    "quiz_title": quiz["title"],
                    "number_of_questions": quiz["question_count"],
                    "deadline": quiz["due_at"],
                }
                quizzes.append(quiz | common | extra)
    save("assignment_info.csv", assignments)
    save("quiz_info.csv", quizzes)
    print(f"Listed {len(assignments)} assignments and {len(quizzes)} quizzes")


asyncio.run(main())
