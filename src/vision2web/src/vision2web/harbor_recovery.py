"""Pair one interrupted Harbor verification with the original generation.

A regrade supplies only the missing verifier result. The original generation
keeps its UUID, transcript and input tree. Both the authorization and the
regrade lock must have been pinned before a score was available.
"""

import hashlib
import json
import posixpath
import re
import stat
from datetime import datetime
from pathlib import PurePosixPath


def require(ok, why):
    if not ok:
        raise ValueError(f"Invalid Harbor grading recovery: {why}")


def sha(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value), "digest")
    return value


def timestamp(value):
    require(isinstance(value, str), "timestamp")
    t = datetime.fromisoformat(value)
    require(t.tzinfo is not None, "timestamp without timezone")
    return t.timestamp()


def verify_submission(original, restored, expected):
    """Check the generated file list without opening or executing site code."""
    raw = json.dumps(original, sort_keys=True, separators=(",", ":")).encode()
    require(
        expected == {"entries": len(original), "sha256": hashlib.sha256(raw).hexdigest()},
        "submitted website fingerprint",
    )
    require(original.keys() == restored.keys() and "start.sh" in original, "website paths")
    for name, entry in original.items():
        path = PurePosixPath(name)
        require(
            path.parts and str(path) == name and not path.is_absolute() and ".." not in path.parts,
            "relative paths",
        )
        if len(path.parts) > 1:
            parent = original.get(path.parent.as_posix())
            require(
                isinstance(parent, list) and len(parent) == 2 and parent[1] == "dir",
                "missing directory",
            )
        require(isinstance(entry, list) and len(entry) in (2, 3) and type(entry[0]) is int, "entry")
        mode = entry[0]
        if stat.S_ISREG(mode):
            require(len(entry) == 3 and type(entry[1]) is int and entry[1] >= 0, "file length")
            sha(entry[2])
        elif stat.S_ISDIR(mode):
            require(entry[1:] == ["dir"] and name != "start.sh", "directory")
        else:
            # Harbor's regrade command materializes relative package executable links.
            require(
                stat.S_ISLNK(mode)
                and len(entry) == 3
                and entry[1] == "link"
                and path.parts[0] == "node_modules"
                and path.parent.name == ".bin",
                "unsupported link",
            )
            target = entry[2]
            require(
                isinstance(target, str) and target and not target.startswith("/"), "link target"
            )
            dest = posixpath.normpath(str(path.parent / target))
            entry = original.get(dest)
            require(
                isinstance(entry, list)
                and len(entry) == 3
                and type(entry[0]) is int
                and stat.S_ISREG(entry[0]),
                "unresolved package executable",
            )
        require(entry == restored[name], "website file changed")


