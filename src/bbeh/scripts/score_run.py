"""Score one completed BBEH Mini run and carry its identity into compare.py.

Run from src/bbeh. Keep profiles outside the raw and normalized score directories.

uv run python scripts/score_run.py harbor jobs/1 --profile profiles/harbor-1.json > harbor/1.json
uv run python scripts/score_run.py original raw/1 --profile profiles/original-1.json --source-dir ../bbeh-repo > original/1.json

See scripts/parity.md for the profile schema and which fields require a launcher log.
"""

import argparse
import contextlib
import hashlib
import io
import json
from pathlib import Path

from bbeh.adapter import fetch, select
from bbeh.parity import check_harbor, package, read_json, require_match, validate_profile


def original_scores(directory: Path, source: Path, profile: dict) -> dict:
    validate_profile(profile, "original")
    selection = select("parity")
    if {path.stem for path in directory.glob("*.json")} != set(selection):
        raise ValueError("Expected exactly one original record per parity example")
    examples = json.loads(fetch("bbeh/mini/data.json", source))["examples"]
    # Execute only the original file whose bytes match the pinned SHA-256.
    evaluator = {}
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(fetch("bbeh/evaluate.py", source), "evaluate.py", "exec"), evaluator)
    scores = {}
    for key, (row, _) in selection.items():
        record = read_json(directory / f"{key}.json")
        if not isinstance(record, dict):
            raise ValueError(f"Malformed upstream record for {key}")
        instruction = examples[row - 1]["input"].lstrip("\n") + (
            "\n\nWrite your final answer to `/workspace/answer.txt` as UTF-8 text.\n"
        )
        expected = {
            "task_id": key, "model": profile["model"], "agent": profile["agent"],
            "version": profile["agent_version"], "timeout_sec": profile["settings"]["timeout_sec"],
            "native_tool_calling": profile["settings"]["native_tool_calling"],
            "prompt_sha256": hashlib.sha256(instruction.encode()).hexdigest(),
        }
        for field, value in expected.items():
            require_match(record.get(field), value, f"{key} {field}")
        if "driver_revision" in record:
            require_match(record["driver_revision"], profile["driver_revision"], "driver revision")
        for field, value in profile["settings"].items():
            if field in record:
                require_match(record[field], value, field)
        if record.get("completed") is not True or "answer" not in record:
            raise ValueError(f"Incomplete upstream record for {key}")
        answer = record["answer"]
        if answer is not None and not isinstance(answer, str):
            raise ValueError(f"Malformed answer for {key}")
        reference = examples[row - 1]["target"]
        scores[key] = int(answer is not None and evaluator["evaluate_correctness"](answer, reference))
    return package(profile, scores)


def harbor_scores(job: Path, profile: dict) -> dict:
    validate_profile(profile, "harbor")
    selection = select("parity")
    scores = {}
    for path in sorted(job.glob("*/result.json")):
        trial = read_json(path)
        if not isinstance(trial, dict) or not isinstance(trial.get("task_name"), str):
            raise ValueError(f"Missing Harbor task name in {path}")
        name = trial["task_name"]
        key = name.removeprefix("google-deepmind/")
        if name == key or key not in selection or key in scores:
            raise ValueError(f"Unexpected or duplicate trial for {name}")
        if (not trial.get("finished_at") or trial.get("exception_info") is not None
                or trial.get("reward_valid") is not True or trial.get("verifier_environment_mode") != "separate"):
            raise ValueError(f"Invalid trial for {name}")
        check_harbor(trial, profile)
        score = trial["verifier_result"]["rewards"]["reward"]
        if type(score) not in (int, float) or score not in (0, 1):
            raise ValueError(f"Invalid score for {name}")
        scores[key] = int(score)
    return package(profile, scores)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("side", choices=["original", "harbor"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--profile", type=Path, required=True, help="Effective settings recorded for this run")
    parser.add_argument("--source-dir", type=Path, help="Pinned upstream repository (original side only)")
    args = parser.parse_args()
    if (args.source_dir is not None) != (args.side == "original"):
        parser.error("Provide --source-dir only and always for original runs")
    try:
        profile = read_json(args.profile)
        if args.side == "original":
            run = original_scores(args.directory, args.source_dir, profile)
        else:
            run = harbor_scores(args.directory, profile)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(run, sort_keys=True))


if __name__ == "__main__":
    main()
