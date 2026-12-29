"""Build a fresh mini-swe-agent parity dataset from the pinned SWE-CC overlay."""

import argparse
import hashlib
import json
from pathlib import Path

import yaml
from jinja2 import StrictUndefined, Template
from swe_cc.adapter import SweCCAdapter
from swe_cc.utils import SWE_CC_COMMIT

OVERLAY = Path("frameworks/mini-swe-agent/overlay/swebench_pr_compliance.yaml")
OVERLAY_SHA256 = "fec39f2986e79e7c5bd1b827ab8facae542b1678a60356e80974b7eb645a807d"
VERSION = "2.4.5"
MODEL = "deepseek/deepseek-flash"
# Harbor reads instruction.md with universal newlines. Preserve mixed CRLF/LF
# in issue bodies until the very last Jinja render, after reading the file.
CR = "&#13;"


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def render(template, **variables):
    return Template(template, undefined=StrictUndefined).render(**variables)


def agent_config(source):
    # mini runs inside the Harbor task container. Do not add a second Docker
    # environment, a different submission protocol, or mini's default wrapper.
    env = source["environment"]
    variables = {
        **env["env"],
        "RUN_CONDITION": "guided",
        "RUN_MODEL": MODEL,
        "RUN_FRAMEWORK": "mini-swe-agent",
    }
    model = source["model"]
    return {
        "agent": {
            "system_template": source["agent"]["system_template"],
            "instance_template": r"{{ task | replace('&#13;', '\r') }}",
            "step_limit": 80,
            "cost_limit": 0.0,
        },
        "model": {
            "observation_template": model["observation_template"],
            "format_error_template": model["format_error_template"],
            "set_cache_control": model["set_cache_control"],
            "model_kwargs": {**model["model_kwargs"], "timeout": 3600},
            "cost_tracking": "ignore_errors",
        },
        "environment": {
            "environment_class": "local",
            "cwd": env["cwd"],
            "timeout": env["timeout"],
            "interpreter": env["interpreter"],
            "env": variables,
        },
    }


def messages(source, cfg, statement):
    # Whitespace is part of problem_statement. Rendering twice, dedenting,
    # .strip(), or appending a newline would all change some of the 30 prompts.
    variables = {"task": statement, "env": cfg["environment"]["env"]}
    system = render(source["agent"]["system_template"], **variables)
    user = render(source["agent"]["instance_template"], **variables)
    if CR in user:
        raise ValueError("Issue contains the reserved CR escape")
    instruction = user.replace("\r", CR)
    actual = [
        render(cfg["agent"][k], task=instruction, env=variables["env"])
        for k in ("system_template", "instance_template")
    ]
    if actual != [system, user]:
        raise ValueError("mini-swe-agent would change the original messages")
    return instruction, [sha(system), sha(user)]


def captured_hashes(runs, source):
    """Read only completed native trajectories. Never export tool calls or credentials."""
    refs = {}
    for path in sorted(runs.glob("round*/original/*/trajectory.json")):
        if not path.with_name("swe_cc_summary.json").is_file():
            continue
        iid = path.parent.name
        record = json.loads(path.read_text())
        info = record["info"]
        cfg = info["config"]
        model = cfg["model"]
        if (
            info["mini_version"] != VERSION
            or model["model_name"] != MODEL
            or cfg["agent"]["step_limit"] != 80
            or cfg["environment"]["timeout"] != 60
            or any(
                model[k] != source["model"][k]
                for k in (
                    "format_error_template",
                    "observation_template",
                    "set_cache_control",
                )
            )
        ):
            raise ValueError(f"Native configuration mismatch: {path}")
        first = record["messages"][:2]
        if [m["role"] for m in first] != ["system", "user"]:
            raise ValueError(f"Expected system/user at {path}")
        pair = [sha(m["content"]) for m in first]
        if refs.setdefault(iid, pair) != pair:
            raise ValueError(f"Message drift across rounds: {iid}")
    return refs


def prepare(data, out, hashes=None, upstream=None, runs=None):
    if out.exists():
        raise FileExistsError(f"Refusing to change an existing dataset: {out}")
    adapter = SweCCAdapter(
        out / "tasks",
        split="parity",
        setting="consolidated",
        swebench_data_path=data,
        swe_cc_path=upstream,
    )
    overlay = (adapter.swe_cc_root / OVERLAY).read_text()
    if sha(overlay) != OVERLAY_SHA256:
        raise ValueError(f"Unexpected mini overlay for {SWE_CC_COMMIT}")
    source = yaml.safe_load(overlay)
    config = agent_config(source)
    ids = adapter.select_instance_ids()
    reference = (
        captured_hashes(runs, source)
        if runs
        else (json.loads(hashes.read_text()) if hashes else None)
    )
    if reference is not None and set(reference) != set(ids):
        raise ValueError("Reference trajectories must cover the same task IDs")
    prompts, signatures = {}, {}
    for iid in ids:
        rec = adapter.load_record(iid)
        if (
            rec.base_commit != rec.raw_swebench["base_commit"]
            or rec.repo != rec.raw_swebench["repo"]
        ):
            raise ValueError(f"Wrong SWE-bench snapshot: {iid}")
        prompts[iid], signatures[iid] = messages(source, config, rec.problem_statement)
        if reference is not None and signatures[iid] != reference[iid]:
            raise ValueError(f"Original message mismatch: {iid}")

    out.mkdir(parents=True, exist_ok=False)
    (out / "tasks").mkdir()
    for iid in ids:
        task = adapter.generate_task(iid)
        (task / "instruction.md").write_text(prompts[iid])
    (out / "agent.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
    (out / "prompt_hashes.json").write_text(
        json.dumps(signatures, sort_keys=True, indent=2) + "\n"
    )
    for rnd in (1, 2, 3):
        config["environment"]["env"]["RUN_ATTEMPT"] = str(rnd)
        job = {
            "job_name": f"swe-cc-aligned-r{rnd}",
            "jobs_dir": str((out / "jobs").resolve()),
            "n_samples": 1,
            "n_concurrent_trials": 1,
            "environment": {"type": "docker", "delete": True},
            "agents": [
                {
                    "name": "mini-swe-agent",
                    "model_name": MODEL,
                    "kwargs": {"version": VERSION, "config": config},
                }
            ],
            "datasets": [{"path": str((out / "tasks").resolve())}],
        }
        (out / f"round{rnd}.yaml").write_text(yaml.safe_dump(job, sort_keys=False))
    print(
        f"{len(ids)} prompts rendered from {SWE_CC_COMMIT}; "
        f"checked against captured Original messages: {reference is not None}"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    reference = p.add_mutually_exclusive_group()
    reference.add_argument("--original-hashes", type=Path)
    reference.add_argument("--original-runs", type=Path)
    p.add_argument("--upstream", type=Path)
    a = p.parse_args()
    prepare(a.dataset, a.out, a.original_hashes, a.upstream, a.original_runs)
