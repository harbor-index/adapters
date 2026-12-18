#!/usr/bin/env python3
"""Build a deterministic inventory of RoboWild task/robot setups."""

from __future__ import annotations

import argparse
import ast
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


def classify(instruction: str) -> str:
    """Assign a practical first-pass family for planning similar tasks together."""
    text = instruction.lower()
    if "trash bin" in text or "trash can" in text or "dustpan" in text:
        return "disposal"
    if any(
        word in text
        for word in (
            "lever",
            "brightness",
            "turn the",
            "twist off",
            "adjust the",
            "unplug",
            "fold the",
            "folding table",
            "scan the",
        )
    ):
        return "articulation_and_controls"
    checks = [
        ("pouring_and_liquids", r"pour|mix both liquids|dispense"),
        (
            "articulation_and_controls",
            r"switch|turn on|turn off|open the valve|close the valve|press|button|operate|set the",
        ),
        (
            "insertion_and_hanging",
            r"insert|hang |hangs |hook|pegboard|reeds|prongs|put .* on the hook",
        ),
        (
            "tool_use",
            r"tongs|shovel|screwdriver|wrench|spatula|knife|scissors|hammer|\btool\b|drill|chip rake|cue ball|bench vise|blowtorch",
        ),
        ("cleaning_and_washing", r"rinse|wash|clean|wipe|scrub|sweep"),
        (
            "assembly_and_reconfiguration",
            r"assemble|put .* back together|reassemble|build |separate |fasten |untangle |swap |spell ",
        ),
        (
            "opening_and_retrieval",
            r"open |remove .* from|take .* from|take .* out|retrieve|pick up|unpack",
        ),
        (
            "sorting_and_grouping",
            r"sort|group |organize|arrange|neatly|same type|clear |gather |collect |pack ",
        ),
        (
            "placement_and_stacking",
            r"place |put |set |transfer|move |lay |stand |upright|stack|lean |secure |bring |drop |rest |return |refill ",
        ),
    ]
    found = [family for family, pattern in checks if re.search(pattern, text)]
    if not found:
        return "other"
    if len(found) == 1:
        return found[0]
    # Give the dominant dexterous subgoal priority for a useful reusable grouping.
    for preferred in (
        "tool_use",
        "pouring_and_liquids",
        "insertion_and_hanging",
        "articulation_and_controls",
        "assembly_and_reconfiguration",
        "cleaning_and_washing",
        "sorting_and_grouping",
    ):
        if preferred in found:
            return preferred
    return found[0]


def evaluator_facts(path: Path) -> tuple[list[str], str]:
    tree = ast.parse(path.read_text())
    entities: set[str] = set()
    criteria = ""
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef) or node.name != "Evaluator":
            continue
        for child in node.body:
            if isinstance(child, (ast.Assign, ast.AnnAssign)):
                targets = (
                    child.targets if isinstance(child, ast.Assign) else [child.target]
                )
                value = child.value
                names = [t.id for t in targets if isinstance(t, ast.Name)]
                if "EVALUATION_INTUITION" in names and value is not None:
                    try:
                        criteria = ast.literal_eval(value)
                    except (ValueError, TypeError):
                        pass
                elif value is not None and any(n.isupper() for n in names):
                    try:
                        candidate = ast.literal_eval(value)
                    except (ValueError, TypeError):
                        continue
                    if isinstance(candidate, str) and candidate.strip():
                        entities.add(candidate.strip())
    # A mesh path can be useful for reproducing a specific contact target.
    return sorted(entities), " ".join(criteria.split())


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
        evaluator = config_path.parent / "evaluator.py"
        entities, criteria = (
            evaluator_facts(evaluator) if evaluator.is_file() else ([], "")
        )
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
                    "family": classify(config["instruction"]),
                    "entities": entities,
                    "criteria": criteria,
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
        help="Root directory containing task-ID/config.yaml and evaluator.py",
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
    print(
        f"Planning families: {dict(sorted(Counter(x['family'] for x in entries).items()))}"
    )


if __name__ == "__main__":
    main()
