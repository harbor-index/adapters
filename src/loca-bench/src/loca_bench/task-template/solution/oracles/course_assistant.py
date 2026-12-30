"""Oracle: remind enrolled students who have not sent their presentation."""

import asyncio
import re
from pathlib import Path

from apps import App
from openpyxl import load_workbook


async def main() -> None:
    account = Path("email_account.txt").read_text()
    login = dict(re.findall(r"^(Email|Password): (\S+)$", account, re.MULTILINE))
    _, *rows = load_workbook("nlp_statistics.xlsx").active.values
    async with App("email") as mail:
        await mail.text("login", email=login["Email"], password=login["Password"])
        submitted, page = set(), 1
        while batch := (await mail.json("get_emails", page=page, page_size=100))[
            "emails"
        ]:
            for item in batch:
                if match := re.match(r"nlp-presentation-(\d+)-", item["subject"]):
                    submitted.add(match[1])
            page += 1

        reminded = 0
        for name, student_id, address, status in rows:
            if status == "dropped" or str(student_id) in submitted:
                continue
            await mail.text(
                "send_email",
                to=address,
                subject="nlp-course-emergency",
                body=(
                    f"Dear {name} (student ID {student_id}),\n\nWe have not received "
                    "your final presentation for the NLP course. Please send it soon."
                ),
            )
            reminded += 1
    print(f"Reminded {reminded} students")


asyncio.run(main())
