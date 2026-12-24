"""Compare captured mock bodies, response accounting, and scores by manifest name."""

import argparse
import json
from collections import Counter
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[1] / "parity_task_ids.json"


def read(path):
    return json.loads(path.read_bytes())


def harbor_rows(job):
    for path in job.glob("*/result.json"):
        result = read(path)
        folder = path.parent
        if error := result["exception_info"]:
            yield {"task": result["task_name"], "error": error["exception_type"]}
            continue
        details = read(folder / "verifier/details.json")
        stats = read(folder / "agent/response.json")
        assert stats == result["agent_result"]["metadata"]
        assert result["verifier_result"]["rewards"]["reward"] == int(
            details["is_success"]
        )
        yield {
            "task": result["task_name"],
            "solved": details["is_success"],
            "rejected_by": details["rejected_by"],
            **stats,
        }


def compare(upstream, harbor, upstream_requests, harbor_requests):
    names = read(MANIFEST)
    expected = {name.split("/")[-1] + ".json" for name in names}
    assert len(names) == len(expected) == 40
    for directory in (upstream_requests, harbor_requests):
        assert {p.name for p in directory.glob("*.json")} == expected
    upstream_rows = read(upstream / "results.json")
    trials = list(harbor_rows(harbor))
    assert len(upstream_rows) == len(trials) == 40
    reference = {r["task"]: r for r in upstream_rows}
    actual = {r["task"]: r for r in trials}
    assert set(reference) == set(actual) == set(names)
    for name in names:
        filename = name.split("/")[-1] + ".json"
        body = (upstream_requests / filename).read_bytes()
        assert body == (harbor_requests / filename).read_bytes(), name
        posted = json.loads(body)
        messages = posted.pop("messages")
        assert [m["role"] for m in messages] == ["system", "user"]
        assert posted == {
            "model": "deepseek-flash",
            "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": 131072,
        }
        for row in reference[name], actual[name]:
            assert not row["error"] and len(row["requests"]) == 1, name
            assert (
                row["model"] == "mock-flash-version" and row["finish_reason"] == "stop"
            )
            assert (
                row["input_tokens"],
                row["output_tokens"],
                row["reasoning_tokens"],
            ) == (101, 53, 12)
        for field in ("solved", "rejected_by"):
            assert reference[name][field] == actual[name][field], (name, field)
    print(
        "40/40 byte-identical request bodies, matching usage, scores and rejection reasons"
    )
    print(Counter((r["solved"], r["rejected_by"]) for r in trials))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("upstream", "harbor", "upstream_requests", "harbor_requests"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    compare(**vars(args))
