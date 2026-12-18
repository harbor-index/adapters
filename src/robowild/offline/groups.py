"""Plan replay groups and identify shared geometry without starting Isaac Sim."""

from collections import defaultdict
from pathlib import Path
import argparse
import ast
import csv
import json
import yaml


def load(path):
    return yaml.load(
        path.read_text(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    )


def analyze(catalog, source, scenes):
    configs = {}
    objects = {}
    shared = defaultdict(set)
    records = []
    pools = {}
    batches = {}
    for entry in catalog:
        task = entry["task"]
        scene = entry["scene"]
        if scene not in objects:
            scene_data = load(scenes / f"{scene}.yaml")
            objects[scene] = {
                o["name"]: o
                for o in scene_data["Entities"]
                if o.get("id") and o.get("body_type") != "static"
            }
        if task not in configs:
            config = load(source / task / "config.yaml")
            tree = ast.parse((source / task / "evaluator.py").read_text())
            strings = {
                n.value
                for n in ast.walk(tree)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
            }
            # A literal match establishes shared asset identity, not intended use.
            refs = sorted(strings & objects[scene].keys())
            assets = set()
            for name in refs:
                obj = objects[scene][name]
                key = (obj["id"], tuple(obj.get("scale", [1, 1, 1])))
                assets.add(key)
                shared[key].add(task)
            configs[task] = (
                json.dumps(config.get("simulation"), sort_keys=True),
                refs,
                assets,
            )
        physics, refs, assets = configs[task]
        key = (scene, entry["robot"], entry["mode"], physics)
        pool = pools.setdefault(key, len(pools) + 1)
        batch = batches.setdefault((key, entry["limit"]), len(batches) + 1)
        records.append(
            dict(
                pool=pool,
                batch=batch,
                task=task,
                robot=entry["robot"],
                scene=scene,
                limit=entry["limit"],
                family=entry["family"],
                object_mentions=", ".join(refs),
                instruction=entry["instruction"],
            )
        )
    for record in records:
        task = record["task"]
        peers = set()
        for asset in configs[task][2]:
            peers.update(shared[asset])
        record["related_tasks"] = ", ".join(sorted(peers - {task}))
    return sorted(records, key=lambda r: (r["batch"], r["task"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("catalog", "source", "scenes", "output"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    rows = analyze(json.loads(args.catalog.read_text()), args.source, args.scenes)
    with args.output.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for key in ("pool", "batch", "task"):
        print(key, len({r[key] for r in rows}))
    print(
        "Instructions with shared geometry",
        len({r["task"] for r in rows if r["related_tasks"]}),
    )
