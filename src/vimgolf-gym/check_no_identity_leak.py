#!/usr/bin/env python3
"""Check that nothing the agent can read identifies where these tasks come from.

Scans the agent-visible files of every generated task — `instruction.md` and everything under
`environment/workspace/` — for the benchmark's name, its website, upstream task identifiers, or
wording that frames the task as a benchmark, and checks their filenames against an allowlist
since a filename is agent-visible too. The rest of a task directory (`tests/`,
`solution/`, `task.toml`, the Dockerfile) is never readable from inside the container.

Usage: check_no_identity_leak.py <generated_dataset_dir>
"""

import json
import pathlib
import re
import sys

AGENT_VISIBLE = ("instruction.md", "environment/workspace")

# Filenames are agent-visible too, so they are an allowlist rather than a pattern check.
EXPECTED_AGENT_VISIBLE_NAMES = {"instruction.md", "input.txt", "target.txt"}

FORBIDDEN = {
    "benchmark name": re.compile(r"vim\s*golf", re.IGNORECASE),
    "benchmark website": re.compile(r"vimgolf\.com", re.IGNORECASE),
    # Written as two pieces so this file does not itself trip the repository's canary check.
    "canary": re.compile(r"canary" + r"\s+GUID", re.IGNORECASE),
}

# An upstream id is only a leak if it actually maps back to the source corpus, so candidates are
# matched by shape and then tested for membership. Shape alone over-reports: one challenge's
# target text contains a row of 24 ASCII-art zeros.
IDENTIFIER_LABEL = "upstream identifier"
IDENTIFIER_SHAPE = re.compile(r"\b[0-9a-f]{24}\b")
ORACLE_SOLUTIONS = pathlib.Path(__file__).resolve().parent / "src" / "vimgolf_gym" / "oracle_solutions.json"

# Only applied to the prose this adapter writes. The text the agent edits is arbitrary source
# material, where words like `eval` are ordinary identifiers rather than framing.
FORBIDDEN_IN_PROSE = {
    "framed as an evaluation": re.compile(
        r"\b(benchmark|evaluation|dataset|leaderboard|test case)\b", re.IGNORECASE
    ),
}


def agent_visible_files(task_dir):
    for relative in AGENT_VISIBLE:
        path = task_dir / relative
        if path.is_file():
            yield path
        elif path.is_dir():
            for child in sorted(path.rglob("*")):
                if child.is_file():
                    yield child


def main():
    dataset_dir = pathlib.Path(sys.argv[1])
    task_dirs = sorted(path for path in dataset_dir.iterdir() if path.is_dir())
    if not task_dirs:
        raise SystemExit(f"no task directories under {dataset_dir}")

    corpus_ids = {
        record["challenge_id"] for record in json.loads(ORACLE_SOLUTIONS.read_text())
    }
    all_patterns = {**FORBIDDEN, **FORBIDDEN_IN_PROSE}
    checked_labels = list(all_patterns) + [IDENTIFIER_LABEL]
    print(f"ASSERTIONS_DECLARED {len(checked_labels) + 2}")
    print(f"tasks_scanned {len(task_dirs)}")
    print(f"corpus_identifiers {len(corpus_ids)}")

    files_scanned = 0
    findings = []
    unexpected_names = []
    for task_dir in task_dirs:
        for path in agent_visible_files(task_dir):
            files_scanned += 1
            if path.name not in EXPECTED_AGENT_VISIBLE_NAMES:
                unexpected_names.append(path.relative_to(dataset_dir))
            text = path.read_text(errors="replace")
            patterns = dict(FORBIDDEN)
            if path.name == "instruction.md":
                patterns.update(FORBIDDEN_IN_PROSE)
            for label, pattern in patterns.items():
                match = pattern.search(text)
                if match:
                    findings.append((label, path.relative_to(dataset_dir), match.group(0)))
            for identifier in sorted(set(IDENTIFIER_SHAPE.findall(text)) & corpus_ids):
                findings.append((IDENTIFIER_LABEL, path.relative_to(dataset_dir), identifier))

    print(f"agent_visible_files_scanned {files_scanned}")
    print(f"unexpected_agent_visible_names {len(unexpected_names)}")
    for relative_path in unexpected_names[:40]:
        print(f"  [unexpected filename] {relative_path}")
    print(f"findings {len(findings)}")
    for label, relative_path, matched in findings[:40]:
        print(f"  [{label}] {relative_path}: {matched!r}")

    assert files_scanned == 3 * len(task_dirs), (
        f"expected 3 agent-visible files per task, scanned {files_scanned} for {len(task_dirs)} tasks"
    )
    assert not unexpected_names, (
        f"{len(unexpected_names)} agent-visible filename(s) outside the allowlist, "
        f"first is {unexpected_names[0]}"
    )
    for label in checked_labels:
        hits = [finding for finding in findings if finding[0] == label]
        assert not hits, f"{label}: {len(hits)} agent-visible file(s) leak, first is {hits[0][1]}"
    print(f"ASSERTIONS_PASSED {len(checked_labels) + 2}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
