"""Offline checks with an optional saved screening run (no model calls)."""

import argparse
import hashlib
import json
import runpy
import tempfile
import tomllib
from pathlib import Path


def check(tasks, scores):
    replay = {r["id"]: r for r in json.loads(scores.read_bytes())} if scores else {}
    pin = json.loads(
        (Path(__file__).parents[1] / "src/braillebench/manifest.json").read_bytes()
    )
    assert {d.name for d in tasks.iterdir() if d.is_dir()} == {
        "grade-2-" + i for i in pin["images"]
    }
    matched = raw = 0
    with tempfile.TemporaryDirectory() as wd:
        ans = Path(wd) / "answer.txt"
        for i, digest in pin["images"].items():
            task = tasks / f"grade-2-{i}"
            cfg = tomllib.loads((task / "task.toml").read_text())
            assert cfg["task"]["name"] == "braillebench/" + task.name
            assert cfg["verifier"]["environment_mode"] == "separate"
            assert {f.name for f in (task / "environment").iterdir()} == {
                "Dockerfile",
                "image.png",
            }
            assert (
                hashlib.sha256(
                    (task / "environment/image.png").read_bytes()
                ).hexdigest()
                == digest
            )
            grade = runpy.run_path(str(task / "tests/grade.py"))["grade"]
            key = task / "tests/target.txt"
            ref = (task / "solution/oracle.txt").read_bytes()
            assert ref and ref == key.read_bytes()
            ans.unlink(missing_ok=True)
            assert grade(ans, key) == 0
            for data in (ref, ref + b"\n", ref + b"\r\n"):
                ans.write_bytes(data)
                assert grade(ans, key) == 1
            for data in (b"", ref + b"!", ref[:-1], ref + b" ", b"\xff", ref + b"\n\n"):
                ans.write_bytes(data)
                assert grade(ans, key) == 0
            if scores:
                r = replay[i]
                assert r["reference"].encode() == ref
                ans.write_bytes(r["transcription"].encode())
                matched += grade(ans, key)
                assert grade(ans, key) == r["exact"]
                ans.write_bytes(r["raw"].encode())
                raw += grade(ans, key)
                assert grade(ans, key) == r["raw_exact"]
    print("44 tasks; 132 valid and 308 invalid file checks passed.")
    if scores:
        print(
            f"Replayed: extracted {matched}/44, original {raw}/44, 0 per-item mismatches."
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tasks", type=Path)
    parser.add_argument("--scores", type=Path)
    args = parser.parse_args()
    check(args.tasks, args.scores)
