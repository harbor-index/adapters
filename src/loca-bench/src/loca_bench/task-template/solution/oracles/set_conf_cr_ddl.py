"""Oracle: add a reminder 3 hours before each camera-ready deadline."""

import asyncio
import re
from datetime import datetime, timedelta
from pathlib import Path

from apps import App


async def inbox() -> list[dict]:
    mails, page = [], 1
    async with App("email") as mail:
        while batch := (await mail.json("get_emails", page=page, page_size=100))[
            "emails"
        ]:
            mails += batch
            page += 1
    return mails


def camera_ready_deadlines(mails: list[dict]) -> dict[str, datetime]:
    """Latest deadline per "CONF track"; an extension replaces earlier dates."""
    original, extended = {}, {}
    for mail in mails:
        subject = re.match(r"\[(.+?)\].*Camera-Ready", mail["subject"])
        if not subject:
            continue
        if new := re.search(r"NEW deadline: (\S+)", mail["body"]):
            extended[subject[1]] = datetime.fromisoformat(new[1])
        elif date := re.search(r"Deadline: (\S+)", mail["body"]):
            original[subject[1]] = datetime.fromisoformat(date[1])
    return original | extended


async def main() -> None:
    note = Path("conference_info.txt").read_text(encoding="utf-8")
    papers = re.findall(r"• (\S+) \((.+?)\)", note)
    deadlines = camera_ready_deadlines(await inbox())
    async with App("calendar") as calendar:
        for conference, track in papers:
            start = deadlines[f"{conference} {track}"] - timedelta(hours=3)
            await calendar.text(
                "create_event",
                summary=f"{conference} {track} camera-ready deadline in 3 hours",
                start={"dateTime": start.isoformat()},
                end={"dateTime": (start + timedelta(minutes=30)).isoformat()},
            )
    print(f"Created {len(papers)} reminders")


asyncio.run(main())
