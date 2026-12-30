#!/usr/bin/env python3
"""Compare Codex runs of the Last Translation Benchmark: the benchmark's fork vs. Harbor.

From the adapter folder (src/last-translation):

    python3 parity/collect_parity.py --ids parity/parity_ids.txt \\
        --original <fork>/jobs/codex-run1 --original <fork>/jobs/codex-run2 ... \\
        --harbor ../../jobs/codex-run1,../../jobs/codex-run1-retry --harbor ../../jobs/codex-run2 ... \\
        [--json metrics.json] [--accept-judge-rejections]

One ``--original`` is one run of the fork's ``agents/`` runner (a folder with
``run_config.json``, ``results.json`` and one folder per item). One
``--harbor`` is one Harbor run: a job folder, plus the job folders of its retry
jobs, comma-separated, the run's own job first. A later folder only fills items
that have no counted attempt yet.

A Harbor job made by ``harbor jobs regrade`` (the stored answers judged again,
no new agent run) is read together with its source job: whether an attempt
counts, the agent, its settings and its limits come from the source trial, the
verdicts from the regraded one, and both must hold the same answer file, the one
the first judging recorded; an attempt that did not count before the regrade
does not count after it. Per item, the new verdicts of the source job's first
counted attempt are the ones that count, and one scored regrade of it is taken:
a second one, or a regrade on other rules, is refused. The source job must be
at the path the regrade recorded or, in a copy of the run folders, next to the
regrade job.

Metric (upstream scripts/41-score_leaderboard.py): pass rate (%), the share of
the id list's items whose every verification rule passed.

Which attempts count (the same rule on both sides):

- An attempt counts when the agent ran and its answer file was judged. A
  missing or empty answer file counts: every rule fails without a judge call.
- The time limit, a plain non-zero exit of the agent's own launch, an
  exhausted context or output limit and a refusal are results of the agent
  and count, with whatever is in the answer file.
- Anything else (sandbox, install, a step before the launch, an API or
  network failure that Harbor's error patterns name, collecting the answer
  folder, a judge that could not be reached) leaves the attempt without a
  score. The item is run again and its first counted attempt is used.
- The Codex transcript (agent/codex.txt) of each attempt that would count is
  read. The attempt is left without a score, like the failures above, when a
  turn failed and no later turn completed, unless the failure is Codex's
  message for an output limit, an exhausted context or a refusal, or Harbor's
  patterns name it as one of those (a provider, relay or network failure ends
  a turn the same way); when the transcript has no turn end and the attempt
  did not reach the time limit; or when a Codex attempt has no transcript or
  no session id. The report counts the endings per run. Such an item runs
  again: on the Harbor side a later job of the same run takes the trial's
  place; on the fork side, move the case folder out of the run folder and
  start the run again (a folder left inside it keeps its record in
  results.json).

Every counted item is re-checked: each rule verdict must be upstream's
``parse_verdict`` of the judge's reply, an empty translation must fail every
rule without a judge call, the item passes only when all its rules pass, the
judged text is the answer file, and Harbor's reward equals the score file's.

The comparison is complete when both sides have the same number of runs (at
least 2), every run scored every item of the id list, all runs share one Codex
version, model, reasoning effort, judge model, judge API base, upstream commit,
data revision and sandbox type, the agent reached only the model endpoint on
both sides (fork runs record ``"network": "model-host-only"``; Harbor jobs must
not add hosts), no Harbor job changed the agent's time limit (the fork's is
fixed in its code), no Codex session is counted twice, every item was judged on
the same rules everywhere, Harbor ran each item on one set of task files, the
upstream commit is this adapter's, the judge API named one model for every
answered request, the judge endpoint rejected no request (HTTP 400/422; such a
request is a failed rule upstream, but it can also be a judge configuration
failure, so it must be looked at and then accepted with
``--accept-judge-rejections``, which also writes the rejected and total
request counts per run into the metrics block; a run with every request
rejected is never accepted), and no folder is given twice. The metrics block
(``--json``) is written only then. The data revision is recorded by fork runs;
for Harbor jobs it is this adapter's pinned revision.

Prints the pass rate per run, mean ± sample SEM per side
(SEM = sqrt(sum((x - mean)^2) / (n (n - 1)))), whether the two sides' run
ranges overlap (max(A) >= min(B) and max(B) >= min(A), the Harbor parity
criterion), and, for information, a per-item paired 95% t-interval of Harbor
minus original. Exit code 0 when complete and the ranges overlap, else 1.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from last_translation.adapter import read_id_list  # noqa: E402
from last_translation.upstream import HF_REVISION, REJECTED_REPLY, UPSTREAM_COMMIT, parse_verdict  # noqa: E402

# Harbor failures that are a result of the agent; the answer file is judged as it is.
COUNTED_FAILURES = frozenset({
    "AgentTimeoutError",
    "NonZeroAgentExitCodeError",
    "ContextWindowExceededError",
    "OutputTokenExceededError",
    "AgentSafetyRefusalError",
})
# A non-zero exit counts only when it is the agent's own launch that failed.
LAUNCH_MARK = "codex exec "
ANSWER_DIR = "/app/output"
GRADED_ANSWER = Path("artifacts") / "app" / "output" / "translation.txt"
CASE_PREFIX = "ltbv1-"
# What every run must share, on both sides.
IDENTITY = ("agent", "version", "model", "reasoning_effort", "judge_model", "judge_api_base",
            "upstream_commit", "data_revision", "environment")
# What the judge stores about a rejected request (tests/judge.py rejection_error).
REJECTION_FIELDS = ("type", "code", "param", "message", "error_type", "provider_code", "provider_name", "raw")
METRIC = "Pass rate (%)"
# The agent's own record of a counted attempt (Codex `exec --json` events), on both sides.
TRANSCRIPT = Path("agent") / "codex.txt"
# How Codex words a failed turn that is the agent's own result: the message starts with one of these.
AGENT_TURN_FAILURES = (
    ("Incomplete response returned, reason: max_output_tokens", "output limit"),
    ("Incomplete response returned, reason: content_filter", "refusal"),
    ("Codex ran out of room in the model's context window", "context limit"),
)
ENDINGS = ("finished", "output limit", "context limit", "refusal", "unfinished", "failed", "no transcript")
TIME_LIMIT = "AgentTimeoutError"
# Failures Harbor's error patterns name as the agent's own: a turn that failed with one of them is a result.
NAMED_AGENT_FAILURES = frozenset({"ContextWindowExceededError", "OutputTokenExceededError", "AgentSafetyRefusalError"})
BENCHMARK = "Last Translation Benchmark (LTBv1-eval)"


class DataError(Exception):
    """A file that exists but does not hold what the collector expects."""


def _json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DataError(f"{path}: not readable JSON ({exc})") from exc


def read_answer(path: Path) -> tuple[bool, str]:
    """``(found, text)`` of an answer file, read as the Harbor verifier reads it."""
    if not path.is_file():
        return False, ""
    return True, path.read_bytes().decode("utf-8", errors="replace").rstrip("\n")


def agent_ending(transcript: Path) -> tuple[str, str | None]:
    """How a Codex transcript ends, by its turn events, and its (first) session id.

    "finished": the last turn completed. "output limit", "context limit",
    "refusal": it failed with Codex's message for one of these
    (AGENT_TURN_FAILURES). "failed": a turn failed with any other message and no
    later turn completed; a provider, relay or network failure ends a turn this
    way. "unfinished": a turn started and has no end
    (the time limit, or a stop), or there is no turn event. "no transcript": no
    such file, or no event in it.
    """
    if not transcript.is_file():
        return "no transcript", None
    session, state, events = None, None, 0
    for line in transcript.read_bytes().decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            continue
        events += 1
        kind = event["type"]
        if kind == "thread.started" and session is None:
            session = event.get("thread_id")
        elif kind == "turn.completed":
            state = "finished"
        elif kind == "turn.failed":
            error = event.get("error")
            message = error.get("message") if isinstance(error, dict) else None
            state = next((name for text, name in AGENT_TURN_FAILURES
                          if isinstance(message, str) and message.startswith(text)), "failed")
        elif kind == "turn.started" and state != "failed":
            state = "unfinished"
    if not events:
        return "no transcript", None
    return state or "unfinished", session


def ending_objection(ending: str, failure: str | None, agent: str | None, session: str | None) -> str | None:
    """Why an attempt with this transcript ending is no result of the agent; None when it is one.

    ``failure`` is the failure name the runner recorded for the attempt (Harbor's
    exception type; the fork records the same names), None for a normal end.
    """
    if ending == "failed" and failure not in NAMED_AGENT_FAILURES:
        return ("the agent's last turn failed with another message than an output limit, context limit or "
                "refusal (a provider, relay or network failure ends a turn this way)")
    if ending == "unfinished" and failure != TIME_LIMIT:
        return "the agent's transcript has no turn end and the attempt did not reach the time limit"
    if ending == "no transcript" and agent == "codex":
        return "no Codex transcript (agent/codex.txt)"
    if agent == "codex" and not session:
        return "the Codex transcript names no session"
    return None


def check_rules(where: str, translation: str, rules, passed: bool) -> tuple[str, ...]:
    """Re-check one item's per-rule record; return its rule texts."""
    if not isinstance(rules, list) or not rules:
        raise DataError(f"{where}: no per-rule results")
    for r in rules:
        if not isinstance(r, dict) or not isinstance(r.get("rule"), str) or not isinstance(r.get("pass"), bool):
            raise DataError(f"{where}: a rule result has no rule text or no true/false verdict")
        if translation == "":
            if r.get("reply") is not None or r["pass"]:
                raise DataError(f"{where}: an empty translation must fail every rule without a judge call")
        elif r["pass"] != parse_verdict(r.get("reply")):
            raise DataError(f"{where}: verdict {r['pass']} is not upstream's reading of reply {r.get('reply')!r}")
        if translation != "":
            if "rejected_status" not in r:
                raise DataError(f"{where}: a judged rule does not record whether the judge endpoint rejected the request")
            if r["rejected_status"] is not None and (r["pass"] or r.get("reply") != REJECTED_REPLY):
                raise DataError(f"{where}: a judge request the endpoint rejected must be a failed rule "
                                f"with the reply {REJECTED_REPLY!r}")
    if passed != all(r["pass"] for r in rules):
        raise DataError(f"{where}: the item verdict disagrees with its rule verdicts")
    return tuple(r["rule"] for r in rules)


