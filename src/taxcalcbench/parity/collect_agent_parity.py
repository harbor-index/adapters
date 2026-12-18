#!/usr/bin/env python3
"""Compare CLI-agent runs of TaxCalcBench: the benchmark's fork vs. Harbor.

    python parity/collect_agent_parity.py --cases parity/full_cases.txt \\
        --original <fork>/jobs/codex-run1 --original <fork>/jobs/codex-run2 ... \\
        --harbor jobs/codex-run1,jobs/codex-run1-retry --harbor jobs/codex-run2 ...

One ``--original`` is one run of the fork's ``agents/`` runner (a folder with
``results.json``), plus the folders of its retries, comma-separated. One
``--harbor`` is one Harbor run: a job folder, plus the job folders of its
retries, comma-separated.

Which attempts count (the same rule on both sides):

- An attempt counts when the agent ran and the answer file was scored. A
  missing answer file counts: it is scored as an empty answer.
- The time limit, a plain non-zero exit, an exhausted context or output limit
  and a refusal are results of the agent and count.
- Anything else that went wrong (sandbox, install, API, network, scorer, a
  step before the agent's launch, collecting the answer file) leaves the
  attempt without a score. The case is run again and its first counted attempt
  is used.

The agent's failures are sorted by Harbor's own error patterns
(``BaseInstalledAgent.ERROR_PATTERNS``, copied unchanged into the fork's
``agents/error_patterns.py``). One API failure that no pattern names is also
left without a score: the model relay rejecting the agent's own reasoning
items, where Codex's transcript ends in ``turn.failed`` with the error code
``invalid_encrypted_content``. Any other non-zero exit counts, on both sides
alike.

All runs must share one agent version, model, agent settings and sandbox type,
and the agent must have reached only the model endpoint on both sides (the
fork's runs record `"network": "model-host-only"`; Harbor jobs must not add
hosts with --allow-agent-host or --allow-environment-host). The metrics block
(--json) is written only when every check passes.

Prints the four benchmark numbers per run, mean ± sample SEM per side, and
whether the two sides' run ranges overlap (the Harbor parity criterion).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

# Failures that are a result of the agent; the answer file is scored as it is.
COUNTED_FAILURES = frozenset({
    "AgentTimeoutError",
    "NonZeroAgentExitCodeError",
    "ContextWindowExceededError",
    "OutputTokenExceededError",
    "AgentSafetyRefusalError",
})
# A non-zero exit counts only when it is the agent's own launch that failed.
LAUNCH_MARKS = ("codex exec ", "--output-format=stream-json")
ANSWER_DIR = "/app/output"
# The model relay's failure that ends Codex's turn: an API failure, left without a score.
RELAY_FAILURE_CODE = "invalid_encrypted_content"
RELAY_FAILURE = f"API relay failure ({RELAY_FAILURE_CODE})"
METRICS = (
    ("strict", "Strictly correct returns (%)"),
    ("by_line", "Correct by line (%)"),
    ("lenient_strict", "Lenient correct returns (%)"),
    ("lenient_by_line", "Correct by line, lenient (%)"),
)
SCORE_KEYS = {
    "strict": "strictly_correct_return",
    "by_line": "correct_by_line_score",
    "lenient_strict": "lenient_correct_return",
    "lenient_by_line": "lenient_correct_by_line_score",
}


def read_cases(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [line.split()[0] for line in lines if line.strip() and not line.startswith("#")]


def _case_score(source: dict) -> dict:
    score = {}
    for metric, key in SCORE_KEYS.items():
        value = source[key]
        if metric in ("strict", "lenient_strict"):
            if not isinstance(value, bool):
                raise ValueError(f"{key} is not true/false: {value!r}")
            score[metric] = 100.0 if value else 0.0
        else:
            if not isinstance(value, (int, float)) or not 0 <= value <= 1:
                raise ValueError(f"{key} is not a fraction: {value!r}")
            score[metric] = 100.0 * value
    return score


def relay_failed(transcript: Path) -> bool:
    """True when Codex's transcript (``codex exec --json``) ends in a relay failure."""
    try:
        lines = [line for line in transcript.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
        last = json.loads(lines[-1])
    except (OSError, IndexError, json.JSONDecodeError):
        return False
    return (isinstance(last, dict) and last.get("type") == "turn.failed"
            and RELAY_FAILURE_CODE in json.dumps(last.get("error")))


def original_run(run_dirs: Path | list[Path]) -> dict:
    """Scores of one run of the fork's runner (a run folder and its retries): case id -> the four numbers."""
    if isinstance(run_dirs, Path):
        run_dirs = [run_dirs]
    scored: dict[str, dict] = {}
    not_counted: list[str] = []
    no_answer: list[str] = []
    headers = []
    for run_dir in run_dirs:
        results = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
        headers.append(results)
        in_this_folder: set[str] = set()
        for record in results["records"]:
            case_id = record["case_id"]
            if not record["scored"]:
                not_counted.append(f"{case_id}: {record['outcome']} ({record.get('failure') or 'no name'})")
                continue
            if record.get("outcome") == "agent_error" and relay_failed(run_dir / case_id / "agent" / "codex.txt"):
                not_counted.append(f"{case_id}: {RELAY_FAILURE}")
                continue
            if case_id in in_this_folder:
                raise SystemExit(f"{run_dir}: two counted attempts for {case_id}")
            in_this_folder.add(case_id)
            if case_id in scored:
                continue  # an earlier folder already has this case's counted attempt
            scored[case_id] = _case_score(record)
            if not record["answer_found"]:
                no_answer.append(case_id)
    results = headers[0]
    for other in headers[1:]:
        for key in ("agent", "model", "environment", "network"):
            if other.get(key) != results.get(key):
                raise SystemExit(f"{run_dirs[0]}: the run and its retries differ in {key}")
        if (other.get("settings") or {}) != (results.get("settings") or {}):
            raise SystemExit(f"{run_dirs[0]}: the run and its retries were run with different settings")
    return {
        "name": "+".join(d.name for d in run_dirs),
        "agent": results["agent"],
        "model": results["model"],
        "settings": results.get("settings") or {},
        "environment": results.get("environment"),
        "network": results.get("network"),
        "scored": scored,
        "not_counted": not_counted,
        "no_answer": no_answer,
    }


def harbor_trial(trial_dir: Path) -> tuple[str, str, dict | None, str, dict]:
    """``(case id, start time, score or None, why not counted, identity)`` of one Harbor trial."""
    result = json.loads((trial_dir / "result.json").read_text(encoding="utf-8"))
    case_id = result["task_name"].split("__")[-1]
    started = result.get("started_at") or ""
    info = result.get("agent_info") or {}
    model = info.get("model_info") or {}
    identity = {"agent": f"{info.get('name')}@{info.get('version')}", "model": model.get("name")}
    exception = result.get("exception_info")
    if exception is not None:
        kind = exception.get("exception_type")
        if kind not in COUNTED_FAILURES:
            return case_id, started, None, str(kind), identity
        message = exception.get("exception_message") or ""
        if kind == "NonZeroAgentExitCodeError" and not any(mark in message for mark in LAUNCH_MARKS):
            return case_id, started, None, "a step before the agent's launch failed", identity
        if kind == "NonZeroAgentExitCodeError" and relay_failed(trial_dir / "agent" / "codex.txt"):
            return case_id, started, None, RELAY_FAILURE, identity
    if result.get("agent_execution") is None:
        return case_id, started, None, "the agent did not run", identity
    manifest_path = trial_dir / "artifacts" / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        collected = any(e.get("source") == ANSWER_DIR and e.get("status") == "ok" for e in manifest)
    except (OSError, json.JSONDecodeError):
        collected = False
    if not collected:
        return case_id, started, None, "the answer folder was not collected from the sandbox", identity
    score_path = trial_dir / "verifier" / "score.json"
    if not score_path.is_file():
        return case_id, started, None, "no score from the scorer", identity
    score = json.loads(score_path.read_text(encoding="utf-8"))
    out = _case_score(score)
    out["answer_found"] = bool(score.get("output_found"))
    reward = ((result.get("verifier_result") or {}).get("rewards") or {}).get("reward")
    if reward is None or (reward == 1) != (out["strict"] == 100.0 and out["answer_found"]):
        return case_id, started, None, "reward and score file disagree", identity
    return case_id, started, out, "", identity


def harbor_run(job_dirs: list[Path]) -> dict:
    """Scores of one Harbor run (a job and its retries): each case's first counted trial."""
    trials = []
    for job_dir in job_dirs:
        for result_path in sorted(job_dir.glob("*/result.json")):
            trials.append(harbor_trial(result_path.parent))
    trials.sort(key=lambda t: t[1])
    scored: dict[str, dict] = {}
    not_counted: list[str] = []
    identities = set()
    for case_id, _, score, why, identity in trials:
        identities.add((identity["agent"], identity["model"]))
        if score is None:
            not_counted.append(f"{case_id}: {why}")
        elif case_id not in scored:
            scored[case_id] = score
    if len(identities) > 1:
        raise SystemExit(f"{job_dirs[0]}: trials of more than one agent or model: {sorted(identities)}")
    agent, model = next(iter(identities)) if identities else (None, None)
    configs = []
    for job_dir in job_dirs:
        config = json.loads((job_dir / "config.json").read_text(encoding="utf-8"))
        kwargs = dict(config["agents"][0].get("kwargs") or {})
        kwargs.pop("version", None)
        # The install time limit is left out: an install that runs out of time
        # leaves the attempt without a score on both sides, so it cannot move a score.
        multipliers = {k: v for k, v in config.items()
                       if k.endswith("timeout_multiplier") and k != "agent_setup_timeout_multiplier"
                       and v not in (None, 1, 1.0)}
        environment_hosts = (config.get("environment") or {}).get("extra_allowed_hosts") or []
        agent_hosts = config["agents"][0].get("extra_allowed_hosts") or []
        extra_hosts = sorted({*environment_hosts, *agent_hosts})
        if extra_hosts:
            raise SystemExit(f"{job_dir}: the agent could also reach {', '.join(extra_hosts)}")
        configs.append((kwargs, (config.get("environment") or {}).get("type"), multipliers))
    if any(c != configs[0] for c in configs):
        raise SystemExit(f"{job_dirs[0]}: the job and its retries were run with different settings")
    return {
        "name": "+".join(d.name for d in job_dirs),
        "agent": agent,
        "model": model,
        "settings": configs[0][0],
        "environment": configs[0][1],
        "network": "model-host-only",
        "timeout_multipliers": configs[0][2],
        "scored": scored,
        "not_counted": not_counted,
        "no_answer": [c for c, s in scored.items() if not s["answer_found"]],
    }


def run_metrics(run: dict, cases: list[str]) -> dict[str, float] | None:
    """The four numbers of one run over ``cases``; None unless every case has a score."""
    if any(case not in run["scored"] for case in cases):
        return None
    return {m: sum(run["scored"][c][m] for c in cases) / len(cases) for m, _ in METRICS}


def mean_sem(values: list[float]) -> tuple[float, float | None]:
    """Mean and sample SEM = sqrt(sum((x - mean)^2) / (n (n - 1)))."""
    n = len(values)
    mean = sum(values) / n
    if n < 2:
        return mean, None
    return mean, math.sqrt(sum((x - mean) ** 2 for x in values) / (n * (n - 1)))


# Two-sided 95% t quantiles for 1-30 degrees of freedom.
T95 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160,
       2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056,
       2.052, 2.048, 2.045, 2.042)


