"""Materialize the proposed ClassEval supplement configs. No inference or input data.

This is a pure JSON/file generator, not a runner. The relay is deliberately
disabled in every output. It does not download tasks, install an agent, read
credentials, invoke Harbor, or submit any job.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import random

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "validation/supplement-plan.json"
TEMPLATE = ROOT / "validation/supplement-config-template.yaml"
EXCLUSIONS = {17, 48, 51, 58, 69, 97}
SCENARIOS = {"full94": 94, "fallback24": 24}
SIDES = ("original", "harbor")


def stable_order(ids, seed):
    rng = random.Random(seed)
    slots = []
    for repeat in (1, 2, 3):
        tasks = list(ids)
        rng.shuffle(tasks)
        for task in tasks:
            sides = list(SIDES)
            rng.shuffle(sides)
            for side in sides:
                slots.append(f"{repeat}:{side}:{task}")
    return slots


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_plan(plan):
    require(plan.get("kind") == "proposed-supplement-plan-not-run", "Unexpected plan kind")
    require(plan.get("team_scope_approved") is False and plan.get("model_calls") == 0
            and plan.get("jobs_started") == 0, "This generator permits only an unexecuted proposal")
    settings = plan["settings"]
    require(settings["proposed_cap_enforced"] is False and settings["real_relay_not_configured"] is True,
            "The supplement must remain disabled")
    full = plan["scenarios"]["full94"]["task_ids"]
    fallback = plan["scenarios"]["fallback24"]["task_ids"]
    require(full == [f"ClassEval_{i}" for i in range(100) if i not in EXCLUSIONS],
            "Full task set changed")
    selected = []
    for group in plan["fallback_strata"].values():
        pool = group["ordered_pool"]
        quota = group["quota"]
        require(len(pool) == group["pool_size"] and 0 < quota <= len(pool), "Invalid stratum")
        require(len(pool) == len(set(pool)), "Duplicate stratum task")
        indexes = [((2*i+1)*len(pool))//(2*quota) for i in range(quota)]
        require(group["selected"] == [pool[i] for i in indexes], "Fallback quantiles changed")
        selected.extend(group["selected"])
    all_pools = [x for group in plan["fallback_strata"].values() for x in group["ordered_pool"]]
    require(len(all_pools) == len(set(all_pools)) == len(full) and set(all_pools) == set(full),
            "Fallback strata do not partition the verified set")
    require(fallback == sorted(selected, key=lambda x: int(x.split("_")[-1]))
            and len(fallback) == len(set(fallback)) == 24, "Fallback task set changed")
    for name, n in SCENARIOS.items():
        scenario = plan["scenarios"][name]
        ids = scenario["task_ids"]
        order = scenario["slot_order"]
        require(len(ids) == n and len(order) == len(set(order)) == n*6
                and scenario["valid_slots"] == n*6 and scenario["logical_jobs"] == 6,
                "Slot count mismatch")
        require(order == stable_order(ids, plan["seed"]), "Predeclared schedule differs from seeded order")
        first_eight = list(dict.fromkeys(x.split(":")[2] for x in order[:16]))
        require(first_eight == scenario["paired_sanity_ids"] and len(first_eight) == 8,
                "Paired sanity selection changed")


def relative_root(value):
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or ":" in value or "\\" in value or not path.parts:
        raise ValueError("input-root must be a portable, non-traversing relative path")
    return path


def write_json(path, value):
    body = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    path.write_bytes(body)
    return hashlib.sha256(body).hexdigest()


def generate(output, input_root="inputs", scenario_name="all"):
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    validate_plan(plan)
    root = relative_root(input_root)
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    # Refuse additions to the template (e.g. a host agent, credentials, or
    # extra network access), not just changes to the primary endpoint.
    expected = {
        "job_name": "supplement-disabled-template",
        "jobs_dir": "future-jobs/PLACEHOLDER",
        "n_attempts": 1, "n_concurrent_trials": 1, "retry": {"max_retries": 0},
        "environment": {"type": "docker"}, "verifier": {"disable": False},
        "agents": [{
            "name": "opencode", "model_name": "ppapi/deepseek-v4.1-flash",
            "base_url": "http://127.0.0.1:1/v1",
            "model_api_key_name": "PARITY_RELAY_TOKEN",
            "model_api_format": "openai_chat_completions",
            "extra_allowed_hosts": ["127.0.0.1"],
            "kwargs": {"version": "1.19.6", "skip_install": True, "disable_web_search": True},
        }],
        "datasets": [{"path": "inputs/PLACEHOLDER"}],
    }
    require(template == expected, "Unsafe or unexpected config template")
    chosen = SCENARIOS if scenario_name == "all" else {scenario_name: SCENARIOS[scenario_name]}
    output.mkdir(parents=True, exist_ok=False)
    checksums = {}
    tool_hashes = {}
    for name, n in chosen.items():
        folder = output / name
        (folder/"logical-configs").mkdir(parents=True)
        (folder/"slot-configs").mkdir()
        scenario = plan["scenarios"][name]
        logical = {}
        for repeat in (1, 2, 3):
            for side in SIDES:
                job = f"supplement-{name}-{side}-r{repeat}"
                config = json.loads(json.dumps(template))
                config["job_name"] = job
                config["jobs_dir"] = f"future-jobs/{name}"
                config["verifier"]["disable"] = side == "original"
                config["datasets"] = [{"path": str(root/name/("original-agent-bridge" if side == "original" else "harbor"))}]
                relative = f"{name}/logical-configs/{side}-r{repeat}.yaml"
                checksums[relative] = write_json(output/relative, config)
                logical[(repeat, side)] = config
        for slot in scenario["slot_order"]:
            repeat, side, task = slot.split(":")
            config = json.loads(json.dumps(logical[(int(repeat), side)]))
            task_name = task.lower().replace("_", "-")
            config["job_name"] += f"-{task_name}"
            config["datasets"][0]["task_names"] = [task_name]
            relative = f"{name}/slot-configs/{config['job_name']}.yaml"
            checksums[relative] = write_json(output/relative, config)
        require(sum(1 for x in checksums if x.startswith(f"{name}/slot-configs/")) == n*6,
                "Did not materialize the intended slot count")
        # Specialize the already-reviewed offline collector/comparator to the
        # exact selection; these tools only process saved result artifacts.
        (folder/"tools").mkdir()
        for filename in ("collect_original_predictions.py", "compare_parity.py"):
            source = (ROOT/"scripts"/filename).read_text(encoding="utf-8")
            marker = "from classeval.adapter import PARITY_IDS"
            require(source.count(marker) == 1, "Unexpected offline tool source")
            source = source.replace(marker, f"PARITY_IDS = frozenset({scenario['task_ids']!r})")
            relative = f"{name}/tools/{filename}"
            body = source.encode("utf-8")
            (output/relative).write_bytes(body)
            tool_hashes[relative] = hashlib.sha256(body).hexdigest()
        write_json(folder/"expected-task-ids.json", scenario["task_ids"])
    manifest = {"kind":"disabled-supplement-config-materialization",
                "plan_sha256": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
                "generated_slot_configs": sum(n*6 for n in chosen.values()),
                "logical_config_alternatives": len(chosen)*6,
                "jobs_started":0, "inference_calls":0, "relay_configured":False,
                "files_sha256": checksums, "offline_tools_sha256": tool_hashes}
    write_json(output/"manifest.json", manifest)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New local directory; never overwritten")
    parser.add_argument("--input-root", default="inputs", help="Relative path used in configs, not generated task data")
    parser.add_argument("--scenario", choices=["all", *SCENARIOS], default="all")
    args = parser.parse_args()
    manifest = generate(args.output, args.input_root, args.scenario)
    print(json.dumps({k:v for k,v in manifest.items() if k!="files_sha256"}, indent=2))


if __name__ == "__main__":
    main()
