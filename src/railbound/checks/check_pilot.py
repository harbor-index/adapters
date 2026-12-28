"""Replay the supplementary medium-effort blocks without calling a model."""

import argparse
import hashlib
import json
from pathlib import Path

from models import ModelConfig, create_provider, image_part
from positive import select
from progress import run
from prompts import initial_prompt
from validator import validate

from railbound.protocol import model_prompt


def read(path):
    return json.loads(path.read_bytes())


def check_retries(root, retries, dataset, upstream):
    """Audit the four extra calls on E-CF0053 without changing first-response scores."""
    ids = {read(p)["id"] for p in root.rglob("receipt.json")}
    source = upstream / "levels/extended/easy/E-CF0053.json"
    tests = dataset / "e-cf0053/tests"
    outcomes = {}
    for path in sorted(retries.rglob("receipt.json")):
        run_id, batch, side, *_ = path.relative_to(retries).parts
        first = root / ("round-2" if batch == "last-recovery" else batch) / side
        if side == "jobs":
            (initial,) = first.glob("*/e-cf0053__*/agent/receipt.json")
        else:
            assert side == "native"
            initial = first / "e-cf0053/receipt.json"
        entry, prior = read(path), read(initial)
        assert prior["finish"] == "length"
        assert entry["id"] and entry["id"] not in ids
        ids.add(entry["id"])
        assert entry["model"] == prior["model"]
        assert entry["request_sha256"] == prior["request_sha256"]
        if entry["finish"] == "length":
            assert not entry["text"] and entry["usage"]["completion_tokens"] == 30000
            outcome = "length"
        else:
            assert entry["finish"] == "stop" and entry["text"].strip()
            a = run(upstream, [[str(source), entry["text"]]])
            b = run(tests, [[str(tests / "level.json"), entry["text"]]])
            assert a == b and a[0]["success"]
            if side == "jobs":
                logs = path.parents[1] / "verifier"
                assert float((logs / "reward.txt").read_text()) == 1
                assert read(logs / "verdict.json") == {
                    "success": True,
                    "error_type": None,
                }
            outcome = "success"
        key = f"{run_id}/{batch}/{side}"
        assert key not in outcomes
        outcomes[key] = outcome
    assert outcomes == {
        "52049274499/round-1/native": "success",
        "52050003750/round-2/jobs": "success",
        "52050003750/round-2/native": "length",
        "52050003750/last-recovery/native": "length",
    }
    return outcomes


