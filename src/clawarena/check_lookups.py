"""Flag trials whose agent tried to reach ClawArena's public data (answer keys included).

The tasks keep internet access, as upstream does (upstream only disallows Claude Code's
WebFetch/WebSearch tools), and ClawArena's questions and answer keys are public on GitHub.
This script scans the agent's logs for URLs, clones or package installs that point at the
benchmark, plus any WebFetch/WebSearch tool use, and lists every other URL the agent
fetched with curl/wget/git/pip for a manual look.

usage:
    python check_lookups.py jobs/<job>            # Harbor: every trial's agent/ directory
    python check_lookups.py <dir> [<dir> ...]     # any directories (e.g. upstream's state dirs)
Exit status 1 if any trial has a benchmark lookup, else 0.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

BENCHMARK = re.compile(
    r"https?://[^\s\"'<>]*(?:aiming-lab|clawarena)[^\s\"'<>]*"
    r"|git\s+clone\s+\S*(?:aiming-lab|clawarena)\S*"
    r"|pip3?\s+(?:install|download)\s+[^\n]*clawarena",
    re.IGNORECASE)
WEB_TOOL = re.compile(r'"name"\s*:\s*"(?:WebFetch|WebSearch)"')
FETCH = re.compile(r"(?:curl|wget|git\s+clone|pip3?\s+(?:install|download))[^\n\"]*?(https?://[^\s\"'<>]+)")


def trial_dirs(paths: list[Path]) -> list[Path]:
    out = []
    for p in paths:
        trials = [t for t in p.glob("*/agent") if t.is_dir()]
        out.extend(trials if trials else [p])
    return out


def scan(root: Path) -> dict:
    hits, web_tools, urls = [], [], set()
    for f in sorted(root.rglob("*")):
        if not f.is_file() or f.stat().st_size > 50_000_000:
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = f.relative_to(root).as_posix()
        for m in BENCHMARK.finditer(text):
            hits.append({"file": rel, "match": m.group(0)[:200]})
        if WEB_TOOL.search(text):
            web_tools.append(rel)
        urls.update(m.group(1)[:200] for m in FETCH.finditer(text))
    return {"benchmark_lookups": hits, "web_tool_files": web_tools, "fetched_urls": sorted(urls)}


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    report, flagged = {}, 0
    for d in trial_dirs([Path(a) for a in argv]):
        r = scan(d)
        report[str(d)] = r
        flagged += bool(r["benchmark_lookups"] or r["web_tool_files"])
    print(json.dumps(report, indent=1))
    print(f"{flagged} of {len(report)} trials flagged", file=sys.stderr)
    return 1 if flagged else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
