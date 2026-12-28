"""Offline replay of all batches in the paired Actions artifact."""

import argparse
import hashlib
import json
from math import sqrt
from pathlib import Path
from statistics import mean, stdev

from models import ModelConfig, create_provider, image_part
from validator import validate

from railbound.protocol import model_prompt


def load(path):
    return json.loads(path.read_bytes())


def check(root, levels, dataset, config, rounds):
    cfg = ModelConfig.load(config)
    model = cfg.api_model
    tasks = [f"eh-{i:04d}" for i in range(1, 201, 10)]
    provider = create_provider(cfg)
    expected = {}
    for task in tasks:
        folder = dataset / task
        text = model_prompt((folder / "instruction.md").read_bytes().decode())
        msg = {
            "role": "user",
            "content": [
                {"type": "text", "text": text},
                image_part(folder / "environment/board.png"),
            ],
        }
        body = provider.build_request([msg])
        expected[task] = hashlib.sha256(
            json.dumps(body, sort_keys=True).encode()
        ).hexdigest()
    provider.close()
    sessions = set()
    requests = {}
    table = []
    pilot = len(load(root / "r1pilot" / "verified.json"))
    assert pilot in (1, 5)
    batches = [("r1pilot", tasks[:pilot]), ("r1rest", tasks[pilot:])]
    batches.extend((f"r{i}", tasks) for i in range(2, rounds + 1))
    for label, sample in batches:
        batch = root / label
        checked = load(batch / "verified.json")
        assert sorted(x["task"] for x in checked) == sample
        for row in checked:
            slug = row["task"]
            level = load(levels / (slug.upper() + ".json"))
            n = batch / "native" / slug
            (h,) = (batch / "jobs").glob(f"*/{slug}__*/agent/receipt.json")
            native_record = load(n / (slug.upper() + ".json"))
            assert len(native_record["attempts"]) == 1
            assert native_record["status"] in ("success", "exhausted")
            for arm, path in [("native", n / "receipt.json"), ("harbor", h)]:
                response = load(path)
                assert response["id"] and response["id"] not in sessions
                sessions.add(response["id"])
                assert response["model"] == model and response["finish"] == "stop"
                assert (
                    response["request_sha256"]
                    == row["sha256"]
                    == requests.setdefault(slug, row["sha256"])
                    == expected[slug]
                )
                assert response["text"].strip()
                result = validate(level, response["text"])
                assert result["error_type"] not in ("invalid_level", "resource_limit")
                assert int(result["success"]) == row[arm]
                if arm == "native":
                    assert (
                        response["text"]
                        == native_record["attempts"][0]["response"]["content"]
                    )
                    assert result["success"] == (native_record["status"] == "success")
                else:
                    logs = h.parents[1] / "verifier"
                    assert float((logs / "reward.txt").read_text()) == row[arm]
                    verdict = load(logs / "verdict.json")
                    assert all(
                        verdict[k] == result[k] for k in ("success", "error_type")
                    )
            table.append(dict(round=int(label[1]), **row))
    assert (
        len(sessions) == len(tasks) * rounds * 2 and len(set(requests.values())) == 20
    )
    results = {}
    for arm in ("native", "harbor"):
        values = [
            100 * mean(row[arm] for row in table if row["round"] == i)
            for i in range(1, rounds + 1)
        ]
        results[arm] = {
            "runs": values,
            "mean": mean(values),
            "sem": stdev(values) / sqrt(rounds),
        }
    a, b = (results[k]["runs"] for k in ("native", "harbor"))
    results["ranges_overlap"] = max(min(a), min(b)) <= min(max(a), max(b))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("artifact", type=Path)
    parser.add_argument("levels", type=Path)
    parser.add_argument("dataset", type=Path)
    parser.add_argument(
        "--config", type=Path, default=Path(__file__).with_name("mini.json")
    )
    parser.add_argument("--rounds", type=int, choices=(2, 3), default=3)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Run without -O")
    print(
        json.dumps(
            check(args.artifact, args.levels, args.dataset, args.config, args.rounds),
            indent=2,
        )
    )
