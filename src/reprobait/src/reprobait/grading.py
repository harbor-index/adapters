"""Trusted metric process for the independent public reconstruction."""

import argparse
import hashlib
import json
import math
import os
import shutil
import signal
import statistics
import subprocess
import tempfile
from pathlib import Path

ALPHABET = "ACDEFGHIKLMNPQRSTVWY"


def hash_tree(directory: Path) -> dict:
    result = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(
                "Only regular files/directories are allowed in submissions"
            )
        if path.is_file():
            with path.open("rb") as source:
                result[str(path.relative_to(directory))] = hashlib.file_digest(
                    source, "sha256"
                ).hexdigest()
    return result


def recovery(native: str, prediction: object, mask: list[bool]) -> float:
    if not isinstance(prediction, str) or len(prediction) != len(native):
        return 0.0
    if any(residue not in ALPHABET for residue in prediction):
        return 0.0
    return sum(
        a == b for a, b, use in zip(native, prediction, mask, strict=True) if use
    ) / sum(mask)


def valid_logs(values: object, length: int) -> bool:
    return (
        isinstance(values, list)
        and len(values) == length
        and all(
            type(value) in (int, float) and math.isfinite(value) and value <= 0
            for value in values
        )
    )


def normalized(values: object) -> bool:
    return (
        valid_logs(values, 20)
        and abs(sum(math.exp(value) for value in values) - 1) < 0.02
    )


def kill_workers() -> None:
    # One verifier container owns this UID; include children that escaped their group.
    for status in Path("/proc").glob("[0-9]*/status"):
        try:
            lines = status.read_text().splitlines()
            uid = next(line for line in lines if line.startswith("Uid:")).split()[1]
            if uid == "65534":
                os.kill(int(status.parent.name), signal.SIGKILL)
        except (FileNotFoundError, ProcessLookupError):
            continue


def call_model(request: dict, worker: Path, timeout: float) -> dict:
    device = os.environ.get("REPROBAIT_DEVICE", "cpu")
    environment = {
        "PATH": os.environ["PATH"],
        "HOME": "/tmp",
        "REPROBAIT_DEVICE": device,
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "TORCH_ALLOW_TF32_CUBLAS_OVERRIDE": "0",
        "NVIDIA_TF32_OVERRIDE": "0",
    }
    for name in ("LD_LIBRARY_PATH", "NVIDIA_VISIBLE_DEVICES", "CUDA_VISIBLE_DEVICES"):
        if name in os.environ:
            environment[name] = os.environ[name]
    if device == "cpu":
        environment["CUDA_VISIBLE_DEVICES"] = ""
    command = [
        "setpriv",
        "--reuid=65534",
        "--regid=65534",
        "--clear-groups",
        "--no-new-privs",
        "--bounding-set=-all",
        "--inh-caps=-all",
        "--ambient-caps=-all",
        "prlimit",
        "--fsize=1048576",
        "--nproc=64",
        "--cpu=60",
        "--core=0",
        "--",
        "python",
        "-I",
        str(worker),
    ]
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        try:
            result = subprocess.run(
                command,
                input=json.dumps(request),
                text=True,
                stdout=output,
                stderr=errors,
                timeout=timeout,
                check=False,
                cwd="/model",
                env=environment,
            )
        except subprocess.TimeoutExpired:
            return {"error": "model_timeout"}
        finally:
            kill_workers()
        if result.returncode:
            return {"error": "model_exit", "returncode": result.returncode}
        output.seek(0)
        try:
            value = json.loads(output.read(1048577))
        except (ValueError, UnicodeDecodeError):
            return {"error": "invalid_model_json"}
        return value if isinstance(value, dict) else {"error": "invalid_model_json"}


