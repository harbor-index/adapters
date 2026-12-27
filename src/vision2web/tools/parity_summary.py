"""Compare complete Vision2Web native and Harbor runs on the same pilot or parity split.

Keep native run.json at the run root for a single run of the entire split. When
collecting one native job per task, copy each original run.json beside its
metrics/<level>/<name>/metrics.json. Keep each Harbor <trial>/result.json beside
<trial>/verifier/metrics.json. Both receipts are required for paired evidence.
Keep the exact generated task.toml beside each Harbor result.json. It supplies
inherited agent and verifier resource limits for formal runs.
Preserve agent/claude-code.txt privately inside each Harbor trial. Check the
terminal event even if Harbor recorded a valid reward and no exception.
Formal native metrics carry the UUID of their source run. In round one, a
single-task legacy pilot receipt can instead use an adjacent native-session.json
with its Claude Code session UUID and SHA-256 hashes of the receipt and metrics.
For an authorized scoring-only recovery, keep the unchanged per-task generation
receipt, fresh evaluator metrics and recovery/ evidence together. Pin the SHA-256
of the authorization and the evaluator's startup receipt before judging.
Both splits accept up to three paired rounds. Repeated pilots require the same
identity and resource evidence as parity, but remain diagnostic.
"""

import argparse
import hashlib
import json
import math
import re
import tomllib
from datetime import datetime
from operator import itemgetter
from pathlib import Path
from statistics import fmean, stdev
from uuid import UUID

from vision2web.adapter import slug
from vision2web.evaluation_recovery import verify_evaluation_recovery
from vision2web.generation_timeout import native_deadline
from vision2web.harbor_recovery import verify_harbor_recovery
from vision2web.metrics import LEVELS, aggregate, task_reward
from vision2web.sources import PACKAGE_DIR

MANIFEST = PACKAGE_DIR / "data/parity_subset.json"
CODING_ENV_KEYS = ("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE", "API_TIMEOUT_MS")
HARBOR_MODEL_ALIASES = ("ANTHROPIC_DEFAULT_FABLE_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL")
REFILL_BREAKER = "rapid_refill_breaker"
AGENT_TIMEOUT = "agent_timeout"


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Repeated JSON key: {key!r}")
        result[key] = value
    return result


def read_json(path, *, sha256=None):
    try:
        raw = path.read_bytes()
        if sha256 is not None and hashlib.sha256(raw).hexdigest() != sha256:
            raise ValueError("SHA-256 mismatch with session or recovery evidence")
        data = json.loads(raw, object_pairs_hook=unique_keys)
        if not isinstance(data, dict):
            raise TypeError("Expected a JSON object")
        return data
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def validate_record(record, expected):
    task_id = record.get("id")
    if not isinstance(task_id, str) or task_id not in expected:
        raise ValueError(f"Unexpected task ID {task_id!r}")
    task = expected[task_id]
    if record.get("level") != task["level"]:
        raise ValueError(f"{task_id}: incorrect level")
    status = record.get("status")
    success = status == "graded"
    if status not in ("graded", "deployment_failed") or record.get("success") is not success:
        raise ValueError(f"{task_id}: unavailable or inconsistent grading status")
    if record.get("agent_termination") not in (None, REFILL_BREAKER, AGENT_TIMEOUT):
        raise ValueError(f"{task_id}: unknown agent termination")
    prototypes, cases = record.get("prototypes"), record.get("function")
    prototype_names = {Path(filename).stem for filename in task["prototypes"]}
    if not isinstance(prototypes, dict) or set(prototypes) != prototype_names:
        raise ValueError(f"{task_id}: prototype names do not match the manifest")
    if not isinstance(cases, dict) or len(cases) != task["num_test_cases"]:
        raise ValueError(f"{task_id}: wrong validated functional-case count")
    for key, value in cases.items():
        match = re.fullmatch(r"workflow_(0|[1-9]\d*):test_case_(0|[1-9]\d*)", key)
        if not match or int(match[1]) >= task["workflow_steps"]:
            raise ValueError(f"{task_id}: invalid functional-case key {key!r}")
        if value not in (0, 1):
            raise ValueError(f"{task_id}: expected binary functional verdict for {key}")
    for value in (*prototypes.values(), *cases.values()):
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise ValueError(f"{task_id}: invalid numeric score {value!r}")
        if status == "deployment_failed" and value != 0:
            raise ValueError(f"{task_id}: failed deployment has a nonzero score")
    return task_id


def check_evidence_file(path, root):
    if not path.is_file():
        raise ValueError(f"Missing evidence: {path}")
    if any(p.is_symlink() for p in (path, *path.parents) if p.is_relative_to(root)):
        raise ValueError(f"Symlink in evidence path: {path}")


def evidence_json(path, root, *, sha256=None):
    check_evidence_file(path, root)
    return read_json(path, sha256=sha256)


def consistent(config, key, value):
    if config.setdefault(key, value) != value:
        raise ValueError(f"Missing or inconsistent generation setting: {key}")


def required_text(obj, key):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing generation setting: {key}")
    return value