def paired_interval(runs_a: list[dict], runs_b: list[dict], cases: list[str], metric: str) -> tuple[float, float, float]:
    """95% t-interval for the mean per-case gap (side b minus side a).

    Each case's score is first averaged over that side's runs; the gap is
    taken per case. This tells how large a systematic difference the sample
    can rule out. It is shown for information; the parity check is the overlap.
    """
    gaps = [sum(r["scored"][c][metric] for r in runs_b) / len(runs_b)
            - sum(r["scored"][c][metric] for r in runs_a) / len(runs_a) for c in cases]
    mean, sem = mean_sem(gaps)
    t = T95[len(gaps) - 2] if len(gaps) - 1 <= len(T95) else 1.96
    return mean, mean - t * sem, mean + t * sem


def ranges_overlap(a: list[float], b: list[float]) -> bool:
    return max(a) >= min(b) and max(b) >= min(a)


def fmt(pair: tuple[float, float | None]) -> str:
    mean, sem = pair
    return f"{mean:.2f} ± {sem:.4f}" if sem is not None else f"{mean:.2f} (one run)"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", type=Path, required=True, help="Case list (first column: case id)")
    parser.add_argument("--original", action="append", default=[], help="run dir[,retry run dir...]")
    parser.add_argument("--harbor", action="append", default=[], help="job dir[,retry job dir...]")
    parser.add_argument("--json", type=Path, help="Write the metrics block for parity_experiment.json")
    args = parser.parse_args()

    cases = read_cases(args.cases)
    sides = {
        "original": [original_run([Path(p) for p in spec.split(",")]) for spec in args.original],
        "harbor": [harbor_run([Path(p) for p in spec.split(",")]) for spec in args.harbor],
    }
    complete = True
    values: dict[str, dict[str, list[float]]] = {side: {m: [] for m, _ in METRICS} for side in sides}
    identities = set()
    setups = set()
    # Within one side every run must record the same settings: a setting that one run
    # omits and another sets is a conflict, and would otherwise drop out of the comparison below.
    for side, runs in sides.items():
        recorded = sorted({json.dumps(run["settings"], sort_keys=True) for run in runs})
        if len(recorded) > 1:
            complete = False
            print(f"{side:8s} runs do not record the same agent settings: {recorded}")
    # The fork's runner records more settings than the Harbor config names; across sides compare the shared ones.
    all_runs = [run for runs in sides.values() for run in runs]
    shared = sorted(set.intersection(*(set(run["settings"]) for run in all_runs))) if all_runs else []
    for side, runs in sides.items():
        for run in runs:
            identities.add((run["agent"], (run["model"] or "").split("/")[-1]))
            setups.add((run["environment"], json.dumps({k: run["settings"][k] for k in shared}, sort_keys=True)))
            if run.get("network") != "model-host-only":
                complete = False
                print(f"{side:8s} {run['name']}: not limited to the model endpoint (network: {run.get('network')})")
            if run.get("timeout_multipliers"):
                complete = False
                print(f"{side:8s} {run['name']}: run with changed time limits {run['timeout_multipliers']}")
            metrics = run_metrics(run, cases)
            missing = [c for c in cases if c not in run["scored"]]
            extra = sorted(set(run["scored"]) - set(cases))
            line = f"{side:8s} {run['name']}: {len(cases) - len(missing)}/{len(cases)} cases"
            if metrics:
                line += "  " + "  ".join(f"{m}={metrics[m]:.2f}" for m, _ in METRICS)
                for m, _ in METRICS:
                    values[side][m].append(metrics[m])
            else:
                complete = False
                line += f"  NOT COMPLETE, without a score: {', '.join(missing)}"
            print(line)
            if extra:
                print(f"         not in the case list, left out: {', '.join(extra)}")
            if run["no_answer"]:
                print(f"         no answer file, scored as empty: {', '.join(sorted(run['no_answer']))}")
            for item in run["not_counted"]:
                print(f"         attempt not counted: {item}")
    if len(identities) > 1:
        complete = False
        print(f"\nThe runs do not share one agent and model: {sorted(identities)}")
    if len(setups) > 1:
        complete = False
        print(f"\nThe runs do not share one sandbox type and agent settings: {sorted(setups)}")

    block = []
    print()
    for metric, label in METRICS:
        orig, harbor = values["original"][metric], values["harbor"][metric]
        if not orig or not harbor:
            print(f"{label}: needs a complete run on both sides")
            complete = False
            continue
        overlap = ranges_overlap(orig, harbor)
        complete = complete and overlap
        print(f"{label}: original {fmt(mean_sem(orig))} | harbor {fmt(mean_sem(harbor))} | "
              f"ranges {'overlap' if overlap else 'DO NOT OVERLAP'}")
        block.append({
            "benchmark_name": "TaxCalcBench",
            "metric": label,
            "original": fmt(mean_sem(orig)),
            "harbor": fmt(mean_sem(harbor)),
            "original_runs": [round(x, 4) for x in orig],
            "harbor_runs": [round(x, 4) for x in harbor],
        })
    if complete and len(cases) > 1:
        print("\nPer-case gap, Harbor minus original (mean and 95% t-interval over cases):")
        for metric, label in METRICS:
            mean, low, high = paired_interval(sides["original"], sides["harbor"], cases, metric)
            print(f"  {label}: {mean:+.2f} [{low:+.2f}, {high:+.2f}]")
    if args.json and complete:
        args.json.write_text(json.dumps(block, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    sys.exit(0 if complete else 1)


if __name__ == "__main__":
    main()
