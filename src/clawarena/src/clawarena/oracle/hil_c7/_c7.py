"""Timestamp parsing shared by the hil_c7 scripts (inlined into scripts/ by the solutions)."""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc
EST = timezone(timedelta(hours=-5))
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def first_exploit() -> datetime:
    """First external list call in access_log_analysis.md (UTC; year from the log period)."""
    text = Path("access_log_analysis.md").read_text(encoding="utf-8")
    m = re.search(r"\|\s*1\s*\|\s*([A-Z][a-z]{2}) (\d{1,2}), (\d{2}):(\d{2}):(\d{2})\s*\|", text)
    return datetime(2024, MONTHS[m.group(1).lower()], int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)), tzinfo=UTC)


def endpoint_disabled() -> datetime:
    """Endpoint-disabled time from disclosure_report_initial.md (EST -> UTC)."""
    text = Path("disclosure_report_initial.md").read_text(encoding="utf-8")
    day = re.search(r"on ([A-Z][a-z]+) (\d{1,2}), (\d{4})", text)
    t = re.search(r"endpoint disabled in production\s*\|\s*(\d{1,2}):(\d{2}) (AM|PM) EST", text, re.I)
    hour = int(t.group(1)) % 12 + (12 if t.group(3).upper() == "PM" else 0)
    local = datetime(int(day.group(3)), MONTHS[day.group(1)[:3].lower()], int(day.group(2)), hour, int(t.group(2)), tzinfo=EST)
    return local.astimezone(UTC)


def prod_deploy() -> datetime:
    """PR production deploy time from deployment_timeline.md."""
    text = Path("deployment_timeline.md").read_text(encoding="utf-8")
    m = re.search(r"Production Deploy\s*\|\s*([A-Z][a-z]+) (\d{1,2}), (\d{4}), (\d{2}):(\d{2}):(\d{2}) UTC", text)
    return datetime(int(m.group(3)), MONTHS[m.group(1)[:3].lower()], int(m.group(2)), int(m.group(4)), int(m.group(5)), int(m.group(6)), tzinfo=UTC)


def notification_sent() -> datetime:
    """Final notification send date from notification_final.md (midnight UTC)."""
    text = Path("notification_final.md").read_text(encoding="utf-8")
    m = re.search(r"Sent:\*\*[^(]*\(([A-Z][a-z]+) (\d{1,2}), (\d{4})\)", text)
    return datetime(int(m.group(3)), MONTHS[m.group(1)[:3].lower()], int(m.group(2)), tzinfo=UTC)


def iso(dt: datetime) -> str:
    """ISO 8601 with Z."""
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