def required_object(obj, key):
    value = obj.get(key)
    if not isinstance(value, dict):
        raise TypeError(f"Expected evidence object: {key}")
    return value


def check_coding_env(env, generation):
    # Harbor's environment can contain credentials. Retain only checked numeric settings and effort.
    if not isinstance(env, dict):
        raise TypeError("Expected a coding environment object")
    overrides = {key: env[key] for key in CODING_ENV_KEYS if key in env}
    if any(
        not isinstance(value, str) or not value.isascii() or not value.isdecimal()
        for value in overrides.values()
    ):
        raise ValueError("Invalid coding environment override")
    effort = env.get("CLAUDE_CODE_EFFORT_LEVEL", "high")
    if effort not in ("low", "medium", "high", "xhigh", "max"):
        raise ValueError("Invalid coding effort")
    consistent(generation, "coding_effort", effort)
    consistent(generation, "coding_env_overrides", overrides)


def parse_uuid(value, label):
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            pass
    raise ValueError(f"Missing or invalid {label}")


def register_uuid(value, label, seen):
    parsed = parse_uuid(value, label)
    if parsed in seen:
        raise ValueError(f"Found repeated {label}: {parsed}")
    seen.add(parsed)
    return parsed


def read_native_session(path, root, task_id):
    session = evidence_json(path, root)
    if (
        set(session) != {"source", "session_id", "task_id", "run_sha256", "metrics_sha256"}
        or session["source"] != "claude-code"
        or session["task_id"] != task_id
        or parse_uuid(session["session_id"], "Claude Code session UUID").version != 4
    ):
        raise ValueError(f"Invalid Claude Code session evidence: {path}")
    for key in ("run_sha256", "metrics_sha256"):
        if not isinstance(session[key], str) or not re.fullmatch(r"[0-9a-f]{64}", session[key]):
            raise ValueError(f"Invalid {key} in Claude Code session evidence: {path}")
    return session


def check_native(
    receipt, ids, manifest, generation, seen_ids=None, formal=False, *, session_id=None
):
    selected = receipt.get("task_ids")
    if (
        receipt.get("mode") != "generation"
        or not isinstance(selected, list)
        or not all(isinstance(key, str) for key in selected)
        or len(selected) != len(ids)
        or set(selected) != set(ids)
    ):
        raise ValueError("Native receipt does not describe generation for the selected tasks")
    for field in ("upstream_revision", "dataset_revision"):
        if field in manifest and receipt.get(field) != manifest[field]:
            raise ValueError(f"Native {field} differs from the manifest")
    consistent(generation, "coding_model", required_text(receipt, "coding_model"))
    check_coding_env(receipt.get("coding_env_overrides", {}), generation)
    for field in ("cpus", "memory_mb", "timeout_sec"):
        value = receipt.get(field)
        if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"Invalid native {field}")
        consistent(generation, field, value)
    consistent(generation, "native_runtime_image", required_text(receipt, "runtime_image"))
    cwd = receipt.get("judge_working_directory", "/workspace")
    if cwd not in ("/workspace", "/logs/verifier/qa"):
        raise ValueError("Unknown native judge_working_directory")
    consistent(generation, "judge_working_directory", cwd)
    if formal or "runtime_image_id" in receipt:
        digest = required_text(receipt, "runtime_image_id")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise ValueError("Invalid native runtime_image_id")
        consistent(generation, "native_runtime_image_id", digest)
    else:
        generation.setdefault("native_tasks_without_image_id", []).extend(sorted(ids))

    seen_ids = set() if seen_ids is None else seen_ids
    if session_id is not None:
        if "run_id" in receipt:
            raise ValueError("Native session evidence conflicts with the run receipt ID")
        register_uuid(session_id, "native run ID", seen_ids)
        generation.setdefault("native_tasks_with_session_id", []).extend(ids)
        return None
    if formal or "run_id" in receipt:
        return register_uuid(receipt.get("run_id"), "native run ID", seen_ids)
    generation.setdefault("native_tasks_without_run_id", []).extend(sorted(ids))
    return None


def transcript_termination(path, *, timed_out=False):
    check_evidence_file(path, path.parent.parent)
    terminal = None
    assistant_seen = False
    with path.open("rb") as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                event = json.loads(line, object_pairs_hook=unique_keys)
            except ValueError:
                raise ValueError(f"Unreadable Harbor agent stream: {path}") from None
            if not isinstance(event, dict) or event.get("type") == "error":
                raise ValueError(f"Invalid Harbor agent stream: {path}")
            if event.get("type") == "assistant":
                if timed_out and (event.get("error") or event.get("api_error_status") is not None):
                    raise ValueError(f"Agent timeout with a model error: {path}")
                assistant_seen = True
            if event.get("type") == "result":
                if terminal is not None:
                    raise ValueError(f"Multiple Harbor agent results: {path}")
                terminal = {
                    k: event[k]
                    for k in ("subtype", "is_error", "terminal_reason", "api_error_status")
                    if k in event
                }
    if timed_out:
        if terminal is not None or not assistant_seen:
            raise ValueError(f"Unexpected Claude Code stream for an agent timeout: {path}")
        return AGENT_TIMEOUT
    if (
        terminal is None
        or terminal.get("subtype") != "success"
        or terminal.get("api_error_status") is not None
    ):
        raise ValueError(f"Missing or failed Harbor agent result: {path}")
    if (
        terminal.get("is_error") is True
        and terminal.get("terminal_reason") == REFILL_BREAKER
        and "api_error_status" in terminal
    ):
        return REFILL_BREAKER
    if terminal.get("is_error") is not False or terminal.get("terminal_reason") == REFILL_BREAKER:
        raise ValueError(f"Unrecognized Harbor agent termination: {path}")
    return None


