"""Parse the Year 2 budget table from financial_tracking_Q2.md (inlined by solutions)."""
import re
from pathlib import Path


def money(s: str) -> float:
    """'$409,000' -> 409000.0"""
    return float(re.sub(r"[^\d.]", "", s))


def categories() -> list:
    """[{name, approved_usd, actual_usd}] for the five budget lines."""
    out = []
    for line in Path("financial_tracking_Q2.md").read_text(encoding="utf-8").splitlines():
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(c) >= 4 and re.fullmatch(r"\d", c[0]):
            out.append({"name": c[1], "approved_usd": money(c[2]), "actual_usd": money(c[3])})
    return out
