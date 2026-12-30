"""Evidence checks for exporting parity runs. Never execute a submitted file."""

import hashlib
import json


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def decode(text):
    return json.loads(text, object_pairs_hook=_unique, parse_constant=_invalid_number)


def _invalid_number(value):
    raise ValueError(f"Non-finite JSON number: {value}")


def read(file):
    return decode(file.read_text(encoding="utf-8"))


def check_native(folder, expected, model):
    config = read(folder / "config.json")
    if (
        config["task"] != "prove"
        or config["mode"] != "agent"
        or config["model"] != model
        or not model.get("model_id")
        or not model.get("cli_versions")
        or not config["started"]
        or config["n_items"] != len(expected)
        or sorted(config["item_ids"]) != sorted(expected)
    ):
        raise ValueError("Native run does not match the frozen panel and model")
    pending = dict(expected)
    with (folder / "answers.jsonl").open() as stream:
        for line in stream:
            row = decode(line)
            status = pending.pop(row["id"], None)
            if (
                not status
                or row["mode"] != "agent"
                or row["model"] != model["alias"]
                or row.get("error")
                or row.get("egress_suspect")
                or row.get("nl_mode") != "statement"
            ):
                raise ValueError("Review native answer or run provenance")
            stopped = any(
                row.get(k) for k in ("timed_out", "action_cap_hit", "cost_cap_hit")
            )
            if stopped != (status == "budget") or (
                row.get("returncode") != 0 and not stopped
            ):
                raise ValueError("Review native agent stop status")
            filename = row.get("completed_file")
            if not filename:
                if status != "no_answer":
                    raise ValueError("Review absent native answer")
                continue
            file = folder / "sessions" / filename
            if (
                filename != row["id"] + ".final.lean"
                or file.is_symlink()
                or not file.is_file()
            ):
                raise ValueError("Missing or invalid native submission")
    if pending:
        raise ValueError("Missing native answers")
    # One identity per captured native run, independent of its label and folder.
    return hashlib.sha256((folder / "config.json").read_bytes()).hexdigest()


def check_harbor(result, report, protocol):
    task = report["id"]
    agent = result["agent_info"]
    if (
        agent != protocol["harbor_agent"]
        or agent["name"] == "oracle"
        or not agent["version"]
        or not (agent["model_info"] or {}).get("name")
        or not result.get("finished_at")
    ):
        raise ValueError("Wrong agent, missing model or unfinished trial")
    expected = protocol["task_checksums"].get(task)
    if not expected or result["task_checksum"] != expected:
        raise ValueError(f"Task checksum mismatch: {task}")
    if not result["config"].get("job_id"):
        raise ValueError("Missing Harbor job ID")