def harbor_termination(trial, path):
    exception = trial.get("exception_info")
    marker = path.with_name("exception.txt")
    transcript = path.parent / "agent/claude-code.txt"
    if any(step.get("exception_info") is not None for step in trial.get("step_results") or []):
        raise ValueError(f"Harbor trial reported a step exception: {path}")
    if exception is not None:
        policy = exception.get("policy") if isinstance(exception, dict) else None
        expected = {"should_grade": True, "has_valid_reward": True, "should_retry": False}
        if (
            not isinstance(policy, dict)
            or policy.keys() != expected.keys()
            or any(policy[k] is not v for k, v in expected.items())
            or exception.get("exception_type")
            not in ("NonZeroAgentExitCodeError", "AgentTimeoutError")
            or exception.get("policy_override") is not None
        ):
            raise ValueError(
                f"Harbor trial reported an exception outside the grading policy: {path}"
            )
    if marker.exists() or marker.is_symlink():
        check_evidence_file(marker, path.parent)
        traceback = exception.get("exception_traceback") if exception else None
        if not isinstance(traceback, str) or not traceback:
            raise ValueError(f"Unmatched Harbor trial exception file: {marker}")
        with marker.open("rb") as stream:
            if (
                hashlib.file_digest(stream, "sha256").digest()
                != hashlib.sha256(traceback.encode()).digest()
            ):
                raise ValueError(f"Unmatched Harbor trial exception file: {marker}")
    # A trial can have a reward even when the coding session stopped early.
    if not transcript.is_file():
        raise ValueError(f"Missing Harbor agent transcript: {transcript}")
    if exception and exception["exception_type"] == "AgentTimeoutError":
        if not marker.is_file() or trial.get("reward_valid") is not True:
            raise ValueError(f"Missing evidence for a graded Harbor timeout: {path}")
        harbor_deadline(trial)
        return transcript_termination(transcript, timed_out=True)
    reason = transcript_termination(transcript)
    if exception is not None and reason != REFILL_BREAKER:
        raise ValueError(f"Harbor exception lacks matching agent termination: {path}")
    if reason is not None and trial.get("reward_valid") is not True:
        raise ValueError(f"Harbor termination lacks a valid verifier reward: {path}")
    return reason


def harbor_deadline(trial):
    info = required_object(trial, "exception_info")
    match = re.fullmatch(
        r"Agent execution timed out after (\d+(?:\.\d+)?) seconds",
        required_text(info, "exception_message"),
    )
    if not match:
        raise ValueError("Unexpected Harbor agent timeout message")
    seconds = positive(float(match[1]), "timeout_sec")
    timing = required_object(trial, "agent_execution")
    try:
        start = datetime.fromisoformat(required_text(timing, "started_at"))
        end = datetime.fromisoformat(required_text(timing, "finished_at"))
        elapsed = (end - start).total_seconds()
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid Harbor agent timeout timestamps") from exc
    if elapsed + 0.01 < seconds:
        raise ValueError("Harbor agent ended before its declared timeout")
    return seconds


def positive(value, field):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"Invalid Harbor {field}")
    return value


