"""Verify separate grading of a previously exported native generation.

The caller separately pins the authorization and the evaluator's startup receipt before grading.
The collector archives both input tree manifests before deployment and binds the
new metrics to the reserved evaluation. Original and evaluation UUIDs stay distinct.
"""

import hashlib
import math
import posixpath
import re
from datetime import datetime
from pathlib import PurePosixPath
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .generation_timeout import native_deadline


def require(condition, description):
    if not condition:
        raise ValueError(f"Invalid native evaluation recovery: {description}")


def sha(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value), "SHA-256 digest")
    return value


def epoch(value):
    require(type(value) in (int, float) and math.isfinite(value) and value > 0, "timestamp")
    return value


def interval(raw, timezone):
    stamps = []
    for key in ("start_time", "end_time"):
        value = raw.get(key)
        require(isinstance(value, str), key)
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone)
            require(stamp.utcoffset() == stamp.replace(fold=1).utcoffset(), "ambiguous local time")
        stamps.append(stamp.timestamp())
    require(stamps[0] < stamps[1], "empty or reversed execution interval")
    return stamps


def verify_tree(tree, name, generation_result_sha):
    entries = tree.get("entries")
    require(isinstance(entries, list), "missing input tree")
    paths = {}
    excluded = {"test_results", "evaluation_result.json", ".playwright-cli"}
    for row in entries:
        require(isinstance(row, dict) and isinstance(row.get("path"), str), "invalid tree entry")
        path = PurePosixPath(row["path"])
        require(
            path.parts
            and not path.is_absolute()
            and ".." not in path.parts
            and str(path) == row["path"]
            and path.parts[0] not in excluded
            and (len(path.parts) == 1 or paths.get(str(path.parent), {}).get("type") == "dir"),
            "invalid input path",
        )
        kind = row.get("type")
        require(kind in ("dir", "file", "symlink"), "unsupported input type")
        keys = {"path", "type", "mode"}
        if kind == "file":
            keys.add("sha256")
            sha(row.get("sha256"))
        elif kind == "symlink":
            keys.add("target")
            target = row.get("target")
            require(
                isinstance(target, str)
                and target
                and not target.startswith("/")
                and ".." not in PurePosixPath(posixpath.normpath(path.parent / target)).parts,
                "link target",
            )
        require(
            set(row) == keys and type(row["mode"]) is int and 0 <= row["mode"] <= 0o7777,
            "input tree fields or mode",
        )
        require(str(path) not in paths, "duplicate input path")
        paths[str(path)] = row
    require(list(paths) == sorted(paths), "unsorted input paths")
    require(paths.get("start.sh", {}).get("type") == "file", "missing generated start.sh")
    require(
        paths.get(f"results/{name}.json", {}).get("sha256") == generation_result_sha,
        "export lacks original generation result",
    )