def verify_harbor_recovery(folder, trial, task_id, record, pins, round_number, read):
    auth = folder / "authorization.json"
    read(auth)
    pin = hashlib.sha256(auth.read_bytes()).hexdigest()
    require(isinstance(pins, dict) and pin in pins, "missing authorization")
    plan = read(auth, sha256=pin)
    require(
        plan.get("method") == "harbor trials regrade"
        and plan.get("project") == task_id
        and type(plan.get("round")) is int
        and plan["round"] == round_number
        and round_number in (1, 2, 3),
        "task or round",
    )
    source = read(folder / "source-result.json", sha256=sha(plan.get("source_result")))
    origin = read(folder / "source-lock.json", sha256=sha(plan.get("source_lock")))
    current = read(folder.parent / "lock.json", sha256=sha(pins[pin]))
    incident = read(folder / "incident.json", sha256=sha(plan.get("incident_sha256")))
    label = plan.get("source_label")
    require(
        isinstance(label, str) and label and isinstance(incident.get("trials"), dict),
        "interruption record",
    )
    previous = incident["trials"].get(label)
    require(
        isinstance(previous, dict)
        and previous.get("phase") == "grading"
        and previous.get("side") == "harbor"
        and previous.get("task") == task_id
        and previous.get("metric_present_at_hold") is False
        and previous.get("observed_agent_stop") == "success"
        and previous.get("source_result_sha256") == plan["source_result"]
        and previous.get("source_lock_sha256") == plan["source_lock"]
        and isinstance(plan.get("evaluation_label"), str)
        and plan["evaluation_label"].strip()
        and previous.get("new_label") == plan.get("evaluation_label") != label,
        "interruption identity",
    )
    failure = read(
        folder / "source-failure.json", sha256=sha(previous.get("source_failure_sha256"))
    )
    require(
        failure.get("id") == task_id
        and failure.get("status") == "infrastructure_error"
        and failure.get("category") == "visual_evidence",
        "original verifier failure",
    )
    error = source.get("exception_info") or {}
    require(
        source.get("reward_valid") is False
        and "verifier_result" in source
        and source["verifier_result"] is None
        and error.get("exception_type") == "RewardFileNotFoundError"
        and error.get("policy_override") is None
        and not source.get("step_results"),
        "unscored source required",
    )
    require(
        trial.get("exception_info") is None
        and trial.get("reward_valid") is True
        and "agent_execution" in trial
        and trial["agent_execution"] is None
        and not trial.get("step_results"),
        "regrade must run only the verifier",
    )
    config = source["config"]
    updated = trial["config"]
    ref = updated["source_trial"]
    source_id = source["id"]
    require(
        config.get("source_trial") is None
        and not origin.get("source_trial")
        and source_id == previous["source_trial"] == plan.get("source_trial") == ref.get("trial_id")
        and source_id != trial["id"]
        and ref.get("type") == "local"
        and ref.get("action") == "regrade"
        and PurePosixPath(ref.get("path", "")).name
        == source["trial_name"]
        == previous["source_name"]
        and trial["trial_name"] == plan.get("evaluation_trial_name") != source["trial_name"],
        "wrong source trial",
    )
    require(
        source["task_name"] == trial["task_name"]
        and source["agent_info"] == trial["agent_info"]
        and source.get("agent_result") == trial.get("agent_result")
        and source.get("verifier_environment_mode") == "separate",
        "changed coding session",
    )
    ignored = {"job_id", "trial_name", "trials_dir", "source_trial"}

    def protocol(obj):
        return {k: v for k, v in obj.items() if k not in ignored}

    require(
        protocol(config) == protocol(updated)
        and {**origin, "source_trial": {**ref, "task": origin["task"]}} == current
        and re.fullmatch(r"sha256:[0-9a-f]{64}", origin["task"]["digest"])
        and origin["task"]["digest"] == plan.get("source_task") == previous["task_digest"],
        "changed task or execution settings",
    )
    judges = {"VISION2WEB_" + key: value for key, value in record["judge_models"].items()}
    require(
        config["verifier"].get("disable") is False
        and judges == plan["judges"] == config["verifier"]["env"]
        and origin["verifier"]["env"] == judges,
        "changed judges",
    )
    require(
        type(incident["time"]) in (float, int)
        and type(plan["time"]) in (float, int)
        and timestamp(source["agent_execution"]["started_at"])
        < timestamp(source["agent_execution"]["finished_at"])
        <= timestamp(source["verifier"]["started_at"])
        <= timestamp(source["verifier"]["finished_at"])
        <= timestamp(error.get("occurred_at"))
        <= timestamp(source["finished_at"])
        <= incident["time"]
        <= plan["time"]
        <= timestamp(trial["started_at"])
        <= timestamp(trial["verifier"]["started_at"])
        < timestamp(trial["verifier"]["finished_at"])
        <= timestamp(trial["finished_at"]),
        "phase order",
    )
    transcript = folder.parent / "agent/claude-code.txt"
    # The caller has checked that this is a regular, unlinked terminal transcript.
    with transcript.open("rb") as stream:
        require(
            hashlib.file_digest(stream, "sha256").hexdigest()
            == plan["source_web_agent"]
            == previous["transcript_sha256"],
            "changed session transcript",
        )
    require(plan["source_artifacts"] == previous["source_artifacts"], "input identity")
    verify_submission(
        read(folder / "source-files.json"),
        read(folder / "restored-files.json"),
        plan["source_artifacts"],
    )
    return {
        "task": task_id,
        "round": round_number,
        "source_trial": source_id,
        "evaluation_trial": trial["id"],
        "authorization_sha256": pin,
        "lock_sha256": pins[pin],
        "source_artifacts": plan["source_artifacts"],
    }