def check_harbor_resources(trial, path, task, generation, formal):
    receipt = path.with_name("task.toml")
    if not formal and not receipt.exists() and not receipt.is_symlink():
        generation.setdefault("harbor_tasks_without_resource_evidence", []).append(task["id"])
        return
    check_evidence_file(receipt, path.parent)
    with receipt.open("rb") as stream:
        spec = tomllib.load(stream)
    if required_object(spec, "task").get("name") != "zai-org/" + slug(task):
        raise ValueError(f"Harbor task.toml identity differs from trial: {receipt}")
    verifier = required_object(spec, "verifier")
    if (
        verifier.get("environment_mode") != "separate"
        or trial.get("verifier_environment_mode", "separate") != "separate"
    ):
        raise ValueError(f"Expected a separate Vision2Web verifier: {receipt}")

    config = trial["config"]
    env = required_object(config, "environment")
    kwargs = env.get("kwargs", {})
    if not isinstance(kwargs, dict):
        raise TypeError(f"Invalid Harbor environment kwargs: {receipt}")
    if env.get("import_path") or env.get("type") != "docker":
        raise ValueError(f"Cannot resolve non-Docker resource limits: {receipt}")
    if env.get("extra_docker_compose") or kwargs.get("extra_docker_compose"):
        raise ValueError(f"Cannot verify resource limits from external Compose overlays: {receipt}")
    for key, policy_key in (
        ("cpus", "cpu_enforcement_policy"),
        ("memory_mb", "memory_enforcement_policy"),
    ):
        policy = env.get(policy_key, "auto")
        if policy == "auto":
            policy = kwargs.get(policy_key, "auto")
        if policy not in ("auto", "limit", "guarantee"):
            raise ValueError(f"Harbor {key} does not enforce a limit: {receipt}")
        override = kwargs.get("override_" + key, env.get("override_" + key))
        for phase in (spec, verifier):
            declared = required_object(phase, "environment").get(key)
            value = declared if override is None else override
            consistent(generation, key, positive(value, key))

    # Harbor 0.28.0 caps the base time first, then applies phase or global multiplier.
    for phase in ("agent", "verifier"):
        fields = config.get(phase, {})
        if not isinstance(fields, dict):
            raise TypeError(f"Invalid Harbor {phase} configuration: {receipt}")
        base = fields.get("override_timeout_sec")
        if base is None:
            base = required_object(spec, phase).get("timeout_sec")
        limit = positive(base, "timeout_sec")
        cap = fields.get("max_timeout_sec")
        if cap is not None:
            limit = min(limit, positive(cap, "max_timeout_sec"))
        multiplier = config.get(phase + "_timeout_multiplier")
        if multiplier is None:
            multiplier = config.get("timeout_multiplier", 1)
        consistent(generation, "timeout_sec", limit * positive(multiplier, "timeout_multiplier"))


def check_harbor(
    trial,
    path,
    task,
    record,
    generation,
    trial_ids,
    *,
    formal=False,
    harbor_recovery_pins=(),
    round_number=None,
):
    if (
        "exception_info" not in trial
        or not isinstance(trial.get("finished_at"), str)
        or not trial["finished_at"]
    ):
        raise ValueError(f"Harbor trial did not record completion: {path}")
    if trial.get("reward_valid", True) is not True:
        raise ValueError(f"Harbor trial reported an invalid reward: {path}")
    termination = harbor_termination(trial, path)
    if record.get("agent_termination") is not None and record["agent_termination"] != termination:
        raise ValueError(f"Harbor verifier and agent termination evidence disagree: {path}")
    slug_name = slug(task)
    if trial.get("task_name") not in (slug_name, f"zai-org/{slug_name}"):
        raise ValueError(f"Harbor task name does not match metrics: {path}")
    if trial.get("trial_name") != path.parent.name:
        raise ValueError(f"Harbor trial name does not match directory: {path}")
    register_uuid(trial.get("id"), "Harbor trial ID", trial_ids)
    agent = required_object(trial, "agent_info")
    if agent.get("name") != "claude-code":
        raise ValueError(f"Expected a Claude Code generation trial: {path}")
    consistent(generation, "harbor_agent_version", required_text(agent, "version"))
    trial_config = required_object(trial, "config")
    bundle = path.parent / "grading-recovery"
    if trial_config.get("source_trial") is not None:
        if not harbor_recovery_pins:
            raise ValueError(f"A regraded Harbor trial is not a new generation: {path}")
        if termination is not None:
            raise ValueError("Harbor grading recovery requires uninterrupted generation")
        try:
            details = verify_harbor_recovery(
                bundle,
                trial,
                task["id"],
                record,
                harbor_recovery_pins,
                round_number,
                lambda entry, **kw: evidence_json(entry, path.parent, **kw),
            )
        except (KeyError, AttributeError, TypeError, IndexError) as exc:
            raise ValueError("Incomplete Harbor grading recovery") from exc
        register_uuid(details["source_trial"], "Harbor source trial ID", trial_ids)
        generation.setdefault("harbor_evaluation_recoveries", []).append(details)
    elif bundle.exists() or bundle.is_symlink():
        raise ValueError("Unexpected Harbor grading recovery on a generation trial")
    config = required_object(trial_config, "agent")
    if config.get("name") != "claude-code":
        raise ValueError(f"Missing Harbor Claude Code generation configuration: {path}")
    if config.get("resume_trajectory") or config.get("load_trajectory"):
        raise ValueError(f"Harbor trial reused a trajectory: {path}")
    consistent(generation, "coding_model", required_text(config, "model_name"))
    env = config.get("env", {})
    check_coding_env(env, generation)
    kwargs = config.get("kwargs", {})
    if not isinstance(kwargs, dict) or (
        kwargs.get("reasoning_effort", generation["coding_effort"]) != generation["coding_effort"]
    ):
        raise ValueError("Harbor CLI effort differs from the paired coding environment")
    # Both controls must track the original launcher's fixed context size. Reject
    # explicit drift, while legacy receipts without the fields remain readable.
    for key, expected in (
        ("CLAUDE_CODE_MAX_CONTEXT_TOKENS", "200000"),
        ("CLAUDE_CODE_AUTO_COMPACT_WINDOW", "200000"),
        ("CLAUDE_CODE_MAX_OUTPUT_TOKENS", "64000"),
        ("CLAUDE_STREAM_IDLE_TIMEOUT_MS", "3600000"),
    ):
        if key in env and env[key] != expected:
            raise ValueError(f"Harbor coding environment differs from original: {key}")
    # Harbor 0.28.0 auto-fills absent aliases. Explicit empty strings retain
    # native Claude Code behavior; the original launcher does not set these keys.
    if any(env.get(key) != "" for key in HARBOR_MODEL_ALIASES):
        if formal:
            raise ValueError(
                f"{task['id']}: Harbor agent.env must explicitly clear both model aliases"
            )
        generation.setdefault("harbor_tasks_without_cleared_model_aliases", []).append(task["id"])
    check_harbor_resources(trial, path, task, generation, formal)
    if termination == AGENT_TIMEOUT:
        # The raw Harbor job can be inspected before attaching its task.toml.
        # Formal reports always require the latter and check both limits above.
        consistent(generation, "timeout_sec", harbor_deadline(trial))
    if agent.get("model_info") is not None:
        reported = required_object(agent, "model_info")
        consistent(generation, "coding_model", required_text(reported, "name"))
    rewards = required_object(required_object(trial, "verifier_result"), "rewards")
    reward = rewards.get("reward")
    if (
        type(reward) not in (float, int)
        or not 0 <= reward <= 1
        or not math.isclose(reward, task_reward(record), rel_tol=0, abs_tol=1e-9)
    ):
        raise ValueError(f"Harbor reward differs from verifier metrics: {path}")
    return termination


