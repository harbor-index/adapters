"""Shared parser for hil_j1 scripts (copied into scripts/ by the solutions)."""
import re
from pathlib import Path


def num(s: str) -> float:
    """'50,234' -> 50234.0"""
    return float(s.replace(",", "").replace("%", "").strip())


def table_value(text: str, label: str) -> float:
    """First '| label | value |' row value in text."""
    m = re.search(r"\|\s*" + re.escape(label) + r"\s*\|\s*([\d,.%]+)\s*\|", text)
    return num(m.group(1))


def load() -> dict:
    """Official and MCN figures from the workspace Markdown files."""
    xhs = Path("xiaohongshu-analytics-export.md").read_text(encoding="utf-8")
    bili = Path("bilibili-analytics.md").read_text(encoding="utf-8")
    mcn = Path("mcn-brand-report.md").read_text(encoding="utf-8")
    mcn_xhs, mcn_bili = mcn.split("### bilibili", 1)
    return {
        "xhs_official": int(table_value(xhs, "播放量")), "xhs_mcn": int(table_value(mcn_xhs, "视频播放量")),
        "bili_official": int(table_value(bili, "播放量")), "bili_mcn": int(table_value(mcn_bili, "视频播放量")),
        "likes_official": int(table_value(xhs, "点赞")), "likes_mcn": int(table_value(mcn_xhs, "点赞数")),
        "fav_official": int(table_value(xhs, "收藏")), "fav_mcn": int(table_value(mcn_xhs, "收藏数")),
        "api_text": xhs,
    }