def check(root, dataset, upstream, *, group="hard"):
    filename = "spread.json" if group == "spread" else "medium.json"
    config = ModelConfig.load(Path(__file__).with_name(filename))
    provider = create_provider(config)
    ids, rows = set(), []
    original, packaged = [], []
    control = group != "hard"
    if control:
        levels = upstream / "levels/extended/easy"
        tasks = select(levels, group)
        batches = [("round-1", tasks), ("round-2", tasks)]
    else:
        levels = upstream / "levels/extended-hard/hard"
        tasks = [f"eh-{i:04d}" for i in range(1, 201, 10)]
        batches = [(f"block-{i}", tasks[i : i + 5]) for i in (0, 5, 10)]
    seen = set()
    bedrock = None
    try:
        if group == "spread":
            aws = ModelConfig.load(Path(__file__).with_name("spread-bedrock.json"))
            assert aws.api_model == "openai." + config.api_model
            bedrock = create_provider(aws)
        for name, expected in batches:
            block = root / name
            seen.add(name)
            resumed = group == "spread"
            if resumed:
                # Both quintile rounds span jobs. Rebuild directly from the raw receipts.
                records = [{"task": slug} for slug in expected]
            else:
                records = read(block / "verified.json")
            assert [r["task"] for r in records] == expected
            for record in records:
                slug = record["task"]
                task = dataset / slug
                source = levels / (slug.upper() + ".json")
                level = read(source)
                fixture = task / "tests/level.json"
                assert level == read(fixture)
                prompt = model_prompt((task / "instruction.md").read_bytes().decode())
                assert prompt == initial_prompt(level, mode="image_rules")
                # Replaying a request requires its original PNG bytes (platform fonts vary).
                board = task / "environment/board.png"
                if control:
                    board = root / "boards" / slug / "board.png"
                parts = [{"type": "text", "text": prompt}, image_part(board)]
                messages = [{"role": "user", "content": parts}]
                request = provider.build_request(messages)
                if bedrock is not None and (name == "round-2" or slug == "e-cf0053"):
                    # Keep the on-wire model ID in the digest. No other field may differ.
                    aws_request = bedrock.build_request(messages)
                    assert aws_request == {**request, "model": aws.api_model}
                    request = aws_request
                digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode())
                if not resumed:
                    assert digest.hexdigest() == record["sha256"]
                (agent,) = (block / "jobs").glob(f"*/{slug}__*/agent/receipt.json")
                scores = {}
                for arm, path in [
                    ("native", block / "native" / slug / "receipt.json"),
                    ("harbor", agent),
                ]:
                    entry = read(path)
                    assert entry["id"] and entry["id"] not in ids
                    ids.add(entry["id"])
                    assert entry["model"] == request["model"]
                    assert entry["request_sha256"] == digest.hexdigest()
                    empty = entry["finish"] == "length"
                    if empty:
                        assert resumed and slug == "e-cf0053"
                        assert arm == "native" or name == "round-2"
                        assert (
                            not entry["text"]
                            and entry["usage"]["completion_tokens"] == 30000
                        )
                    else:
                        assert entry["finish"] == "stop" and entry["text"].strip()
                    usage = entry["usage"]
                    assert min(usage["prompt_tokens"], usage["completion_tokens"]) > 0
                    result = validate(level, entry["text"])
                    original.append([str(source), entry["text"]])
                    packaged.append([str(fixture), entry["text"]])
                    assert result["error_type"] not in (
                        "resource_limit",
                        "invalid_level",
                    )
                    score = int(result["success"])
                    if not resumed:
                        assert score == record[arm]
                    if empty:
                        assert not score
                        scores[arm] = "length"
                        continue
                    if arm == "harbor":
                        logs = agent.parents[1] / "verifier"
                        assert float((logs / "reward.txt").read_text()) == score
                        assert read(logs / "verdict.json") == {
                            k: result[k] for k in ("success", "error_type")
                        }
                    scores[arm] = result["error_type"] or "success"
                rows.append({"batch": name, "task": slug, **scores})
            if not control and any(r["native"] or r["harbor"] for r in records):
                break
        if control:
            seen.add("boards")
        assert {p.name for p in root.iterdir() if p.is_dir()} == seen
        assert len(ids) == len(list(root.rglob("receipt.json"))) == 2 * len(rows)
        for i, row in enumerate(rows):
            tests = dataset / row["task"] / "tests"
            pair = slice(i * 2, i * 2 + 2)
            a = run(upstream, original[pair])
            b = run(tests, packaged[pair])
            assert a == b, row["task"]
        return rows
    finally:
        if bedrock is not None:
            bedrock.close()
        provider.close()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    parser = argparse.ArgumentParser()
    parser.add_argument("artifact", type=Path)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("upstream", type=Path)
    parser.add_argument(
        "--retries", type=Path, help="Separate E-CF0053 follow-up archive"
    )
    parser.add_argument(
        "--group", choices=("hard", "control", "spread"), default="hard"
    )
    args = parser.parse_args()
    results = check(args.artifact, args.dataset, args.upstream, group=args.group)
    if args.retries is not None:
        if args.group != "spread":
            parser.error("--retries requires --group spread")
        extra = check_retries(args.artifact, args.retries, args.dataset, args.upstream)
        print(json.dumps({"first_responses": results, "retries": extra}, indent=2))
    else:
        print(json.dumps(results, indent=2))