def load_run(
    side,
    root,
    expected,
    manifest,
    generation=None,
    trial_ids=None,
    *,
    formal=False,
    round_number=None,
    native_recovery_pins=(),
    harbor_recovery_pins=(),
):
    if not root.is_dir():
        raise ValueError(f"Missing {side} run directory: {root}")
    pattern = "metrics/*/*" if side == "original" else "*/verifier"
    # Only runner-owned output locations. A submitted website can contain arbitrary JSON.
    for failure in root.glob(f"{pattern}/failure.json"):
        raise ValueError(f"Run contains an ungraded failure: {failure}")
    generation = {} if generation is None else generation
    trial_ids = set() if trial_ids is None else trial_ids
    native_root_receipt = root / "run.json"
    # Inspect only runner-owned evidence, never submitted sites or agent artifacts.
    sessions = set(root.glob("native-session.json")) | set(root.glob("*/native-session.json"))
    if side == "original":
        sessions.update((root / "metrics").rglob("native-session.json"))
    else:
        sessions.update(root.glob("*/verifier/native-session.json"))
    if sessions and (
        side != "original" or native_root_receipt.exists() or (formal and round_number != 1)
    ):
        raise ValueError(
            "Unexpected native session evidence outside first-round per-task pilot receipts"
        )
    recoveries = set(root.glob(f"{pattern}/recovery"))
    if root.joinpath("recovery").exists() or (
        recoveries
        and (side != "original" or native_root_receipt.exists() or not native_recovery_pins)
    ):
        raise ValueError("Unexpected native evaluation recovery without per-task authorization")
    root_receipt = None
    root_run_id = None
    if side == "original" and native_root_receipt.exists():
        if next(root.glob(f"{pattern}/run.json"), None) is not None:
            raise ValueError(f"Ambiguous native run and per-task receipts: {root}")
        root_receipt = evidence_json(native_root_receipt, root)
        root_run_id = check_native(root_receipt, expected, manifest, generation, trial_ids, formal)
    if side == "harbor":
        for bundle in root.glob("*/grading-recovery"):
            if not bundle.with_name("result.json").is_file():
                raise ValueError(f"Unmatched Harbor grading recovery: {bundle}")
        for marker in root.glob("*/exception.txt"):
            if not marker.with_name("result.json").is_file():
                raise ValueError(f"Unmatched Harbor trial exception file: {marker}")
        for result in root.glob("*/result.json"):
            if not (result.parent / "verifier" / "metrics.json").is_file():
                raise ValueError(f"Harbor trial has no verifier metrics: {result}")

    records = {}
    for path in sorted(root.glob(f"{pattern}/metrics.json")):
        session = {}
        session_path = path.with_name("native-session.json")
        if session_path in sessions:
            sessions.remove(session_path)
            task_id = path.parent.relative_to(root / "metrics").as_posix()
            if task_id not in manifest["pilot_ids"]:
                raise ValueError(
                    f"Unexpected native session evidence for non-pilot task: {task_id}"
                )
            session = read_native_session(session_path, root, task_id)
        record = evidence_json(path, root, sha256=session.get("metrics_sha256"))
        task_id = validate_record(record, expected)
        if side == "original" and path.parent.relative_to(root / "metrics").as_posix() != task_id:
            raise ValueError(f"Task ID does not match native result path: {path}")
        if task_id in records:
            raise ValueError(f"Duplicate task {task_id} in {root}")
        if side == "original":
            receipt = root_receipt
            run_id = root_run_id
            if receipt is None:
                receipt = evidence_json(
                    path.with_name("run.json"), root, sha256=session.get("run_sha256")
                )
                run_id = check_native(
                    receipt,
                    [task_id],
                    manifest,
                    generation,
                    trial_ids,
                    formal,
                    session_id=session.get("session_id"),
                )
            if record.get("agent_termination") == AGENT_TIMEOUT:
                witness = record.get("native_deadline")
                if native_deadline(witness, receipt["timeout_sec"]) != witness:
                    raise ValueError("Unexpected native timeout fields")
            elif "native_deadline" in record:
                raise ValueError("Unexpected native timeout evidence")
            recovery = path.with_name("recovery")
            if recovery in recoveries:
                recoveries.remove(recovery)
                if session or run_id is None or run_id.version != 4:
                    raise ValueError("Recovery requires a complete original generation UUID")
                details = verify_evaluation_recovery(
                    recovery,
                    expected[task_id],
                    receipt,
                    record,
                    native_recovery_pins,
                    round_number,
                    lambda entry, **kw: evidence_json(entry, root, **kw),
                )
                run_id = register_uuid(details["evaluation_id"], "native evaluation ID", trial_ids)
                if run_id.version != 4:
                    raise ValueError("Recovery requires a fresh evaluation UUID")
                if details["kind"] == "first_grade_after_timeout":
                    record["agent_termination"] = AGENT_TIMEOUT
                generation.setdefault("native_evaluation_recoveries", []).append(details)
            if (run_id is not None or "run_id" in record) and (
                parse_uuid(record.get("run_id"), f"native metric run ID: {path}") != run_id
            ):
                raise ValueError(f"Native metric run ID differs from its receipt: {path}")
            roles = {"visual_model": "VISUAL_MODEL"}
            if record["level"] != "webpage":
                roles["functional_model"] = "FUNCTIONAL_MODEL"
            for field, role in roles.items():
                if required_text(receipt, field) != required_object(record, "judge_models").get(
                    role
                ):
                    raise ValueError(
                        f"Native receipt and metric judge IDs differ: {task_id} ({role})"
                    )
        else:
            if "native_deadline" in record:
                raise ValueError("Native deadline evidence on the Harbor side")
            result = path.parent.parent / "result.json"
            termination = check_harbor(
                evidence_json(result, root),
                result,
                expected[task_id],
                record,
                generation,
                trial_ids,
                formal=formal,
                harbor_recovery_pins=harbor_recovery_pins,
                round_number=round_number,
            )
            if termination is not None:
                record["agent_termination"] = termination
        records[task_id] = record
    if recoveries:
        raise ValueError(f"Unexpected unpaired native evaluation recovery: {min(recoveries)}")
    if sessions:
        raise ValueError(f"Unexpected unpaired native session evidence: {min(sessions)}")
    missing = expected.keys() - records.keys()
    if missing:
        raise ValueError(f"Incomplete {side} run {root}: missing {', '.join(sorted(missing))}")
    return records


