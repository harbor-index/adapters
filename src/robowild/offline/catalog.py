#!/usr/bin/env python3
"""Build a deterministic inventory of RoboWild task/robot setups."""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

import yaml


ROBOT_TYPES = {
    "Dexmate": "Dexmate",
    "Aloha": "Aloha",
    "franka_mobile": "franka_mobile",
    "G1Dex3": "G1Dex3",
}


def read_cross_tasks(cross_path: Path) -> set[str]:
    with cross_path.open(newline="") as stream:
        rows = csv.DictReader(stream)
        return {row["Task"].strip() for row in rows if row.get("Task", "").strip()}


def build(source: Path, cross_path: Path) -> list[dict]:
    cross = read_cross_tasks(cross_path)
    entries: list[dict] = []
    configs = sorted(source.glob("*/config.yaml"))
    if not configs:
        raise RuntimeError(f"No task configs found under {source}")
    for config_path in configs:
        task = config_path.parent.name
        if not re.fullmatch(r"\d{2}-\d{2}", task):
            continue
        config = yaml.safe_load(config_path.read_text())
        robots = config["robots"]["profiles"]
        scene = Path(config["scene"]).parts[1].removeprefix("scene")
        if task in cross:
            selected = ROBOT_TYPES
        else:
            selected = {"Dexmate": "Dexmate"}
        for robot, profile in selected.items():
            if robot not in robots:
                raise ValueError(
                    f"{task}: no profile for cross-embodiment robot {robot}"
                )
            authored_mode = robots[robot].get("control_mode")
            if not authored_mode:
                raise ValueError(f"{task}/{robot}: missing authored control_mode")
            entries.append(
                {
                    "task": task,
                    "robot": profile,
                    "scene": scene,
                    "instruction": config["instruction"],
                    "limit": int(config["robot_api_call_limit"]),
                    "mode": "bfm" if robot == "G1Dex3" else "joint_position",
                    "authored_mode": authored_mode,
                }
            )
    entries.sort(key=lambda item: (item["task"], item["robot"]))
    return entries


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        default=Path("work/rw-source/source/robowild/robowild/tasks/robowild"),
        help="Root directory containing task-ID/config.yaml",
    )
    parser.add_argument(
        "--cross-embodiment",
        type=Path,
        default=Path("work/rw-source/cross_embodiment_tasks.csv"),
        help="Pinned upstream cross_embodiment_tasks.csv",
    )
    parser.add_argument("--output", type=Path, default=Path("work/catalog.json"))
    args = parser.parse_args()
    entries = build(args.source, args.cross_embodiment)
    counts = Counter(item["robot"] for item in entries)
    scenes = {item["scene"] for item in entries}
    tasks = {item["task"] for item in entries}
    if len(tasks) != 239 or len(entries) != 341 or len(scenes) != 38:
        raise SystemExit(
            f"Unexpected inventory: {len(tasks)} tasks, {len(entries)} setups, "
            f"{len(scenes)} scenes, robot counts={dict(counts)}"
        )
    args.output.write_text(json.dumps(entries, indent=2, ensure_ascii=False) + "\n")
    index = {
        r["task"]: {k: r[k] for k in ("instruction", "limit")}
        for r in entries
        if r["robot"] == "Dexmate"
    }
    for task, item in index.items():
        item["robots"] = {r["robot"]: r["mode"] for r in entries if r["task"] == task}
    Path(__file__).resolve().parents[1].joinpath("src/robowild/tasks.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n"
    )
    print(
        f"Wrote {len(entries)} setups for {len(tasks)} tasks in {len(scenes)} scenes. "
        f"Robot counts: {dict(sorted(counts.items()))}"
    )


if __name__ == "__main__":
    main()
