"""Normalize a single completed run to the JSON input expected by compare.py.

From src/bbeh, use one folder per side and repetition. For example:

uv run python scripts/score_run.py harbor jobs/run1 > harbor/1.json
uv run python scripts/score_run.py original raw/run1 --source-dir ../bbeh-repo > original/1.json

The independent original runner must emit one <task-id>.json per example
with a boolean completed field and a string answer (null for no submission).
Its observations come from the upstream prompt, not a Harbor result folder.
"""

import argparse
import contextlib
import io
import json
from pathlib import Path

from bbeh.adapter import fetch, select


def original_scores(directory: Path, source: Path) -> dict[str, int]:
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
        record = json.loads((directory / f"{key}.json").read_text(encoding="utf-8"))
        if record.get("completed") is not True or "answer" not in record:
            raise ValueError(f"Incomplete upstream record for {key}")
        answer = record["answer"]
        if answer is not None and not isinstance(answer, str):
            raise ValueError(f"Malformed answer for {key}")
        reference = examples[row - 1]["target"]
        scores[key] = int(answer is not None and evaluator["evaluate_correctness"](answer, reference))
    return scores


def harbor_scores(job: Path) -> dict[str, int]:
    selection = select("parity")
    scores, identities = {}, set()
    for path in sorted(job.glob("*/result.json")):
        trial = json.loads(path.read_text(encoding="utf-8"))
        name = trial["task_name"]
        key = name.removeprefix("google-deepmind/")
        if name == key or key not in selection or key in scores:
            raise ValueError(f"Unexpected or duplicate trial for {name}")
        if (not trial.get("finished_at") or trial.get("exception_info") is not None
                or trial.get("reward_valid") is not True or trial.get("verifier_environment_mode") != "separate"):
            raise ValueError(f"Invalid trial for {name}")
        agent = trial["agent_info"]
        model = agent.get("model_info") or {}
        if agent["name"] in {"oracle", "nop"} or not agent.get("version") or not model.get("name"):
            raise ValueError(f"Expected a model trial for {name}")
        identities.add((agent["name"], agent["version"], model.get("provider"), model["name"]))
        score = trial["verifier_result"]["rewards"]["reward"]
        if type(score) not in (int, float) or score not in (0, 1):
            raise ValueError(f"Invalid score for {name}")
        scores[key] = int(score)
    if scores.keys() != selection.keys() or len(identities) != 1:
        raise ValueError("Expected one agent and model on the exact 46-example parity split")
    return scores


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("side", choices=["original", "harbor"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--source-dir", type=Path, help="Pinned upstream repository (original side only)")
    args = parser.parse_args()
    if (args.source_dir is not None) != (args.side == "original"):
        parser.error("Provide --source-dir only and always for original runs")
    try:
        if args.side == "original":
            scores = original_scores(args.directory, args.source_dir)
        else:
            scores = harbor_scores(args.directory)
    except (KeyError, OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(scores, sort_keys=True))


if __name__ == "__main__":
    main()