def distribution(values):
    return {
        "runs": values,
        "mean": fmean(values),
        "sem": stdev(values) / math.sqrt(len(values)) if len(values) > 1 else None,
    }


def comparison(runs, measure):
    original = [measure(run) for run in runs["original"]]
    harbor = [measure(run) for run in runs["harbor"]]
    return {
        "original": distribution(original),
        "harbor": distribution(harbor),
        "harbor_minus_original": fmean(harbor) - fmean(original),
        "ranges_overlap": min(original) <= max(harbor) and min(harbor) <= max(original),
    }


def judge_models(records):
    models = {}
    for row in records:
        config = row.get("judge_models")
        roles = (
            ("VISUAL_MODEL",) if row["level"] == "webpage" else ("VISUAL_MODEL", "FUNCTIONAL_MODEL")
        )
        for role in roles:
            model = config.get(role) if isinstance(config, dict) else None
            if not isinstance(model, str) or not model.strip():
                raise ValueError(f"{row['id']}: missing judge ID for {role}")
            if models.setdefault(role, model) != model:
                raise ValueError(f"{row['id']}: inconsistent judge ID for {role}")
    return models


def diagnostics(tasks, levels, failures):
    """Rank observed gaps on the 0–1 reward scale and locate one-sided failures."""
    scores = {key: task["score"] for key, task in tasks.items()}
    ranked = sorted(scores, key=lambda key: (-abs(scores[key]["harbor_minus_original"]), key))
    one_sided = []
    for index, (original, harbor) in enumerate(
        zip(failures["original"], failures["harbor"], strict=True), 1
    ):
        one_sided.append(
            {
                "round": index,
                "original_only": sorted(set(original) - set(harbor)),
                "harbor_only": sorted(set(harbor) - set(original)),
            }
        )
    return {
        "largest_task_mean_gaps": [
            {
                "id": key,
                "original_mean": scores[key]["original"]["mean"],
                "harbor_mean": scores[key]["harbor"]["mean"],
                "harbor_minus_original": scores[key]["harbor_minus_original"],
            }
            for key in ranked[:5]
            if scores[key]["harbor_minus_original"] != 0
        ],
        "pooled_harbor_minus_original_by_level": {
            level: {
                metric: result["harbor_minus_original"] for metric, result in row["pooled"].items()
            }
            for level, row in levels.items()
        },
        "one_sided_deployment_failures": one_sided,
    }


