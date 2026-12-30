"""Run one raw upstream row outside Harbor, under the same strict grading policy."""

import argparse
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .adapter import TEMPLATE, load_records
from .parity import PARITY_IDS, complete, post


def prompt(statement: str) -> str:
    return (
        (TEMPLATE / "instruction.md")
        .read_text(encoding="utf-8")
        .replace("{{statement}}", statement)
    )


def run(task: str, output: Path, image: str, source=None, transport=post):
    statement = load_records(source)[task]["formal_statement"]
    output = output.resolve()
    candidate = complete(prompt(statement), output, transport)
    with TemporaryDirectory() as temp:
        work = Path(temp)
        (work / "verifier").mkdir()
        (work / "Goal.lean").write_text(statement, encoding="utf-8", newline="\n")
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "--cpus",
                "2",
                "--memory",
                "6144m",
                "-v",
                f"{candidate}:/logs/artifacts/Candidate.lean:ro",
                "-v",
                f"{work}/Goal.lean:/tests/Goal.lean:ro",
                "-v",
                f"{work}/verifier:/logs/verifier",
                image,
                "sh",
                "/tests/test.sh",
            ],
            check=True,
            timeout=600,
        )
        score = (work / "verifier/reward.txt").read_bytes()
        if score.strip() not in (b"0", b"1"):
            raise RuntimeError("Invalid verifier receipt")
        (output / "reward.txt").write_bytes(score)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", choices=PARITY_IDS, required=True)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--image", default="lean-offline:verified")
    args = parser.parse_args()
    run(args.task, args.output, args.image, args.source)