def _count_judge_requests(run: dict, item: int, judged: list) -> None:
    """One counted item's judge requests (the rules of a non-empty answer, after check_rules):
    which the endpoint rejected (HTTP 400/422), and whether the API named the model of the others."""
    run["judge_requests"] += len(judged)
    rejected = [r["rejected_status"] for r in judged if r["rejected_status"] is not None]
    if rejected:
        run["judge_rejected"][item] = rejected
    for r in judged:
        if r["rejected_status"] is not None:
            # what the endpoint said, as the judge stored it (without keys)
            err = r.get("rejected_error")
            said = ", ".join(f"{k} {err[k]!r}" for k in REJECTION_FIELDS
                             if err.get(k)) if isinstance(err, dict) else ""
            kind = f"HTTP {r['rejected_status']}: {said or 'no error text recorded'}"
            run["judge_rejection_kinds"][kind] = run["judge_rejection_kinds"].get(kind, 0) + 1
    if any(r["rejected_status"] is None and not r.get("served_model") for r in judged):
        run["no_served_model"].append(item)
    # an answered request whose reply is empty or upstream's stand-in for a degenerate one: a failed rule upstream
    unusable = sum(r["rejected_status"] is None and str(r.get("reply") or "").strip().strip('"') in ("", REJECTED_REPLY)
                   for r in judged)
    if unusable:
        run["judge_no_verdict"][item] = unusable


