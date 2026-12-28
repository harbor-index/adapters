"""Emit aggregate counts only. Run against the private paired-run output."""

import csv
import json
import os
import sys
from collections import Counter
from pathlib import Path

from settings import IDS, MODEL


def audit_trial(directory: Path, side: str) -> Counter:
    (route,) = directory.rglob("route.jsonl")
    (events,) = directory.rglob(
        "*.events.jsonl" if side == "original" else "claude-code.txt"
    )
    counts = Counter(trials=1)
    with route.open() as stream:
        for line in stream:
            record = json.loads(line)
            if record.get("endpoint") == "/v1/messages":
                if record["model"] != MODEL:
                    raise ValueError(f"Unexpected request model in {directory}")
                counts["message_requests"] += 1
    with events.open() as stream:
        for line in stream:
            if not line.startswith("{"):
                continue
            event = json.loads(line)
            if event.get("type") == "assistant":
                if event["message"]["model"] != MODEL:
                    raise ValueError(f"Unexpected response model in {directory}")
                counts["assistant_events"] += 1
                counts["tool_calls"] += sum(
                    item["type"] == "tool_use" for item in event["message"]["content"]
                )
    if not counts["message_requests"] or not counts["assistant_events"]:
        raise ValueError(f"Missing model evidence in {directory}")
    return counts


def audit(output: Path) -> None:
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(
        [
            "runner",
            "run",
            "model",
            "trials",
            "message_requests",
            "assistant_events",
            "tool_calls",
        ]
    )
    for side in ("original", "harbor"):
        for run in (1, 2, 3):
            counts = Counter()
            for key in IDS:
                counts.update(audit_trial(output / f"run{run}" / side / key, side))
            writer.writerow(
                [
                    side,
                    run,
                    MODEL,
                    counts["trials"],
                    counts["message_requests"],
                    counts["assistant_events"],
                    counts["tool_calls"],
                ]
            )


if __name__ == "__main__":
    audit(Path(os.environ["PARITY_OUTPUT"]))
