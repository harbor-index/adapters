"""Audit an extracted Grade-2 results bundle against generated tasks, offline."""

import argparse
import hashlib
import json
import math
import runpy
import statistics
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from braillebench.adapter import PIN
from braillebench.vision import MODEL, payload


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def audit(tasks, bundle, experiment):
    (entry,) = load(experiment)
    (metric,) = (m for m in entry["metrics"] if m["metric"] == "exact_match")
    n = entry["number_of_runs"]
    assert n >= 2 and entry["model"] == MODEL
    expected = {"grade-2-" + k for k in PIN["images"]}
    oracle = {x["task"]: x for x in load(bundle / "oracle/oracle.json")}
    assert set(oracle) == expected and all(x["reward"] == 1 for x in oracle.values())
    seen = set()
    runs = {}
    with tempfile.TemporaryDirectory() as tmp:
        answer = Path(tmp) / "answer.txt"
        for side in ("original", "harbor"):
            runs[side] = []
            for i in range(1, n + 1):
                path = bundle / f"{side}_parity/trial{i}"
                assert {p.stem for p in path.glob("*.json")} == expected
                scores = {}
                for name in sorted(expected):
                    r = load(path / f"{name}.json")
                    assert (r["task"], r["side"], r["round"]) == (name, side, i)
                    assert (
                        r["model"] == MODEL
                        and r["effort"] == "medium"
                        and not r["tools"]
                    )
                    assert r["response_id_hash"] not in seen
                    seen.add(r["response_id_hash"])
                    task = tasks / name
                    image = (task / "environment/image.png").read_bytes()
                    assert (
                        digest(image)
                        == r["image_sha"]
                        == PIN["images"][name.split("-")[-1]]
                    )
                    assert digest(json.dumps(payload(image)).encode()) == r["input_sha"]
                    answer.write_bytes(r["transcription"].encode())
                    assert digest(answer.read_bytes()) == r["output_sha"]
                    target = task / "tests/target.txt"
                    grade = runpy.run_path(str(task / "tests/grade.py"))["grade"]
                    score = int(answer.read_bytes() == target.read_bytes())
                    assert grade(answer, target) == score == r["exact"]
                    if side == "harbor":
                        native = r["native_result"]
                        assert native["exception_info"] is None
                        assert native["verifier_environment_mode"] == "separate"
                        assert native["task_checksum"] == oracle[name]["checksum"]
                        assert native["verifier_result"]["rewards"]["reward"] == score
                    scores[name] = score
                result = load(
                    bundle / f"results_collection/result_{side}_trial{i}.json"
                )
                assert scores == result["scores"]
                runs[side].append(sum(scores.values()) / len(scores))
                print(side, i, sum(scores.values()), "/", len(scores))
            values = runs[side]
            assert values == metric[f"{side}_runs"]
            mean, sem = statistics.mean(values), statistics.stdev(values) / math.sqrt(n)
            assert metric[side] == f"{mean:.6f} \u00b1 {sem:.6f}"
    a, b = runs.values()
    print("Range overlap:", max(min(a), min(b)) <= min(max(a), max(b)))
    print("Paired MSE:", statistics.mean((x - y) ** 2 for x, y in zip(a, b)))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O so all validation checks are active")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", type=Path)
    parser.add_argument("bundle", type=Path)
    parser.add_argument(
        "--experiment",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "parity_experiment.json",
    )
    args = parser.parse_args()
    audit(args.tasks, args.bundle, args.experiment)