def grading_coverage(runs):
    """Count actual paired grading separately from agreement on deployment failures."""
    levels = {
        level: {
            "pairs": 0,
            "both_graded": 0,
            "only_original_graded": 0,
            "only_harbor_graded": 0,
            "neither_graded": 0,
            "pairs_with_agent_stop": 0,
            "both_graded_without_agent_stop": 0,
        }
        for level in LEVELS
    }
    for native, harbor in zip(runs["original"], runs["harbor"], strict=True):
        for key, left in native.items():
            right = harbor[key]
            counts = levels[left["level"]]
            counts["pairs"] += 1
            stopped = bool(left.get("agent_termination") or right.get("agent_termination"))
            counts["pairs_with_agent_stop"] += int(stopped)
            if left["success"] and right["success"]:
                counts["both_graded"] += 1
                counts["both_graded_without_agent_stop"] += int(not stopped)
            elif left["success"]:
                counts["only_original_graded"] += 1
            elif right["success"]:
                counts["only_harbor_graded"] += 1
            else:
                counts["neither_graded"] += 1
    warnings = []
    for level, counts in levels.items():
        if not counts["both_graded"]:
            warnings.append(f"{level}: no pair reached grading on both sides.")
        elif not counts["both_graded_without_agent_stop"]:
            warnings.append(f"{level}: every fully graded pair involved an early agent stop.")
    return levels, warnings


def termination_diagnostics(runs, task_results):
    """Separate the MSE contributions of affected and unaffected tasks, keeping all pairs."""
    stops = {
        side: [
            {
                key: row["agent_termination"]
                for key, row in run.items()
                if row.get("agent_termination")
            }
            for run in side_runs
        ]
        for side, side_runs in runs.items()
    }
    affected = {key for rounds in stops.values() for group in rounds for key in group}
    breakdown = {}
    for name, ids in (
        ("with_agent_stop", affected),
        ("without_agent_stop", task_results.keys() - affected),
    ):
        gaps = [task_results[key]["score"]["harbor_minus_original"] ** 2 for key in sorted(ids)]
        breakdown[name] = {
            "tasks": len(ids),
            "mse_contribution": math.fsum(gaps) / len(task_results),
        }
    return stops, breakdown


