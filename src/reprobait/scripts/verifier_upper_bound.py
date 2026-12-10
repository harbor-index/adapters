"""Show the verifier reaches reward 1.0 when predictions are the held-out sequences.

This is a scorer check, not an oracle solution: the submission embeds the native
sequences, which no agent can see. It demonstrates the reward is correctly
normalized and that 100% is reachable, nothing about model quality.

Run from the reconstruction workspace, which holds runs/ and the Docker images.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

ADAPTER = Path(__file__).resolve().parent.parent / "src/reprobait"

INTERFACE = '''"""Upper bound: returns the recorded sequence for known coordinates."""

import hashlib
import json
import math

import numpy as np

NATIVE_PROBABILITY = 0.99
ALPHABET = "ACDEFGHIKLMNPQRSTVWY"


def coordinate_key(coords):
    return hashlib.sha256(np.asarray(coords["CA"], dtype=float).tobytes()).hexdigest()


class UpperBoundModel:
    def __init__(self, sequences):
        self.sequences = sequences

    def design_sequences(self, coords, temperature=0.1):
        return self.sequences[coordinate_key(coords)]

    def log_probabilities(self, coords, sequence):
        native = self.sequences.get(coordinate_key(coords))
        if native is None or len(native) != len(sequence):
            return [math.log(1 / len(ALPHABET))] * len(sequence)
        spread = (1 - NATIVE_PROBABILITY) / (len(ALPHABET) - 1)
        return [
            math.log(NATIVE_PROBABILITY if predicted == actual else spread)
            for predicted, actual in zip(sequence, native)
        ]


def load_model(checkpoint_path, device):
    with open(checkpoint_path) as source:
        return UpperBoundModel(json.load(source))
'''


def build_submission(cases: Path, destination: Path) -> int:
    import numpy as np

    references = json.loads(cases.read_text())
    sequences = {
        hashlib.sha256(
            np.asarray(case["coords"]["CA"], dtype=float).tobytes()
        ).hexdigest(): case["native"]
        for case in references
    }
    if len(sequences) != len(references):
        raise ValueError("Coordinate keys are not unique across cases")
    destination.mkdir(parents=True)
    (destination / "model.pt").write_text(json.dumps(sequences))
    (destination / "model_interface.py").write_text(INTERFACE)
    return len(references)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cases", type=Path, default=Path("runs/full-public/cases-128.json")
    )
    parser.add_argument("--root", type=Path, default=Path("runs/verifier-upper-bound"))
    parser.add_argument("--image", default="reprobait-verifier:dev")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    if args.root.exists():
        if not args.overwrite:
            raise FileExistsError(args.root)
        shutil.rmtree(args.root)

    submission = args.root / "submission"
    count = build_submission(args.cases, submission)

    cohort = args.root / "cases"
    cohort.mkdir()
    shutil.copyfile(args.cases, cohort / "cases.json")
    output = args.root / "verifier"
    output.mkdir()

    command = [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--cpus",
        "8",
        "-e",
        "REPROBAIT_DEVICE=cpu",
        "-v",
        f"{submission.resolve()}:/incoming:ro",
        "-v",
        f"{cohort.resolve()}:/cohort",
        "-v",
        f"{output.resolve()}:/logs/verifier",
        "-v",
        f"{(ADAPTER / 'grading.py').resolve()}:/check/grading.py:ro",
        "-v",
        f"{(ADAPTER / 'worker.py').resolve()}:/check/worker.py:ro",
        args.image,
        "python",
        "-I",
        "/check/grading.py",
        "--submission",
        "/incoming",
        "--cases",
        "/cohort/cases.json",
        "--worker",
        "/check/worker.py",
    ]
    with (args.root / "verification.log").open("w") as log:
        subprocess.run(command, check=True, stdout=log, stderr=subprocess.STDOUT)

    report = json.loads((output / "report.json").read_text())
    perfect = sum(row["recovery"] == 1.0 for row in report["chains"])
    summary = {
        "kind": "verifier-upper-bound",
        "note": (
            "Predictions are the held-out native sequences, embedded in the "
            "submission. "
            "Not achievable by an agent; demonstrates the reward scale only."
        ),
        "cases": count,
        "reward": report["reward"],
        "chains_at_full_recovery": perfect,
        "normalization_probe_passed": report["normalization_probe_passed"],
        "secondary_complete": report["secondary_complete"],
        "mean_chain_perplexity": report["mean_chain_perplexity"],
        "cases_sha256": hashlib.sha256(args.cases.read_bytes()).hexdigest(),
        "image": args.image,
    }
    (args.root / "summary.json").write_text(json.dumps(summary, indent=4) + "\n")

    print(f"reward {report['reward']}  full-recovery chains {perfect}/{count}")
    print(
        f"probe passed {report['normalization_probe_passed']}  "
        f"secondary complete {report['secondary_complete']}"
    )
    print(f"wrote {args.root / 'summary.json'}")


if __name__ == "__main__":
    main()