def _judge_identity(report: dict) -> dict:
    return {k: report.get(k) for k in ("judge_model", "judge_api_base", "upstream_commit")}


def _item_of_case(case_id: str) -> int:
    if not case_id.startswith(CASE_PREFIX) or not case_id[len(CASE_PREFIX):].isdigit():
        raise DataError(f"case id {case_id!r} is not ltbv1-<id>")
    return int(case_id[len(CASE_PREFIX):])


def _new_run(name: str, folders: list[Path]) -> dict:
    return {"name": name, "folders": [str(f.resolve()) for f in folders], "scored": {}, "rules": {},
            "no_answer": [], "not_counted": [], "extra": set(), "identities": set(), "judge_served": set(),
            "judge_requests": 0, "judge_rejected": {}, "judge_rejection_kinds": {}, "no_served_model": [],
            "checksums": {}, "trial_ids": [], "problems": [], "notes": [], "endings": {}, "sessions": [],
            "judge_no_verdict": {}}


def _add_identity(run: dict, identity: dict) -> None:
    identity = dict(identity)
    if isinstance(identity.get("model"), str):
        identity["model"] = identity["model"].split("/")[-1]  # "openai/<model>" names the same model
    run["identities"].add(tuple((k, identity.get(k)) for k in IDENTITY))


# --------------------------------------------------------------- original side
def original_run(run_dir: Path, ids: list[int]) -> dict:
    """One run of the fork's runner: item -> pass/fail of its counted attempt."""
    run = _new_run(run_dir.name, [run_dir])
    config = _json(run_dir / "run_config.json")
    results_path = run_dir / "results.json"
    if not results_path.is_file():
        raise DataError(f"{run_dir}: no results.json (the run has not finished)")
    results = _json(results_path)
    run["network"] = config.get("network")
    base = {k: config.get(k) for k in IDENTITY}
    wanted = set(ids)
    for record in results.get("records") or []:
        item = _item_of_case(record["case_id"])
        if item not in wanted:
            run["extra"].add(item)
            continue
        if not record.get("scored"):
            run["not_counted"].append(f"{item}: {record.get('outcome')} ({record.get('failure') or 'no name'})")
            continue
        case_dir = run_dir / record["case_id"]
        ending, session = agent_ending(case_dir / TRANSCRIPT)
        objection = ending_objection(ending, record.get("failure"), config.get("agent"), session)
        if objection:
            run["not_counted"].append(f"{item}: {objection}")
            continue
        if item in run["scored"]:
            raise DataError(f"{run_dir}: two counted attempts for item {item}")
        saved = _json(case_dir / "record.json")
        if not saved.get("scored") or saved.get("attempt") != record.get("attempt"):
            raise DataError(f"{case_dir}: record.json is not the counted attempt listed in results.json")
        report = _json(case_dir / "score.json")
        passed = record.get("pass")
        if not isinstance(passed, bool) or report.get("pass") is not passed or report.get("reward") != int(passed):
            raise DataError(f"{case_dir}: the record's verdict, score.json's pass and its reward disagree")
        found, text = read_answer(case_dir / "translation.txt")
        if found != bool(record.get("answer_found")) or report.get("translation") != text:
            raise DataError(f"{case_dir}: the judged text is not the saved answer file")
        if report.get("id") != item:
            raise DataError(f"{case_dir}: score.json is for item {report.get('id')!r}, the folder for {item!r}")
        run["rules"][item] = check_rules(str(case_dir / "score.json"), text, report.get("rules"), passed)
        run["scored"][item] = passed
        if not found or text == "":
            run["no_answer"].append(item)
        _add_identity(run, {**base, **_judge_identity(report)})
        run["judge_served"].update(r["served_model"] for r in report["rules"] if r.get("served_model"))
        _count_judge_requests(run, item, report["rules"] if text != "" else [])
        run["endings"][item] = ending
        if session:
            run["sessions"].append(session)
    _add_identity(run, base)  # what run_config.json records must match every score.json
    return run


