"""Run paired native GeoProbe episodes or audit their results in local Docker."""

import argparse
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import time
import tomllib
from urllib.parse import urlsplit
from uuid import uuid4

from geoprobe.metric import aggregate
from geoprobe.public_runner import submission_from_report
from geoprobe.rewards import encode_metrics
from geoprobe.selection import select_split
from geoprobe.sources import ARENA_COMMIT, DATASET_COMMIT, HARBOR_COMMIT, load_cases

SIDES = ("original", "harbor")
STAGES = ("sanity", "round-1", "round-2", "round-3")
FIXTURE_MODEL = "offline-contract-fixture"
SETTINGS = {"LLM_TEMPERATURE": "0", "LLM_MAX_TOKENS": "4096", "LLM_REQUEST_TIMEOUT_SECONDS": "120"}
RATES = ("LLM_INPUT_COST_PER_MILLION", "LLM_OUTPUT_COST_PER_MILLION")
STAGE_FIELDS = {"stage", "task_ids", "primary_metrics"}
SCRIPTS = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_text())


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


def command(args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


@contextmanager
def docker_network(args):
    if args.docker_network:
        internal = command(["docker", "network", "inspect", "--format", "{{.Internal}}", args.docker_network])
        if (internal == "true") != args.fixture:
            raise ValueError("Use an internal Docker network for fixtures and an online network for live runs")
        yield args.docker_network
        return
    if not args.fixture and not args.docker_subnet:
        yield None
        return
    name = f"geoprobe-parity-{uuid4().hex[:12]}"
    create = ["docker", "network", "create"]
    if args.fixture:
        create.append("--internal")
    if args.docker_subnet:
        create += ["--subnet", args.docker_subnet]
    command([*create, name])
    try:
        yield name
    finally:
        command(["docker", "network", "rm", name])


@contextmanager
def fixture_provider(network, image, task, folder):
    if network is None:
        yield
        return
    name = f"{network}-model"
    cid = command(["docker", "run", "-d", "--rm", "--network", network,
                   "--network-alias", "geoprobe-fixture", "--name", name,
                   "-v", f"{SCRIPTS / 'check_native_transport.py'}:/fixture.py:ro",
                   "-v", f"{task / 'solution/answer.json'}:/fixture.json:ro",
                   image, "python", "-u", "/fixture.py", "--serve-only", "--port", "8123"])
    try:
        for _ in range(50):
            if "provider ready" in command(["docker", "logs", cid], stderr=subprocess.STDOUT):
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("The isolated fixture did not start")
        yield
    finally:
        log = subprocess.run(["docker", "logs", cid], capture_output=True, text=True)
        (folder / "fixture.log").write_text(log.stdout + log.stderr)
        subprocess.run(["docker", "rm", "-f", cid], stdout=subprocess.DEVNULL, check=True)


def original_episode(image, case, data, folder, network, env):
    name = f"geoprobe-original-{uuid4().hex[:12]}"
    args = ["docker", "run", "--rm", "--name", name, "--cpus", "1", "--memory", "2048m"]
    if network:
        args += ["--network", network]
    for key in env:
        args += ["-e", key]
    args += ["-v", f"{data}:/geoprobe-input:ro", "-v", f"{folder}:/logs/agent/native",
             image, "python", "/opt/arena/scripts/run_w1_native_case.py",
             "--benchmark", case["benchmark"], "--sample-id", case["sample_id"],
             "--data-root", "/geoprobe-input", "--executor", "openai-compatible",
             "--model", env["LLM_MODEL"], "--max-agent-iterations", "12",
             "--repl-sandbox", "auto" if env["LLM_MODEL"] == FIXTURE_MODEL else "required",
             "--max-total-tokens", "120000", "--max-agent-attempts", "1",
             "--llm-num-retries", "0", "--output", "/logs/agent/native/runtime-report.json",
             "--agent-trace-root", "/logs/agent/native/episode"]
    with (folder / "runner.log").open("w") as log:
        try:
            subprocess.run(args, env=os.environ | env, stdout=log, stderr=subprocess.STDOUT, timeout=990)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            subprocess.run(["docker", "rm", "-f", name], stdout=log, stderr=subprocess.STDOUT)
            raise
    report = read(folder / "runtime-report.json")
    native = report.get("native_result")
    if native and report.get("outcome") in {"success", "scored", "task_failure"}:
        metrics = native["metrics"]
    else:
        # The same failure classification as the Harbor wrapper. Preserve agent failures as zero coverage.
        submission_from_report(report)
        metrics = {"submission_valid": False}
    return report, encode_metrics(case, metrics)


def harbor_episode(task, folder, network, env):
    fixture = env["LLM_MODEL"] == FIXTURE_MODEL
    if fixture:
        # An internal Docker network enforces isolation for the zero-cost fixture
        # even on engines that cannot implement Harbor's dynamic nftables policy.
        # The separate verifier already uses network_mode: none in its Compose file.
        if not network or command(["docker", "network", "inspect", "--format", "{{.Internal}}", network]) != "true":
            raise ValueError("The offline fixture requires an internal Docker network")
        fixture_task = folder / "fixture-task"
        shutil.copytree(task, fixture_task)
        task = fixture_task
        config_path = task / "task.toml"
        config_path.write_text(config_path.read_text().replace('network_mode = "allowlist"\nallowed_hosts = []\n', '')
                               .replace('network_mode = "no-network"\n', ''))
    config = {
        "job_name": "trial", "jobs_dir": str(folder), "tasks": [{"path": str(task)}],
        "agents": [{"import_path": "geoprobe.agent:GeoProbeNativeAgent", "model_name": env["LLM_MODEL"],
                    "env": {key: "${" + key + "}" for key in env if key != "LLM_MODEL"}}],
        "environment": {"type": "docker", "delete": True},
        "orchestrator": {"type": "local", "n_concurrent_trials": 1},
    }
    if not fixture:
        config["agents"][0]["extra_allowed_hosts"] = [urlsplit(env["LLM_BASE_URL"]).hostname]
    if network:
        compose = folder / "network.yaml"
        compose.write_text(f"networks:\n  default:\n    external: true\n    name: {network}\n")
        config["environment"]["extra_docker_compose"] = [str(compose)]
    config_path = folder / "job.json"
    save(config_path, config)
    harbor = Path(sys.executable).parent / "harbor"
    with (folder / "runner.log").open("w") as log:
        subprocess.run([str(harbor), "run", "-c", str(config_path)], env=os.environ | env,
                       stdout=log, stderr=subprocess.STDOUT, timeout=2400, check=True)
    result, = (folder / "trial").glob("*/result.json")
    trial = read(result)
    if trial.get("exception_info"):
        raise RuntimeError(trial["exception_info"]["exception_type"])
    metrics = trial["verifier_result"]["rewards"]
    return read(result.parent / "agent/native-runtime-report.json"), metrics


def cost(report, fixture):
    if fixture:
        return 0.0
    usage = report.get("llm_usage", {})
    amount = usage.get("accumulated_cost")
    if not (usage.get("provider_usage_available") is True
            and usage.get("all_transport_usage_known") is True and usage.get("cost_available") is True
            and type(amount) in (int, float) and math.isfinite(amount) and amount >= 0):
        raise RuntimeError("Usage or cost is unavailable")
    return amount


def require_live_sandbox(image):
    """Probe the pinned upstream's required bubblewrap backend before any paid episode."""
    subprocess.run(["docker", "run", "--rm", "--network", "none", image,
                    "bwrap", "--ro-bind", "/", "/", "--unshare-net", "--", "/bin/true"],
                   check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def task_index(root, cases):
    tasks = {}
    for source in root.glob("*/geoprobe-source.json"):
        meta = read(source)
        sample = meta["sample_id"]
        if sample in tasks or meta.get("dataset_commit") != DATASET_COMMIT or meta.get("arena_commit") != ARENA_COMMIT:
            raise ValueError(f"Duplicated task or incorrect source revision in {source}")
        config = tomllib.loads((source.parent / "task.toml").read_text())
        if (config["agent"].get("network_mode") != "allowlist" or config["agent"].get("allowed_hosts") != []
                or config["verifier"].get("network_mode") != "no-network"):
            raise ValueError(f"Regenerate {source.parent} with the restricted phase network policies")
        tasks[sample] = source.parent
    if set(tasks) != {case["sample_id"] for case in cases}:
        raise ValueError("Generated task directory must exactly match the chosen split")
    return tasks


def run(args):
    args.data = args.data.resolve()
    root = args.output.resolve()
    split = "sanity" if args.stage == "sanity" else "parity"
    cases = select_split(load_cases(args.data), split)
    tasks = task_index(args.tasks.resolve(), cases)
    if args.fixture and args.stage != "sanity":
        raise ValueError("The offline fixture is for sanity only")
    model = FIXTURE_MODEL if args.fixture else args.model
    manifest = {"stage": args.stage, "model": model, "fixture": args.fixture, "arena_commit": ARENA_COMMIT,
                "dataset_commit": DATASET_COMMIT, "harbor_commit": HARBOR_COMMIT,
                "task_ids": [case["sample_id"] for case in cases], "settings": SETTINGS,
                "repl_sandbox": "auto" if args.fixture else "required",
                "primary_metrics": sorted({f"{c['benchmark']}__{c['primary_metric']}" for c in cases}),
                "docker_network": args.docker_network, "docker_subnet": args.docker_subnet}
    if not args.execute:
        print(json.dumps(manifest, indent=2))
        return
    if not args.fixture and (not model or model == FIXTURE_MODEL or args.pause_at is None):
        raise ValueError("Live runs require the approved --model and a positive --pause-at USD")
    env = SETTINGS | {"LLM_MODEL": model}
    if args.fixture:
        env |= {"LLM_API_KEY": "offline-fixture", "LLM_BASE_URL": "http://geoprobe-fixture:8123/v1"}
    else:
        env |= {key: os.environ[key] for key in ("LLM_API_KEY", "LLM_BASE_URL", *RATES)}
        endpoint = urlsplit(env["LLM_BASE_URL"])
        if (not env["LLM_API_KEY"] or endpoint.scheme != "https" or not endpoint.hostname
                or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment):
            raise ValueError("Provide the approved HTTPS model endpoint and pass credentials only through the API key")
        rates = {key: float(env[key]) for key in RATES}
        if not all(math.isfinite(value) and value >= 0 for value in rates.values()):
            raise ValueError("Provide finite nonnegative provider rates")
        if not math.isfinite(args.pause_at) or args.pause_at <= 0:
            raise ValueError("Set a positive finite spending threshold")
        manifest |= {"endpoint": env["LLM_BASE_URL"], "rates_usd_per_million": rates}
    total_cost = 0.0
    for prior in STAGES[:STAGES.index(args.stage)]:
        previous = read(root / prior / "result.json")
        prior_config = {k: v for k, v in previous["config"].items() if k not in STAGE_FIELDS}
        current_config = {k: v for k, v in manifest.items() if k not in STAGE_FIELDS}
        if prior_config != current_config or not previous["complete"]:
            raise RuntimeError(f"{prior} must complete with the same model and settings")
        total_cost += previous["stage_cost_usd"]
    stage = root / args.stage
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    stage.mkdir(mode=0o700)
    save(stage / "config.json", manifest)
    rows = []
    start_cost = total_cost
    with docker_network(args) as network:
        for case in cases:
            sample = case["sample_id"]
            task = tasks[sample]
            image = command(["docker", "build", "-q", str(task / "environment")], timeout=1200)
            revision = command(["docker", "run", "--rm", "--network", "none", image,
                                "git", "-C", "/opt/arena", "rev-parse", "HEAD"])
            if revision != ARENA_COMMIT:
                raise ValueError("Unexpected native runtime source revision")
            if not args.fixture:
                require_live_sandbox(image)
            for side in SIDES:
                if not args.fixture and total_cost >= args.pause_at:
                    raise RuntimeError("Measured spend reached the pause threshold")
                folder = stage / task.name / side
                folder.mkdir(mode=0o700, parents=True)
                attempt = {"side": side, "task": sample, "original_image": image, "status": "started"}
                save(folder / "attempt.json", attempt)
                try:
                    with fixture_provider(network if args.fixture else None, image, task, folder):
                        report, rewards = (original_episode(image, case, args.data, folder, network, env)
                                           if side == "original" else harbor_episode(task, folder, network, env))
                    usage = report.get("llm_usage", {})
                    attempt["usage"] = {key: usage.get(key) for key in (
                        "usage_mode", "provider_usage_available", "all_transport_usage_known", "cost_available")}
                    amount = cost(report, args.fixture)
                    total_cost += amount
                    events = report.get("event_log_paths") or {}
                    attempt.update(status="complete", cost_usd=amount, rewards=rewards,
                                   sandbox={key: events.get(key) for key in (
                                       "sandbox_backend", "network_isolated",
                                       "author_sandbox_backend", "author_network_isolated",
                                   )})
                    if not args.fixture and not (events.get("network_isolated") is True
                                                 and events.get("sandbox_backend") not in (None, "none")):
                        raise RuntimeError("Live episode did not use the required sandbox")
                except Exception as exc:
                    attempt.update(status="halted", error_type=type(exc).__name__)
                    save(folder / "attempt.json", attempt)
                    raise RuntimeError(f"{sample} {side} halted. Inspect the private logs at {folder}") from None
                save(folder / "attempt.json", attempt)
                rows.append(attempt)
                print(f"{args.stage}: {sample} {side} complete", flush=True)
            if rows[-2]["sandbox"] != rows[-1]["sandbox"]:
                raise RuntimeError(f"Sandbox backend mismatch for {sample}")
            if args.fixture and rows[-2]["rewards"] != rows[-1]["rewards"]:
                raise RuntimeError(f"Offline fixture scoring mismatch for {sample}")
    aggregates = {side: aggregate([a["rewards"] for a in rows if a["side"] == side]) for side in SIDES}
    save(stage / "result.json", {"config": manifest, "complete": True, "stage_cost_usd": total_cost - start_cost,
                                 "runs": aggregates, "attempts": rows})
    print(f"{args.stage}: {len(rows)} attempts recorded, ${total_cost - start_cost:.4f} estimated stage cost")


def summarize(root):
    rounds = [read(root / stage / "result.json") for stage in STAGES[1:]]
    config = rounds[0]["config"]
    settings = {k: v for k, v in config.items() if k != "stage"}
    if config["fixture"] or any(not r["complete"] or {k: v for k, v in r["config"].items()
                                if k != "stage"} != settings for r in rounds):
        raise ValueError("Three complete, matching formal real-model rounds are required")
    coverage = {key.split("__", 1)[0] + "__valid_fraction" for key in config["primary_metrics"]}
    keys = sorted(set(config["primary_metrics"]) | coverage)
    comparisons = {}
    for key in keys:
        scores = {side: [r["runs"][side].get(key) for r in rounds] for side in SIDES}
        denominator = key.replace("__valid_fraction", "__cases") if key in coverage else key + "__n"
        counts = {side: [r["runs"][side].get(denominator, 0) for r in rounds] for side in SIDES}
        if any(value is None for values in scores.values() for value in values):
            comparisons[key] = {"runs": scores, "valid_counts": counts, "ranges_overlap": None}
            continue
        a, b = (scores[side] for side in SIDES)
        comparisons[key] = {
            "runs": scores, "valid_counts": counts,
            "mean": {side: statistics.mean(s) for side, s in scores.items()},
            "sample_sem": {side: statistics.stdev(s) / math.sqrt(len(s)) for side, s in scores.items()},
            "ranges_overlap": max(a) >= min(b) and max(b) >= min(a),
            "paired_run_mse": statistics.mean((x - y) ** 2 for x, y in zip(a, b)),
        }
    return {"config": settings, "formal_cost_usd": sum(r["stage_cost_usd"] for r in rounds),
            "comparisons": comparisons}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    runner = actions.add_parser("run")
    for name in ("data", "tasks", "output"):
        runner.add_argument(f"--{name}", required=True, type=Path)
    runner.add_argument("--stage", required=True, choices=STAGES)
    runner.add_argument("--model", help="Approved model identifier on the chosen provider")
    networking = runner.add_mutually_exclusive_group()
    networking.add_argument("--docker-network", help="Optional existing Docker network shared by both runners")
    networking.add_argument("--docker-subnet", help="Create a temporary shared network on a free local subnet")
    runner.add_argument("--pause-at", type=float, help="Cumulative estimated USD pause threshold")
    runner.add_argument("--execute", action="store_true", help="Execute the selected stage rather than print the plan")
    runner.add_argument("--fixture", action="store_true", help="Use the isolated two-response offline test provider")
    report = actions.add_parser("summarize")
    report.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.action == "run":
        run(args)
    else:
        print(json.dumps(summarize(args.output), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
