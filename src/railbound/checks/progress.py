"""Compare full simulator traces for fixed responses; no generation or rescoring."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load(p):
    return json.loads(p.read_bytes())


def simulate(source, requests):
    sys.path.insert(0, str(source))
    from validator import validate

    records = []
    for question, text in requests:
        result = validate(load(Path(question)), text)
        trace = result["trace"]
        if result["error_type"] in ("invalid_level", "resource_limit"):
            raise ValueError(result["error_type"])
        records.append(
            {
                "trace_sha256": digest(json.dumps(trace, sort_keys=True).encode()),
                "simulated": bool(trace),
                "completed_tick": len(trace) > 1 and not trace[1].get("conflicts"),
                "delivered": any(any(t["delivered"].values()) for t in trace),
                "success": result["success"],
                "error": result["error_type"],
            }
        )
    return records


def run(source, requests):
    data = subprocess.check_output(
        [sys.executable, "-I", "-B", __file__, "--simulate", source],
        input=json.dumps(requests).encode(),
    )
    return json.loads(data)


def compare(evidence, upstream, tasks):
    rows, original, packaged = [], [], []
    checksums = {
        k: h
        for h, k in (
            line.split("  ", 1)
            for line in (evidence / "SHA256SUMS").read_text().splitlines()
        )
    }
    validator = tasks / "eh-0001/tests"
    expected = {
        p.name: digest(p.read_bytes()) for p in (validator / "validator").glob("*.py")
    }
    for arm in ["original", "harbor"]:
        for model, count in [("mini", 3), ("strong", 2)]:
            for trial in range(1, count + 1):
                name = f"{arm}_parity/{model}_trial{trial}.json"
                payload = (evidence / name).read_bytes()
                assert digest(payload) == checksums[name]
                seen = set()
                for path, value in sorted(json.loads(payload).items()):
                    if not path.endswith("/receipt.json"):
                        continue
                    (slug,) = [
                        s.split("__")[0] for s in path.split("/") if s.startswith("eh-")
                    ]
                    seen.add(slug)
                    tests = tasks / slug / "tests"
                    assert expected == {
                        p.name: digest(p.read_bytes())
                        for p in (tests / "validator").glob("*.py")
                    }
                    response = json.loads(value)
                    rows.append(
                        {
                            "model": model,
                            "arm": arm,
                            "trial": trial,
                            "task": slug,
                            "response_hash": digest(response["text"].encode()),
                        }
                    )
                    original.append(
                        [
                            str(
                                upstream
                                / "levels/extended-hard/hard"
                                / (slug.upper() + ".json")
                            ),
                            response["text"],
                        ]
                    )
                    packaged.append([str(tests / "level.json"), response["text"]])
                assert seen == {f"eh-{n:04d}" for n in range(1, 201, 10)}
    a, b = run(upstream, original), run(validator, packaged)
    if a != b or len(a) != 200:
        raise ValueError("Simulator mismatch or incomplete replay")
    return [{**row, **metrics} for row, metrics in zip(rows, a, strict=True)]


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    if sys.argv[1] == "--simulate":
        print(json.dumps(simulate(sys.argv[2], json.load(sys.stdin))))
    else:
        rows = compare(*map(Path, sys.argv[1:]))
        print(json.dumps(rows, indent=2))
