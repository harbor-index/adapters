"""Check answer transfers before using a Harbor job for parity."""

import argparse
import json
from pathlib import Path

ANSWER = "/workspace/answer.json"


def check_job(job: Path) -> int:
    summary = json.loads((job / "result.json").read_text())
    expected = summary["n_total_trials"]
    results = sorted(job.glob("*/result.json"))
    if (
        not summary["finished_at"]
        or not expected
        or summary["stats"]["n_completed_trials"] != expected
        or len(results) != expected
    ):
        raise ValueError(f"{job}: expected {expected} completed trials")

    # Check every trial, including zeros. A failed download can look like no answer.
    missing = []
    for result in results:
        trial = result.parent
        manifest = trial / "artifacts/manifest.json"
        entries = json.loads(manifest.read_text())
        answers = [entry for entry in entries if entry["source"] == ANSWER]
        destination = "artifacts" + ANSWER
        file = trial / destination
        if (
            len(answers) != 1
            or answers[0]["status"] != "ok"
            or answers[0]["type"] != "file"
            or answers[0]["destination"] != destination
            or file.is_symlink()
            or not file.is_file()
        ):
            missing.append(trial.name)
    if missing:
        raise ValueError(f"Check {ANSWER} collection for: {', '.join(missing)}")
    return len(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path, help="Completed Harbor job directory")
    try:
        count = check_job(parser.parse_args().job)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    print(f"Verified {count} answer transfers.")