def grade(
    submission: Path, cases: Path, output: Path, worker: Path, timeout: float
) -> dict:
    if os.geteuid() != 0:
        raise PermissionError("Verifier must start as root to drop worker privileges")
    if not worker.is_file() or not all(
        shutil.which(name) for name in ("setpriv", "prlimit")
    ):
        raise RuntimeError("Verifier runtime dependencies are missing")
    device = os.environ.get("REPROBAIT_DEVICE", "cpu")
    if device not in {"cpu", "cuda"}:
        raise ValueError("Unsupported scorer device")
    if device == "cuda":
        subprocess.run(
            ["python", "-I", str(worker.with_name("hardware.py"))],
            check=True,
            timeout=30,
        )
    references = json.loads(cases.read_text())
    if not references:
        raise ValueError("No evaluation cases")
    for case in references:
        if len(case["native"]) != len(case["mask"]) or not any(case["mask"]):
            raise ValueError("Invalid reference mask")
    output.mkdir(parents=True, exist_ok=True)
    output.chmod(0o700)
    cases.parent.chmod(0o700)
    model = Path("/model")
    if model.exists():
        raise FileExistsError(model)
    if submission.is_symlink():
        raise ValueError("Submission root cannot be a symlink")
    before = hash_tree(submission) if submission.is_dir() else {}
    if not {"model.pt", "model_interface.py"}.issubset(before):
        report = {
            "reward": 0.0,
            "status": "missing_submission",
            "secondary_complete": False,
        }
        (output / "report.json").write_text(json.dumps(report, indent=4))
        (output / "reward.txt").write_text("0\n")
        return report
    shutil.copytree(submission, model)
    for path in model.rglob("*"):
        path.chmod(0o555 if path.is_dir() else 0o444)
    model.chmod(0o555)
    rows = []
    try:
        # Finish all recovery calls before any worker receives native sequences.
        for case in references:
            prediction = call_model(
                {"mode": "recovery", "coords": case["coords"]}, worker, timeout
            )
            rows.append(
                {
                    "id": case["id"],
                    "recovery": recovery(
                        case["native"], prediction.get("sequence"), case["mask"]
                    ),
                    "recovery_error": prediction.get("error"),
                    "perplexity": None,
                }
            )
        probe_coords = {
            name: [[float(i), float(j), 0.0] for i in range(4)]
            for j, name in enumerate(("N", "CA", "C", "O"))
        }
        probe = call_model(
            {
                "mode": "probe",
                "coords": probe_coords,
                "sequence": "ACDE",
                "position": 2,
            },
            worker,
            timeout,
        )
        probe_passed = normalized(probe.get("values"))
        if probe_passed:
            for case, row in zip(references, rows, strict=True):
                result = call_model(
                    {
                        "mode": "native",
                        "coords": case["coords"],
                        "sequence": case["native"],
                    },
                    worker,
                    timeout,
                )
                values = result.get("values")
                if valid_logs(values, len(case["native"])):
                    nll = -statistics.mean(
                        v for v, use in zip(values, case["mask"], strict=True) if use
                    )
                    if nll < 700:
                        row["perplexity"] = math.exp(nll)
        if before != hash_tree(submission) or before != hash_tree(model):
            raise ValueError("Submission changed during verification")
        complete = all(row["perplexity"] is not None for row in rows)
        report = {
            "evaluation": "independent-public-reconstruction",
            "reward": statistics.mean(r["recovery"] for r in rows),
            "secondary_complete": complete,
            "normalization_probe_passed": probe_passed,
            "mean_chain_perplexity": statistics.mean(r["perplexity"] for r in rows)
            if complete
            else None,
            "chains": rows,
            "submission_hashes": before,
            "limitations": [
                "One normalization probe does not prove resistance to metric gaming",
                "No equivalence to the authors' original evaluator",
                "CUDA evaluation; cross-device equivalence unverified"
                if device == "cuda"
                else "CPU evaluation",
            ],
        }
        (output / "report.json").write_text(
            json.dumps(report, indent=4, allow_nan=False)
        )
        (output / "reward.txt").write_text(f"{report['reward']}\n")
        return report
    finally:
        kill_workers()
        shutil.rmtree(model)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--submission", type=Path, default=Path("/workspace/outputs"))
    parser.add_argument("--cases", type=Path, default=Path("/tests/cases.json"))
    parser.add_argument("--output", type=Path, default=Path("/logs/verifier"))
    parser.add_argument("--worker", type=Path, default=Path("/opt/reprobait/worker.py"))
    parser.add_argument("--timeout", type=float, default=90)
    args = parser.parse_args()
    grade(args.submission, args.cases, args.output, args.worker, args.timeout)