def verify_evaluation_recovery(folder, task, original, metrics, pins, round_number, read):
    """Read only fixed evidence paths. The caller applies its normal file/symlink checks."""
    plan_path = folder / "authorization.json"
    # Read via the caller first to reject symlinks, then bind the parsed bytes.
    read(plan_path)
    pin = hashlib.sha256(plan_path.read_bytes()).hexdigest()
    require(
        isinstance(pins, dict) and pin in pins, "authorization SHA-256 was not explicitly pinned"
    )
    plan = read(plan_path, sha256=pin)
    kind = plan.get("kind", "grading_interruption")
    require(
        kind in ("grading_interruption", "first_grade_after_timeout", "container_creation_failure"),
        "evaluation type",
    )
    deferred = kind == "first_grade_after_timeout"

    def bound(filename, evidence, key):
        return read(folder / filename, sha256=sha(evidence.get(key)))

    task_id = task["id"]
    level, name = task_id.split("/")
    require(
        plan.get("task_id") == task_id
        and type(plan.get("round")) is int
        and plan["round"] == round_number
        and round_number in (1, 2, 3),
        "reservation slot",
    )
    original_label = plan.get("source_label")
    new_label = plan.get("evaluation_label")
    require(
        all(isinstance(v, str) and v.strip() for v in (original_label, new_label))
        and original_label != new_label,
        "distinct execution labels",
    )
    require(plan.get("generation_id") == original.get("run_id"), "reserved generation ID")
    require(
        read(folder.parent / "run.json", sha256=sha(plan.get("generation_run_sha256"))) == original,
        "generation receipt",
    )
    incident = bound("incident.json", plan, "incident_sha256")
    trials = incident.get("trials")
    require(isinstance(trials, dict), "missing incident trial records")
    affected = trials.get(original_label)
    require(isinstance(affected, dict), "missing incident trial")
    require(
        affected.get("task") == task_id
        and affected.get("side") == "original"
        and affected.get("phase") == ("before_grading" if deferred else "grading")
        and affected.get("metric_present_at_hold") is False
        and affected.get("new_label") == new_label,
        "incident or replacement identity",
    )
    source = bound("generation-result.json", plan, "generation_result_sha256")
    if deferred:
        failure = bound("generation-failure.json", plan, "generation_failure_sha256")
        require(
            failure
            == {
                "id": task_id,
                "status": "infrastructure_error",
                "category": "workflow_runner",
                "reason": "Native generation did not complete",
            }
            and affected.get("confirmed_export") is True
            and type(affected.get("prior_judge_requests")) is int
            and affected["prior_judge_requests"] == 0
            and "prior_evaluation_result_sha256" not in plan
            and not (folder / "prior-evaluation-result.json").exists(),
            "expected an ungraded export",
        )
        require(source.get("name") == name, "generation project")
        native_deadline(source, original["timeout_sec"])
    else:
        prior = bound("prior-evaluation-result.json", plan, "prior_evaluation_result_sha256")
    source_tree = bound("source-tree.json", plan, "source_tree_sha256")
    verify_tree(source_tree, name, plan["generation_result_sha256"])

    link = read(folder / "evaluation-link.json")
    require(
        link.get("evaluation_label") == new_label
        and sha(link.get("runner_sha256")) == sha(plan.get("runner_sha256")),
        "evaluation label or runner revision",
    )
    require(
        sha(link.get("replay_tree_sha256")) == plan["source_tree_sha256"], "replay tree differs"
    )
    bound("replay-tree.json", link, "replay_tree_sha256")
    require(
        sha(link.get("evaluation_run_sha256")) == sha(pins[pin]),
        "evaluation startup receipt differs from the independent pre-score pin",
    )
    evaluation = bound("evaluation-run.json", link, "evaluation_run_sha256")
    completed = bound("evaluation-result.json", link, "evaluation_result_sha256")
    require(
        read(folder.parent / "metrics.json", sha256=sha(link.get("metrics_sha256"))) == metrics,
        "evaluation metrics",
    )
    require(
        evaluation.get("mode") == "frozen_candidate"
        and evaluation.get("coding_env_overrides") == {}
        and evaluation.get("run_id") == link.get("evaluation_id")
        and evaluation.get("run_id") == metrics.get("run_id"),
        "evaluation receipt identity",
    )
    role_fields = {"mode", "run_id", "coding_env_overrides"}
    require(
        all(
            k in original
            for k in (
                "website_user",
                "judge_working_directory",
                "readiness",
                "upstream_revision",
                "dataset_revision",
                "runtime_image_id",
            )
        )
        and {k: v for k, v in original.items() if k not in role_fields}
        == {k: v for k, v in evaluation.items() if k not in role_fields},
        "evaluation settings",
    )

    require(
        all(
            r.get("project") == name
            and r.get("task_type") == level
            and r.get("framework") == "claude_code"
            and r.get("model") == original["coding_model"]
            for r in ((source, completed) if deferred else (source, prior, completed))
        ),
        "upstream task, model or framework",
    )
    stream = source.get("conversation")
    require(isinstance(stream, list), "missing generation transcript")
    ends = [e for e in stream if isinstance(e, dict) and e.get("type") == "result"]
    require(
        deferred
        or (
            source.get("status") == "success"
            and source.get("name") == name
            and source.get("error") is None
            and type(source.get("attempt_count")) is int
            and source["attempt_count"] == 1
            and type(source.get("retry_count")) is int
            and source["retry_count"] == 0
            and len(ends) == 1
            and ends[0].get("subtype") == "success"
            and ends[0].get("is_error") is False
            and ends[0].get("api_error_status") is None
            and ends[0].get("terminal_reason") != "rapid_refill_breaker"
        ),
        "generation did not complete successfully in one attempt",
    )
    require(metrics.get("agent_termination") is None, "evaluation cannot supply an agent outcome")
    if metrics["status"] == "graded":
        require(
            completed.get("status") == "success" and not completed.get("error"),
            "incomplete upstream evaluation",
        )
        events = metrics.get("workflow_events")
        require(
            isinstance(events, list)
            and len(events) == task["workflow_steps"]
            and all(
                isinstance(e, dict) and type(e.get("workflow")) is int and e["workflow"] == i
                for i, e in enumerate(events)
            ),
            "incomplete workflow evidence",
        )
        scored = set()
        for event in events:
            captured, judged = event.get("captured"), event.get("scored")
            require(
                isinstance(captured, list)
                and isinstance(judged, list)
                and all(isinstance(v, str) for v in captured + judged)
                and set(judged) <= set(captured),
                "incomplete visual checkpoint",
            )
            scored.update(judged)
        require(scored == metrics["prototypes"].keys(), "unscored prototypes")
    else:
        require(
            metrics.get("deployment") == "service_not_ready"
            and completed.get("status") == "error"
            and completed.get("error") == "Service failed to start: port 3000 not available",
            "invalid deployment failure",
        )

    try:
        timezone = ZoneInfo(plan.get("timezone", ""))
    except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Invalid native evaluation recovery timezone") from exc
    _, built = interval(source, timezone)
    new_start, new_finish = interval(completed, timezone)
    detected, filed = epoch(affected.get("when")), epoch(incident.get("time"))
    approved = epoch(plan.get("authorized_at"))
    if not deferred:
        old_start, old_finish = interval(prior, timezone)
        if kind == "container_creation_failure":
            # Docker stop may finish before --rm releases the deterministic build name.
            # This incident is only visible after the evaluator exits, before any grade.
            failure = bound("generation-failure.json", plan, "generation_failure_sha256")
            require(
                failure
                == {
                    "id": task_id,
                    "status": "infrastructure_error",
                    "category": "workflow_runner",
                    "reason": "Native evaluator or judge did not complete",
                }
                and prior.get("status") == "error"
                and prior.get("error") == "Failed to create container"
                and type(affected.get("prior_judge_requests")) is int
                and affected["prior_judge_requests"] == 0,
                "expected a failed container creation with no evaluation",
            )
            events = incident.get("events_ns")
            expected_name = f"{level}_{name}_claude_code_{original['coding_model']}"
            require(
                isinstance(events, dict)
                and "create" not in events
                and all(type(events.get(k)) is int for k in ("die", "destroy"))
                and incident.get("container") == expected_name
                and events["die"] / 1e9 <= old_start < old_finish <= events["destroy"] / 1e9
                and built <= old_start < old_finish <= detected <= filed <= approved,
                "Docker removal timing or container identity",
            )
        else:
            require(
                built <= old_start <= detected <= filed <= old_finish <= approved,
                "initial evaluation chronology",
            )
    require(
        built
        <= detected
        <= filed
        <= approved
        <= epoch(link.get("started_at"))
        <= new_start
        < new_finish
        <= epoch(link.get("finished_at")),
        "execution chronology",
    )
    return {
        "kind": kind,
        "task_id": task_id,
        "round": round_number,
        "side": "original",
        "generation_id": original["run_id"],
        "evaluation_id": evaluation["run_id"],
        "source_label": original_label,
        "evaluation_label": new_label,
        "authorization_sha256": pin,
        "evaluation_run_sha256": pins[pin],
        "incident_sha256": plan["incident_sha256"],
        "input_tree_sha256": plan["source_tree_sha256"],
        "evaluation_started_at": link["started_at"],
        "evaluation_finished_at": link["finished_at"],
    }