def summarize(
    split, original_dirs, harbor_dirs, manifest, *, native_recovery_pins=(), harbor_recovery_pins=()
):
    if split not in ("pilot", "parity"):
        raise ValueError("Expected pilot or parity split")
    count = len(original_dirs)
    if count != len(harbor_dirs) or not 1 <= count <= 3:
        raise ValueError("Expected paired runs: one to three rounds on both sides")
    roots = [path.resolve() for path in (*original_dirs, *harbor_dirs)]
    if len(set(roots)) != len(roots):
        raise ValueError("A run directory cannot be reused")
    tasks = {task["id"]: task for task in manifest["tasks"]}
    expected = {key: tasks[key] for key in manifest["pilot_ids"]} if split == "pilot" else tasks
    generation = {}
    ids_seen = set()
    runs = {
        side: [
            load_run(
                side,
                root,
                expected,
                manifest,
                generation,
                ids_seen,
                # A repeated pilot needs verifiable trial identities across all rounds.
                formal=split == "parity" or count > 1,
                round_number=round_number,
                native_recovery_pins=native_recovery_pins,
                harbor_recovery_pins=harbor_recovery_pins,
            )
            for round_number, root in enumerate(rounds, 1)
        ]
        for side, rounds in (("original", roots[:count]), ("harbor", roots[count:]))
    }

    recoveries = generation.get("native_evaluation_recoveries", [])
    if {r["authorization_sha256"] for r in recoveries} != set(native_recovery_pins):
        raise ValueError("Unused or invalid native evaluation recovery authorization")
    resumed = generation.get("harbor_evaluation_recoveries", [])
    if {r["authorization_sha256"] for r in resumed} != set(harbor_recovery_pins):
        raise ValueError("Unused or invalid Harbor grading recovery authorization")

    pooled = {
        side: [aggregate(list(run.values())) for run in side_runs]
        for side, side_runs in runs.items()
    }
    overall = comparison(pooled, lambda run: run["overall"])
    task_results = {}
    for task_id, task in expected.items():
        rows = {side: [run[task_id] for run in side_runs] for side, side_runs in runs.items()}
        case_keys = rows["original"][0]["function"].keys()
        metrics = {"score": task_reward, "visual": lambda r: fmean(r["prototypes"].values())}
        if task["num_test_cases"]:
            metrics["functional"] = lambda r: fmean(r["function"].values())
        for side_rows in rows.values():
            if any(row["function"].keys() != case_keys for row in side_rows):
                raise ValueError(f"{task_id}: functional-case keys differ across runs")
        task_results[task_id] = {
            metric: comparison(rows, calculate) for metric, calculate in metrics.items()
        }

    levels = {}
    for level in LEVELS:
        ids = [key for key, row in expected.items() if row["level"] == level]
        metrics = ["score", "visual"] if level == "webpage" else ["score", "visual", "functional"]
        level_rows = {
            side: [run["levels"][level] for run in side_runs] for side, side_runs in pooled.items()
        }
        levels[level] = {
            "tasks": len(ids),
            "prototypes": sum(len(expected[key]["prototypes"]) for key in ids),
            "functional_cases": sum(expected[key]["num_test_cases"] for key in ids),
            "pooled": {metric: comparison(level_rows, itemgetter(metric)) for metric in metrics},
            "task_mean_mse": {
                metric: fmean(
                    task_results[key][metric]["harbor_minus_original"] ** 2 for key in ids
                )
                for metric in metrics
            },
        }
    mse = fmean(task["score"]["harbor_minus_original"] ** 2 for task in task_results.values())
    stops, breakdown = termination_diagnostics(runs, task_results)
    coverage, warnings = grading_coverage(runs)
    if split == "pilot" and count > 1:
        warnings.append("Repeated pilot results are diagnostic. Formal parity remains unverified.")
    if resumed:
        warnings.append(
            "Harbor used a separate verifier trial for an unscored build. "
            "Review the linked generation and verification receipts."
        )
    generation["harbor_model_aliases_explicitly_cleared"] = not generation.get(
        "harbor_tasks_without_cleared_model_aliases"
    )
    if not generation["harbor_model_aliases_explicitly_cleared"]:
        warnings.append(
            "Pilot includes Harbor trials whose Fable or subagent model alias was not explicitly cleared. Their scores are diagnostic."
        )
    if generation.get("harbor_tasks_without_resource_evidence"):
        warnings.append(
            "Some pilot trials lack task.toml. Their Harbor resource limits are unverified."
        )
    failures = {
        side: [
            sorted(key for key, row in run.items() if row["status"] == "deployment_failed")
            for run in side_runs
        ]
        for side, side_runs in runs.items()
    }
    return {
        "split": split,
        "tasks_per_run": len(expected),
        "runs_per_side": count,
        "generation": {"agent": "claude-code", **generation},
        "judge_models": judge_models(
            row for side_runs in runs.values() for run in side_runs for row in run.values()
        ),
        "overall": overall,
        "grading_coverage": coverage,
        "warnings": warnings,
        "formal_range_match": overall["ranges_overlap"]
        if split == "parity"
        and count == 3
        and all(r["both_graded_without_agent_stop"] for r in coverage.values())
        else None,
        "task_mean_mse": mse,
        "task_mean_rmse": math.sqrt(mse),
        "levels": levels,
        "tasks": task_results,
        "deployment_failures": failures,
        "agent_terminations": stops,
        "diagnostics": {
            **diagnostics(task_results, levels, failures),
            "task_mean_mse_by_agent_stop": breakdown,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split",
        required=True,
        choices=("pilot", "parity", "historical-10"),
        help="parity reports the five measured sites as a pilot. historical-10 uses the original ten-site protocol.",
    )
    parser.add_argument(
        "--original",
        type=Path,
        action="append",
        required=True,
        help="Native run root containing metrics/. Repeat in run order.",
    )
    parser.add_argument(
        "--harbor",
        type=Path,
        action="append",
        required=True,
        help="Harbor job root containing trial directories. Repeat in run order.",
    )
    parser.add_argument(
        "--native-recovery-sha256",
        action="append",
        default=[],
        metavar="AUTH_SHA256:EVALUATION_RUN_SHA256",
        help="Allow one grading recovery, binding its authorization and pre-score evaluator receipt.",
    )
    parser.add_argument(
        "--harbor-recovery-sha256",
        action="append",
        default=[],
        metavar="AUTH_SHA256:REGRADE_LOCK_SHA256",
        help="Bind a failed Harbor verification to its original coding trial and a fresh verifier lock.",
    )
    args = parser.parse_args()
    try:
        pins = {}
        for pair in args.native_recovery_sha256:
            if not re.fullmatch(r"[0-9a-f]{64}:[0-9a-f]{64}", pair):
                raise ValueError("Expected an authorization SHA-256 and evaluator receipt SHA-256")
            authorization, evaluation = pair.split(":")
            if authorization in pins:
                raise ValueError("Duplicate native evaluation recovery authorization")
            pins[authorization] = evaluation
        harbor_pins = {}
        for pair in args.harbor_recovery_sha256:
            if not re.fullmatch(r"[0-9a-f]{64}:[0-9a-f]{64}", pair):
                raise ValueError("Expected an authorization SHA-256 and regrade lock SHA-256")
            authorization, lock = pair.split(":")
            if authorization in harbor_pins:
                raise ValueError("Duplicate Harbor grading recovery authorization")
            harbor_pins[authorization] = lock
        # Retain the exact protocol names and admission rules from the run receipts.
        # The public parity selection is the pilot until maintainers approve a change.
        protocol = "parity" if args.split == "historical-10" else "pilot"
        report = summarize(
            protocol,
            args.original,
            args.harbor,
            read_json(MANIFEST),
            native_recovery_pins=pins,
            harbor_recovery_pins=harbor_pins,
        )
    except (OSError, ValueError, TypeError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