# ----------------------------------------------------------------- Harbor side
def _recorded_source(trial_dir: Path) -> dict | None:
    config_path = trial_dir / "config.json"
    return _json(config_path).get("source_trial") if config_path.is_file() else None


def regrade_source(trial_dir: Path) -> Path | None:
    """The trial whose stored answer a ``harbor jobs regrade`` trial judged again; None for a normal trial."""
    source = _recorded_source(trial_dir)
    if source is None:
        return None
    if source.get("action") != "regrade" or source.get("type") != "local" or not source.get("path"):
        raise DataError(f"{trial_dir}: only a local regrade of a job on this machine can be read")
    if (_json(trial_dir / "result.json").get("config") or {}).get("source_trial") != source:
        raise DataError(f"{trial_dir}: config.json and result.json name different source trials")
    source_dir = Path(source["path"])
    if not source_dir.is_dir():
        source_dir = trial_dir.resolve().parent.parent / source_dir.parent.name / source_dir.name
    if not (source_dir / "result.json").is_file():
        raise DataError(f"{trial_dir}: its source trial {source_dir} is missing")
    if not source.get("trial_id") or _json(source_dir / "result.json").get("id") != source["trial_id"]:
        raise DataError(f"{trial_dir}: {source_dir} is not the trial it was regraded from")
    if _recorded_source(source_dir) is not None:
        raise DataError(f"{trial_dir}: a regrade of a regrade; regrade the agent's own job")
    return source_dir


def harbor_trial(trial_dir: Path) -> dict:
    """One Harbor trial: its item, and its score or why it does not count."""
    result = _json(trial_dir / "result.json")
    source_dir = regrade_source(trial_dir)
    if source_dir is not None:
        return _regraded_trial(trial_dir, result, source_dir)
    return _scored_trial(trial_dir, result, manifest_dir=trial_dir)


def _scored_trial(trial_dir: Path, result: dict, manifest_dir: Path, agent_result: dict | None = None) -> dict:
    """``manifest_dir`` is the folder of the agent's own trial and ``agent_result`` its result (a regrade's source)."""
    name = result.get("task_name") or ""
    if "__" not in name or not name.rsplit("__", 1)[1].isdigit():
        raise DataError(f"{trial_dir}/result.json: task_name {name!r} is not an LTB task")
    info = result.get("agent_info") or {}
    trial = {
        "item": int(name.rsplit("__", 1)[1]),
        "started": result.get("started_at") or "",
        "checksum": result.get("task_checksum"),
        "id": result.get("id"),
        "agent": {"agent": info.get("name"), "version": info.get("version"),
                  "model": (info.get("model_info") or {}).get("name")},
        "score": None,
        "why": "",
    }

    def not_counted(why: str) -> dict:
        trial["why"] = why
        return trial

    exception = result.get("exception_info")
    if exception is not None:
        kind = exception.get("exception_type")
        if kind not in COUNTED_FAILURES:
            return not_counted(str(kind))
        if kind == "NonZeroAgentExitCodeError" and LAUNCH_MARK not in (exception.get("exception_message") or ""):
            return not_counted("a step before the agent's launch failed")
    if result.get("agent_execution") is None:
        return not_counted("the agent did not run")
    ending, session = agent_ending(manifest_dir / TRANSCRIPT)
    failure = ((agent_result or result).get("exception_info") or {}).get("exception_type")
    objection = ending_objection(ending, failure, info.get("name"), session)
    if objection:
        return not_counted(objection)
    try:
        manifest = _json(manifest_dir / "artifacts" / "manifest.json")
        collected = any(e.get("source") == ANSWER_DIR and e.get("status") == "ok" for e in manifest)
    except (DataError, AttributeError):
        collected = False
    if not collected:
        return not_counted("the answer folder was not collected from the sandbox")
    score_path = trial_dir / "verifier" / "score.json"
    if not score_path.is_file():
        return not_counted("no score from the verifier")
    if result.get("reward_valid") is False:
        return not_counted("reward marked invalid")
    reward = ((result.get("verifier_result") or {}).get("rewards") or {}).get("reward")
    report = _json(score_path)
    if reward is None or report.get("reward") not in (0, 1) or float(reward) != float(report["reward"]):
        return not_counted("Harbor's reward and the score file disagree")
    found, text = read_answer(trial_dir / GRADED_ANSWER)
    if report.get("translation") != text:
        return not_counted("the verifier judged a different text than the collected answer file")
    if report.get("id") != trial["item"]:
        raise DataError(f"{score_path}: score.json is for item {report.get('id')!r}, the trial for {trial['item']!r}")
    passed = report["reward"] == 1
    trial["score"] = {
        "pass": passed,
        "rules": check_rules(str(score_path), text, report.get("rules"), passed),
        "no_answer": not found or text == "",
        "judge": _judge_identity(report),
        "judge_served": {r["served_model"] for r in report["rules"] if r.get("served_model")},
        "judge_rules": report["rules"] if text != "" else [],
        "ending": ending,
        "session": session,
    }
    return trial


