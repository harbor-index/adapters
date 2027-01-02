"""Independent JigShape Appendix B/D reproduction on the original release.

There is no linked reference runner on the dataset card. This script reads
the original layout and ground_truth directly, without importing the adapter.
The default is offline. Use --live only for an approved paired experiment.
"""

import argparse
import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "src/jigshape"
INDEX_SHA = "da5f493ced151aba6d056fe489f3eaf2d3627ae08027a85a582a99c853387d33"
PROMPT_SHA = {
    "system": "5e45930bc4f83bcbca28895177a74729c842fefdcc46f1b306e8665aa7c058b4",
    "user": "f42a8967adf5aab5dbf98a0f40478ddec98cefed8cc031dd16572a7591dbee30",
}


def load_cases(source: Path, ids: list[str]):
    index = (source / "split_index.json").read_bytes()
    if hashlib.sha256(index).hexdigest() != INDEX_SHA:
        raise ValueError("Unexpected split_index.json")
    names = json.loads(index)["splits"]["validation"]
    checks = json.loads((ASSETS / "checksums.json").read_text(encoding="ascii"))
    available = {
        f"grid_{n}x{n}/{uid}": (n, f"g{n:02d}-{i:04d}")
        for n in [4, 8, 12, 16]
        for i, uid in enumerate(names, 1)
    }
    if not ids or len(set(ids)) != len(ids) or set(ids) - available.keys():
        raise ValueError("Expected unique grid_NxN/instance IDs from validation")
    return [
        (uid, source / "validation" / uid, available[uid][0], checks[available[uid][1]])
        for uid in ids
    ]


def prepare(case, model):
    uid, directory, n, digests = case
    image = (directory / "layout.png").read_bytes()
    label = (directory / "ground_truth.json").read_bytes()
    if [hashlib.sha256(b).hexdigest() for b in (image, label)] != digests:
        raise ValueError(f"Unexpected file content for {uid}")
    template = json.loads((ASSETS / "prompts.json").read_text(encoding="utf-8"))
    for role, sha in PROMPT_SHA.items():
        if hashlib.sha256(template[role].encode()).hexdigest() != sha:
            raise ValueError(f"Changed Appendix B {role} listing")
    question = template["user"].replace("NxN", f"{n}x{n}")
    question = question.replace("N^2-1", str(n**2 - 1)).replace("N^2", str(n**2))
    encoded = base64.b64encode(image).decode("ascii")
    messages = [
        {"role": "system", "content": template["system"]},
        {
            "role": "user",
            "content": [
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/png;base64,{encoded}",
                        "detail": "high",
                    },
                },
                {"type": "text", "text": question},
            ],
        },
    ]
    return {
        "messages": messages,
        "model": model,
        "max_tokens": 16384,
        "temperature": 0,
    }, json.loads(label)


def _unique(keys):
    if len(dict(keys)) != len(keys):
        raise ValueError("Duplicate key")
    return dict(keys)


def _invalid(value):
    raise ValueError(value)


def score(text, gt):
    """Compute Appendix D over piece IDs, independently of the Harbor verifier."""
    n = gt["grid_size"]
    target = gt["id_to_position"]
    try:
        obj = json.loads(text, object_pairs_hook=_unique, parse_constant=_invalid)
    except (ValueError, RecursionError):
        obj = {}
    if not isinstance(obj, dict) or set(obj) - target.keys():
        obj = {}
    pred = {}
    for key, point in obj.items():
        if not isinstance(point, list) or len(point) != 2:
            continue
        if all(type(x) is int and x in range(n) for x in point):
            pred[key] = point
    correct = sum(point == target[key] for key, point in pred.items())
    cells = {(r, c): key for key, (r, c) in pred.items()}
    full = len(cells) == n**2
    adjacent = 0
    compatible = 0
    signatures = gt["edge_signatures"]

    def distance(p, q):
        return abs(p[0] - q[0]) + abs(p[1] - q[1])

    seen = []
    for i, pos in pred.items():
        for j in seen:
            if distance(target[i], target[j]) == distance(pos, pred[j]) == 1:
                adjacent += 1
        seen.append(i)
    if full:
        for (row, col), piece in cells.items():
            for other, a, b in [
                ((row - 1, col), "top", "bottom"),
                ((row, col - 1), "left", "right"),
            ]:
                if other in cells:
                    pair = (signatures[piece][a], signatures[cells[other]][b])
                    compatible += pair in (("tab", "blank"), ("blank", "tab"))
    return {
        "piece_accuracy": correct / n**2,
        "exact_match": int(correct == n**2),
        "adjacency_accuracy": adjacent / (2 * n * (n - 1)),
        "shape_compatibility": compatible / (2 * n * (n - 1)),
        "valid_grid": full,
    }


def request(case, model, client):
    payload, reference = prepare(case, model)
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    result = {
        "model": model,
        "id": case[0],
        "payload_sha256": hashlib.sha256(canonical.encode()).hexdigest(),
    }
    if client is None:
        return result
    from openai import OpenAIError

    try:
        completion = client.chat.completions.create(**payload)
    except OpenAIError as exc:
        return {**result, "failed_call": True, "error": type(exc).__name__}
    if (
        not completion.choices
        or completion.choices[0].finish_reason == "content_filter"
    ):
        return {**result, "failed_call": True, "error": "no_valid_completion"}
    choice = completion.choices[0]
    response = (choice.message.content or "").strip()
    return {
        **result,
        "served_model": completion.model,
        "response": response,
        "failed_call": False,
        "finish_reason": choice.finish_reason,
        "metrics": score(response, reference),
        "usage": completion.usage.model_dump(exclude_none=True)
        if completion.usage
        else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument(
        "--task-ids-file",
        type=Path,
        required=True,
        help="One grid_NxN/instance ID per line",
    )
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", type=Path, required=True, help="New JSONL file")
    parser.add_argument(
        "--live", action="store_true", help="Send real requests (may incur charges)"
    )
    args = parser.parse_args()
    cases = load_cases(
        args.source_dir, args.task_ids_file.read_text(encoding="utf-8").splitlines()
    )
    client = None
    if args.live:
        from openai import OpenAI

        client = OpenAI(timeout=300.0, max_retries=3)
    failed = False
    try:
        with (
            args.output.open("x", encoding="utf-8") as out,
            ThreadPoolExecutor(max_workers=5) as pool,
        ):
            for record in pool.map(
                lambda case: request(case, args.model, client), cases
            ):
                print(json.dumps(record, ensure_ascii=False), file=out, flush=True)
                failed |= record.get("failed_call", False)
    finally:
        if client is not None:
            client.close()
    if failed:
        raise SystemExit("Incomplete run. Inspect failed_call records.")


if __name__ == "__main__":
    main()
