#!/usr/bin/env python3
"""Rebuild `src/vimgolf_gym/oracle_solutions.json` from the pinned upstream corpus.

For every challenge it records whether the shipped human solution (a) fits the keystroke
budget the benchmark imposes and (b) actually reproduces the target when replayed. Only
challenges where both hold become tasks, so this is what decides the dataset's contents.

Run it inside the same image the tasks use, because the result depends on the editor build:

    docker run --rm \
      -v "$PWD/src/vimgolf-gym:/adapter:ro" \
      -v "/path/to/challenges:/corpus:ro" \
      -v "$PWD/out:/out" \
      python:3.13-slim-bookworm \
      bash -c "sed -i 's|http://deb.debian.org|https://deb.debian.org|g' \
          /etc/apt/sources.list.d/debian.sources \
        && apt-get update -qq && apt-get install -y -qq --no-install-recommends vim \
        && python3 /adapter/verify_oracle_solutions.py /corpus /out/oracle_solutions.json"

Usage: verify_oracle_solutions.py <challenges_dir> <output_json>
"""

import collections
import json
import pathlib
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "src"))

from vimgolf_gym.grade import sha256_checksum
from vimgolf_gym.keystrokes import escape_for_feedkeys, normalize_text, tokenize

GRADING_VIMRC = (
    pathlib.Path(__file__).resolve().parent
    / "src" / "vimgolf_gym" / "task-template" / "tests" / "grading.vimrc"
)
REPLAY_TIMEOUT_SEC = 10

# A handful of challenges have the benchmark's own name inside the text being edited, which no
# amount of rewording removes without changing the task. They are dropped instead, so that no
# agent-visible file can identify the source.
BENCHMARK_NAME_PATTERN = re.compile(r"vim\s*golf", re.IGNORECASE)

# Some challenges are edits of the benchmark's own leaderboard, so the text carries other
# challenges' ids, their titles and player scores. Matching by shape alone would also drop
# innocent text, so a candidate only counts once it is a real id from this corpus.
IDENTIFIER_SHAPE = re.compile(r"\b[0-9a-f]{24}\b")


def replay(starting_text, keystroke_tokens):
    with tempfile.TemporaryDirectory() as workdir:
        buffer_path = pathlib.Path(workdir) / "input.txt"
        buffer_path.write_text(starting_text)
        command = [
            "vim",
            "-Z",
            "-n",
            "--noplugin",
            "-i", "NONE",
            "+0",
            "-u", str(GRADING_VIMRC),
            "-U", "NONE",
            '+call feedkeys("{}", "t")'.format(escape_for_feedkeys(keystroke_tokens)),
            "--nofork",
            str(buffer_path),
        ]
        status = "replayed"
        try:
            completed = subprocess.run(command, capture_output=True, timeout=REPLAY_TIMEOUT_SEC)
            if completed.returncode != 0:
                status = f"editor_exit_{completed.returncode}"
        except subprocess.TimeoutExpired:
            status = "replay_timeout"
        return buffer_path.read_text(errors="replace"), status


def main():
    challenges_dir = pathlib.Path(sys.argv[1])
    output_path = pathlib.Path(sys.argv[2])

    challenge_dirs = sorted(path for path in challenges_dir.iterdir() if path.is_dir())
    corpus_ids = {path.name for path in challenge_dirs}
    print(f"ASSERTIONS_DECLARED 3", flush=True)
    print(f"corpus_challenges {len(challenge_dirs)}", flush=True)

    records = []
    for index, challenge_dir in enumerate(challenge_dirs, 1):
        challenge = json.loads((challenge_dir / "challenge.json").read_text())
        solution = json.loads((challenge_dir / "worst_solution.json").read_text())
        starting_text = normalize_text(challenge["in"]["data"])
        target_text = normalize_text(challenge["out"]["data"])
        keystroke_tokens = tokenize(solution["solution"])
        max_keystrokes = len(target_text)

        record = {
            "challenge_id": challenge_dir.name,
            "keystroke_count": len(keystroke_tokens),
            "max_keystrokes": max_keystrokes,
            "oracle_matches": False,
        }
        if starting_text == target_text:
            record["exclusion_reason"] = "starting text already equals target"
        elif BENCHMARK_NAME_PATTERN.search(starting_text + target_text):
            record["exclusion_reason"] = "the text being edited names the benchmark"
        elif set(IDENTIFIER_SHAPE.findall(starting_text + target_text)) & corpus_ids:
            record["exclusion_reason"] = "the text being edited contains upstream task identifiers"
        elif len(keystroke_tokens) > max_keystrokes:
            record["exclusion_reason"] = "shipped solution exceeds the keystroke budget"
        else:
            produced, status = replay(starting_text, keystroke_tokens)
            record["replay_status"] = status
            record["oracle_matches"] = sha256_checksum(produced) == sha256_checksum(target_text)
            if not record["oracle_matches"]:
                record["exclusion_reason"] = f"shipped solution did not reproduce the target ({status})"
        records.append(record)
        print(
            f"[{index}/{len(challenge_dirs)}] {record['challenge_id']} "
            f"keys={record['keystroke_count']} budget={max_keystrokes} "
            f"oracle_matches={record['oracle_matches']}",
            flush=True,
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(records, indent=2) + "\n")

    verified = [record for record in records if record["oracle_matches"]]
    reasons = collections.Counter(
        record["exclusion_reason"] for record in records if not record["oracle_matches"]
    )
    print(f"corpus_total {len(records)}", flush=True)
    for reason, count in sorted(reasons.items()):
        print(f"excluded [{reason}] {count}", flush=True)
    print(f"excluded_total {len(records) - len(verified)}", flush=True)
    print(f"verified_tasks {len(verified)}", flush=True)

    assert len(records) == len(challenge_dirs), "record count does not cover the corpus"
    assert verified, "no shipped solution reproduced its target"
    assert all(
        record["oracle_matches"] or record.get("exclusion_reason") for record in records
    ), "an excluded challenge has no recorded reason"
    print("ASSERTIONS_PASSED 3", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