def _regraded_trial(trial_dir: Path, result: dict, source_dir: Path) -> dict:
    """A regraded trial: the agent's part from the source trial, the verdicts from the regrade.

    It counts only when the source attempt counts, which includes that the
    first judging recorded the answer both folders hold.
    """
    source = _json(source_dir / "result.json")
    if source.get("task_name") != result.get("task_name") or source.get("agent_info") != result.get("agent_info"):
        raise DataError(f"{trial_dir}: the task or agent differs from its source trial {source_dir}")
    # A regrade carries over the exception of the source's agent; any other one is its own failure and never counts.
    own, agents = (tuple((r.get("exception_info") or {}).get(k) for k in
                         ("exception_type", "exception_message", "occurred_at")) for r in (result, source))
    failed = any(own) and own != agents
    if not failed and read_answer(source_dir / GRADED_ANSWER) != read_answer(trial_dir / GRADED_ANSWER):
        raise DataError(f"{trial_dir}: its answer file differs from its source trial's {source_dir}")
    first = _scored_trial(source_dir, source, manifest_dir=source_dir)
    merged = {**result, "exception_info": None, "agent_execution": source.get("agent_execution"),
              "started_at": source.get("started_at"), "id": source.get("id")}
    trial = _scored_trial(trial_dir, merged, manifest_dir=source_dir, agent_result=source)
    trial["regraded"] = True
    if trial["checksum"] != first["checksum"]:  # every run must have the same pair
        trial["checksum"] = (f"{first['checksum']} judged again on {trial['checksum']}"
                             if trial["checksum"] and first["checksum"] else None)
    if not failed and first["score"] is not None and trial["score"] is not None \
            and first["score"]["rules"] != trial["score"]["rules"]:
        raise DataError(f"{trial_dir}: judged again on other rules than its source trial {source_dir}")
    if failed:
        trial.update(score=None, why=f"the regrade failed: {own[0]}")
    elif first["score"] is None:
        trial.update(score=None, why=first["why"])
    return trial


def _source_job(job_dir: Path) -> Path | None:
    """The job a regrade job took its trials from (all of them from one job); None for a normal job."""
    sources = {source and source.parent for source in (regrade_source(p.parent) for p in job_dir.glob("*/result.json"))}
    if len(sources) > 1:
        raise DataError(f"{job_dir}: its trials do not all come from one job, or only some of them are regrades")
    return next(iter(sources), None)


def _job_settings(job_dir: Path) -> dict:
    job_dir = _source_job(job_dir) or job_dir  # a regrade job's own config names no agent
    config = _json(job_dir / "config.json")
    agents = config.get("agents") or [{}]
    if len(agents) != 1:
        raise DataError(f"{job_dir}: a parity job runs one agent, this one {len(agents)}")
    agent = agents[0]
    environment = config.get("environment") or {}
    extra_hosts = sorted({*(environment.get("extra_allowed_hosts") or []), *(agent.get("extra_allowed_hosts") or [])})
    if extra_hosts:
        raise SystemExit(f"{job_dir}: the agent could also reach {', '.join(extra_hosts)}")
    kwargs = dict(agent.get("kwargs") or {})
    # The install time limit is left out: an install that runs out of time leaves
    # the attempt without a score on both sides, so it cannot move a score.
    changed = {k: config.get(k) for k in ("timeout_multiplier", "agent_timeout_multiplier")
               if config.get(k) not in (None, 1, 1.0)}
    changed.update({k: agent.get(k) for k in ("override_timeout_sec", "max_timeout_sec") if agent.get(k) is not None})
    return {
        "reasoning_effort": kwargs.get("reasoning_effort"),
        "web_search": kwargs.get("web_search"),
        "version": kwargs.get("version"),
        "environment": environment.get("type"),
        "changed_time_limits": changed,
    }


