"""Check generated verifiers against all 100 published rows without running an agent."""

import argparse
import shlex
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from urllib.request import urlopen

import pyarrow.parquet as pq

from beyondaime.adapter import SOURCE, BeyondAIMEAdapter


def check_release(source: Path, root: Path) -> None:
    dataset = root / "tasks"
    # The unmodified generator checks the release digest before parsing the file.
    generated, skipped = BeyondAIMEAdapter(dataset, source=source).run()
    rows = pq.read_table(source).to_pylist()
    if (generated, skipped, len(rows)) != (100, 0, 100):
        raise ValueError("Expected a fresh conversion of all 100 rows")

    counts = Counter()
    submission = root / "answer.txt"
    reward = root / "verifier/reward.txt"
    for index, row in enumerate(rows, 1):
        task = dataset / f"beyondaime-{index:03d}"
        answer = row["answer"]
        if (
            not (task / "instruction.md")
            .read_text()
            .startswith(row["problem"] + "\n\n")
        ):
            raise ValueError(f"Problem mismatch at {task.name}")
        # Run the generated script locally with only the container paths redirected.
        script = (task / "tests/test.sh").read_text()
        script = script.replace("/usr/local/bin/python3", shlex.quote(sys.executable))
        script = script.replace(
            "/tests/verify.py", shlex.quote(str(task / "tests/verify.py"))
        )
        script = script.replace("/app/answer.txt", "answer.txt").replace(
            "/logs/verifier", "verifier"
        )
        for kind, value in {
            "reference": str(answer),
            "incorrect": str(answer + 1),
            "blank": "",
            "missing": None,
            "multiple": f"{answer} {answer}",
        }.items():
            submission.unlink(missing_ok=True)
            reward.unlink(missing_ok=True)
            if value is not None:
                submission.write_text(value)
            result = subprocess.run(
                ["bash", "-c", script], cwd=root, check=False, timeout=5
            )
            expected = int(kind == "reference")
            if (
                result.returncode != 1 - expected
                or reward.read_text() != f"{expected}\n"
            ):
                raise ValueError(f"Unexpected result for {task.name} ({kind})")
            counts[kind] += 1
    print("Correct verdicts across the pinned test split:", dict(counts))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", type=Path, help="Local copy of the pinned test.parquet"
    )
    source = parser.parse_args().source
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        if source is None:
            source = root / "test.parquet"
            with urlopen(SOURCE, timeout=60) as response:
                source.write_bytes(response.read())
        check_release(source, root)


if __name__ == "__main__":
    main()