def harbor_run(job_dirs: list[Path], ids: list[int]) -> dict:
    """One Harbor run (a job and its retry jobs): each item's first counted trial."""
    run = _new_run(",".join(d.name for d in job_dirs), job_dirs)
    run["network"] = "model-host-only"  # the task's no-network policy plus the model host; extra hosts refused
    sources = {d: source for d in job_dirs if (source := _source_job(d))}
    run["folders"] += {str(source.resolve()) for source in sources.values()}
    for d, source in sources.items():
        run["notes"].append(f"{d.name}: the stored answers of {source.name}, judged again (harbor jobs regrade)")
    # A regrade does not choose the attempt: per item, the first counted attempt of its source job is the one
    # whose new verdicts count, whatever the order or the content of that job's regrade folders. Across source
    # jobs the order given counts, as for plain jobs: the run's own job first.
    first_counted: dict[int, str | None] = {}
    for source in dict.fromkeys(sources.values()):
        attempts = [_scored_trial(q.parent, _json(q), manifest_dir=q.parent) for q in sorted(source.glob("*/result.json"))]
        for attempt in sorted(attempts, key=lambda a: a["started"]):
            if attempt["score"] is not None:
                first_counted.setdefault(attempt["item"], attempt["id"])
    settings = [_job_settings(d) for d in job_dirs]
    if any(s != settings[0] for s in settings):
        raise DataError(f"{job_dirs[0]}: the job and its retries were run with different settings")
    setting = settings[0]
    if setting["changed_time_limits"]:
        run["problems"].append(f"run with changed time limits {setting['changed_time_limits']}")
    if setting["web_search"] not in (None, "disabled"):
        run["problems"].append(f"Codex web search was {setting['web_search']!r}")
    wanted = set(ids)
    trials = []
    for job_dir in job_dirs:  # the run's own job first, then its retries; by start time within a job
        job_trials = [harbor_trial(p.parent) for p in sorted(job_dir.glob("*/result.json"))]
        trials += sorted(job_trials, key=lambda t: t["started"])
    agents = set()
    regraded_ids: set = set()  # agent trials with a scored regrade in this run
    later: set[int] = set()  # items with a scored regrade of another attempt than the first counted one
    for t in trials:
        item = t["item"]
        if item not in wanted:
            run["extra"].add(item)
            continue
        agents.add(tuple(t["agent"].items()))
        run["checksums"].setdefault(item, set()).add(t["checksum"])
        score = t["score"]
        if score is None:
            run["not_counted"].append(f"{item}: {t['why']}")
            continue
        if t.get("regraded"):
            if t["id"] != first_counted.get(item):
                later.add(item)
                continue
            if t["id"] in regraded_ids:
                run["problems"].append(f"item {item}: the same agent trial was judged again more than once; "
                                       f"give one regrade of it")
            regraded_ids.add(t["id"])
        if item in run["scored"]:
            continue  # an earlier counted attempt is used
        if t["id"]:
            run["trial_ids"].append(t["id"])
        run["scored"][item] = score["pass"]
        run["rules"][item] = score["rules"]
        if score["no_answer"]:
            run["no_answer"].append(item)
        run["judge_served"] |= score["judge_served"]
        _count_judge_requests(run, item, score["judge_rules"])
        run["endings"][item] = score["ending"]
        if score["session"]:
            run["sessions"].append(score["session"])
        _add_identity(run, {**t["agent"], **score["judge"], "reasoning_effort": setting["reasoning_effort"],
                            "data_revision": HF_REVISION, "environment": setting["environment"]})
    for item in sorted(later - set(run["scored"])):
        run["problems"].append(f"item {item}: only a later attempt was judged again; judge its first counted "
                               f"attempt again")
    if any(isinstance(c, str) and " judged again on " in c for sums in run["checksums"].values() for c in sums):
        run["notes"].append("judged again on other task files than the agents ran on (same rules)")
    if len(agents) > 1:
        run["problems"].append(f"trials of more than one agent or model: {sorted(agents)}")
    if setting["version"] is not None and any(dict(a).get("version") != setting["version"] for a in agents):
        run["problems"].append("the Codex version the trials report is not the job's")
    if not run["identities"]:
        agent = dict(next(iter(agents))) if agents else {}
        _add_identity(run, {**agent, "reasoning_effort": setting["reasoning_effort"],
                            "data_revision": HF_REVISION, "environment": setting["environment"]})
    return run


# ----------------------------------------------------------------- statistics
def pass_rate(run: dict, ids: list[int]) -> float | None:
    """Pass rate (%) of one run over ``ids``; None unless every item has a score."""
    if any(i not in run["scored"] for i in ids):
        return None
    return 100.0 * sum(run["scored"][i] for i in ids) / len(ids)


def mean_sem(values: list[float]) -> tuple[float, float | None]:
    """Mean and sample SEM = sqrt(sum((x - mean)^2) / (n (n - 1)))."""
    n = len(values)
    mean = sum(values) / n
    if n < 2:
        return mean, None
    return mean, math.sqrt(sum((x - mean) ** 2 for x in values) / (n * (n - 1)))


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction of the regularized incomplete beta function (Lentz)."""
    tiny = 1e-300
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        for num in (m * (b - m) * x / ((a + m2 - 1) * (a + m2)),
                    -(a + m) * (a + b + m) * x / ((a + m2) * (a + m2 + 1))):
            d = 1.0 + num * d
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = 1.0 + num / c
            c = c if abs(c) > tiny else tiny
            h *= d * c
        if abs(d * c - 1.0) < 1e-15:
            break
    return h


def _t_cdf(t: float, df: int) -> float:
    x = df / (df + t * t)
    a, b = df / 2.0, 0.5
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x))
    tail = front * _betacf(a, b, x) / a if x < (a + 1) / (a + b + 2) else 1.0 - front * _betacf(b, a, 1 - x) / b
    return 1.0 - tail / 2.0 if t >= 0 else tail / 2.0


def t95(df: int) -> float:
    """Two-sided 95% quantile of Student's t with ``df`` degrees of freedom."""
    low, high = 0.0, 1000.0
    for _ in range(200):
        mid = (low + high) / 2
        if _t_cdf(mid, df) < 0.975:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def paired_interval(runs_a: list[dict], runs_b: list[dict], ids: list[int]) -> tuple[float, float, float]:
    """95% t-interval for the mean per-item gap, side b minus side a, in pass-rate points.

    Each item's pass rate is first averaged over that side's runs; the gap is
    taken per item. For information only; the parity check is the overlap.
    """
    gaps = [100.0 * (sum(r["scored"][i] for r in runs_b) / len(runs_b)
                     - sum(r["scored"][i] for r in runs_a) / len(runs_a)) for i in ids]
    mean, sem = mean_sem(gaps)
    t = t95(len(gaps) - 1)
    return mean, mean - t * sem, mean + t * sem


def ranges_overlap(a: list[float], b: list[float]) -> bool:
    return max(a) >= min(b) and max(b) >= min(a)


def fmt(pair: tuple[float, float | None]) -> str:
    mean, sem = pair
    return f"{mean:.2f} ± {sem:.2f}" if sem is not None else f"{mean:.2f} (one run)"


# --------------------------------------------------------------------- report
def compare(ids: list[int], sides: dict[str, list[dict]],
            accept_rejections: bool = False) -> tuple[bool, list[str], dict[str, list[float]]]:
    """``(complete and overlapping, report lines, pass rates per side)``."""
    lines: list[str] = []
    complete = True
    rates: dict[str, list[float]] = {"original": [], "harbor": []}
    for side, runs in sides.items():
        for run in runs:
            rate = pass_rate(run, ids)
            missing = [i for i in ids if i not in run["scored"]]
            line = f"{side:8s} {run['name']}: {len(ids) - len(missing)}/{len(ids)} items"
            if rate is None:
                complete = False
                line += f"  NOT COMPLETE, without a score: {', '.join(map(str, missing))}"
            else:
                rates[side].append(rate)
                line += f"  pass rate {rate:.2f}"
            lines.append(line)
            if run.get("network") != "model-host-only":
                complete = False
                lines.append(f"         not limited to the model endpoint (network: {run.get('network')})")
            for note in run["notes"]:
                lines.append(f"         {note}")
            for problem in run["problems"]:
                complete = False
                lines.append(f"         {problem}")
            if run["extra"]:
                lines.append(f"         not in the id list, left out: {', '.join(map(str, sorted(run['extra'])))}")
            if run["no_answer"]:
                lines.append(f"         no or empty answer, every rule failed: {', '.join(map(str, sorted(run['no_answer'])))}")
            for item in run["not_counted"]:
                lines.append(f"         attempt not counted: {item}")
            rejected = sum(len(v) for v in run["judge_rejected"].values())
            if rejected:
                lines.append(f"         the judge endpoint rejected {rejected} of {run['judge_requests']} requests "
                             f"(HTTP 400/422): items {', '.join(map(str, sorted(run['judge_rejected'])))}")
                for kind, n in sorted(run["judge_rejection_kinds"].items()):
                    lines.append(f"           {n} x {kind}")
                if rejected == run["judge_requests"]:
                    complete = False
                    lines.append("         every judge request was rejected: a judge configuration failure, no result")
                elif accept_rejections:
                    lines.append("         counted as failed rules, as upstream scores them (--accept-judge-rejections)")
                else:
                    complete = False
                    lines.append("         a rejected request can be a judge configuration failure: the run is not "
                                 "accepted. After checking these items, --accept-judge-rejections counts them "
                                 "as upstream does")
            if run["judge_no_verdict"]:
                lines.append(f"         the judge gave no usable reply to {sum(run['judge_no_verdict'].values())} "
                             f"requests (failed rules, as upstream scores them): items "
                             f"{', '.join(map(str, sorted(run['judge_no_verdict'])))}")
            endings = [run["endings"].get(i) for i in ids if i in run["scored"]]
            if endings:
                lines.append("         agent endings: " + ", ".join(f"{e} {endings.count(e)}" for e in ENDINGS
                                                                    if endings.count(e)))
            if run["no_served_model"]:
                complete = False
                lines.append(f"         the judge API named no model for items: "
                             f"{', '.join(map(str, sorted(run['no_served_model'])))}")
    all_runs = [r for runs in sides.values() for r in runs]
    folders = [f for r in all_runs for f in r["folders"]]
    if len(set(folders)) != len(folders):
        complete = False
        lines.append("The same run or job folder was given more than once")
    trial_ids = [t for r in all_runs for t in r["trial_ids"]]
    if len(set(trial_ids)) != len(trial_ids):
        complete = False
        lines.append("Two Harbor runs hold the same agent trials (copies, or two regrades of one job)")
    sessions = [s for r in all_runs for s in r["sessions"]]
    if len(set(sessions)) != len(sessions):
        complete = False
        lines.append("Two counted attempts hold the same Codex session (a copied run folder)")
    identities = set().union(*(r["identities"] for r in all_runs)) if all_runs else set()
    if len(identities) > 1:
        complete = False
        lines.append("The runs do not share one " + ", ".join(IDENTITY) + ":")
        lines += [f"  {dict(i)}" for i in sorted(identities, key=str)]
    if any(None in dict(i).values() for i in identities):
        complete = False
        lines.append("A run does not record all of " + ", ".join(IDENTITY))
    if any(dict(i).get("upstream_commit") != UPSTREAM_COMMIT for i in identities):
        complete = False
        lines.append(f"A run was scored at another upstream commit than this adapter's ({UPSTREAM_COMMIT})")
    served = set().union(*(r["judge_served"] for r in all_runs)) if all_runs else set()
    if len(served) > 1:
        complete = False
        lines.append(f"The judge API reported more than one model name: {sorted(served)}")
    for item in ids:
        if len({r["rules"][item] for r in all_runs if item in r["rules"]}) > 1:
            complete = False
            lines.append(f"Item {item} was judged on different rules in different runs")
        sums = set().union(*(r["checksums"].get(item, set()) for r in sides["harbor"])) if sides["harbor"] else set()
        if len(sums) > 1 or None in sums:
            complete = False
            lines.append(f"Item {item}: Harbor trials ran on different task files (or recorded no checksum)")
    n_orig, n_harbor = len(sides["original"]), len(sides["harbor"])
    if n_orig != n_harbor or n_orig < 2:
        complete = False
        lines.append(f"Parity needs the same number of runs on each side, at least 2 "
                     f"(original {n_orig}, harbor {n_harbor})")

    lines.append("")
    orig, harbor = rates["original"], rates["harbor"]
    if not orig or not harbor:
        lines.append(f"{METRIC}: needs a complete run on both sides")
        return False, lines, rates
    overlap = ranges_overlap(orig, harbor)
    lines.append(f"{METRIC}: original {fmt(mean_sem(orig))} | harbor {fmt(mean_sem(harbor))} | "
                 f"ranges {'overlap' if overlap else 'DO NOT OVERLAP'}")
    full = [r for r in all_runs if pass_rate(r, ids) is not None]
    if len(ids) > 1 and all(r in full for r in sides["original"] + sides["harbor"]):
        mean, low, high = paired_interval(sides["original"], sides["harbor"], ids)
        lines.append(f"Per-item gap, Harbor minus original (mean and 95% t-interval over {len(ids)} items): "
                     f"{mean:+.2f} [{low:+.2f}, {high:+.2f}]")
    if complete and overlap:
        lines.append("PARITY MATCH: data complete and the run ranges overlap")
    elif complete:
        lines.append("NO MATCH: data complete, but the run ranges do not overlap")
    else:
        lines.append("INCOMPLETE: no parity claim (see above)")
    return complete and overlap, lines, rates


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ids", type=Path, required=True, help="Item id list (one id per line, # comments)")
    parser.add_argument("--original", action="append", default=[], type=Path, help="fork run folder")
    parser.add_argument("--harbor", action="append", default=[], help="job dir[,retry job dir...]")
    parser.add_argument("--json", type=Path, help="Write the metrics block for parity_experiment.json")
    parser.add_argument("--accept-judge-rejections", action="store_true",
                        help="Count judge requests the endpoint rejected (HTTP 400/422) as failed rules, as "
                             "upstream does. Without it a run with such a request is not accepted")
    args = parser.parse_args(argv)

    if args.json and args.json.exists():
        args.json.unlink()  # never leave an earlier block behind a failed comparison
    harbor_specs = [[Path(p) for p in spec.split(",") if p] for spec in args.harbor]
    for path in [args.ids, *args.original, *(d for dirs in harbor_specs for d in dirs)]:
        if not path.exists():
            parser.error(f"{path} does not exist")
    try:
        ids = read_id_list(args.ids)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        sides = {
            "original": [original_run(d, ids) for d in args.original],
            "harbor": [harbor_run(dirs, ids) for dirs in harbor_specs],
        }
    except DataError as exc:
        print(f"collection stopped: {exc}", file=sys.stderr)
        return 1
    ok, lines, rates = compare(ids, sides, accept_rejections=args.accept_judge_rejections)
    print("\n".join(lines))
    if args.json and ok:
        block = [{
            "benchmark_name": BENCHMARK,
            "metric": METRIC,
            "original": fmt(mean_sem(rates["original"])),
            "harbor": fmt(mean_sem(rates["harbor"])),
            "original_runs": [round(x, 4) for x in rates["original"]],
            "harbor_runs": [round(x, 4) for x in rates["harbor"]],
        }]
        rejected = {side: [sum(len(v) for v in r["judge_rejected"].values()) for r in runs]
                    for side, runs in sides.items()}
        if any(n for counts in rejected.values() for n in counts):
            # accepted with --accept-judge-rejections: the published record says so
            block[0]["judge_requests_rejected"] = rejected
            block[0]["judge_requests"] = {side: [r["judge_requests"] for r in runs] for side, runs in sides.items()}
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(block, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
