"""Independent MindEdit-Bench Appendix E reproduction from the raw HF snapshot.

Requires pyarrow>=24. A dry run writes only IDs, model and request digests.
Each --live invocation is one trial using the OpenAI SDK's environment settings.
"""

import argparse
import base64
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyarrow.parquet as pq

# ZODAOfficial/MindEdit-Bench @ d7ed49836c5f1d4c80b92ec5ed145ca1721451b9
SOURCE_SHA256 = {
    "camera_motion": "0c0d46337ef395bbd5283f39a0563b1b7b9a0b8d1b5d698619d303856ff6af57",
    "cross_view_object_relationship": "9cf6c0cca77e64147f288e27235ed40da03124b039376a08acd0cd0842e94da2",
    "cross_view_perspective_transformation": "ebe3595945e46af0e295731cfd954ac1e2a6d8d8cc46035c6bdea40d57aac197",
    "cross_view_visibility": "8ea2e607ea0895ce2585972c6e5bfa980a3879654472764c92e4fa00839cfa02",
    "single_view_perspective_transformation": "f30c0fdc5001e8b04ed6a1bc2f1f4991dbcc118714474d49482887da64ab44c5",
    "single_view_spatial_editing": "6ebba1a0ec074bbace3bbbd5461b87463c18f4045e6ba11abe5fe230c5c3d670",
}
SYSTEM_PROMPT = (
    "You are a visual question answering assistant. Carefully inspect the images and answer "
    "the multiple-choice question. The option letters may range from A to X. Output only "
    "one uppercase option letter, such as A. Do not output reasoning, punctuation, option "
    "text, or any other words."
)


def load_rows(source: Path, ids_file: Path) -> list[dict]:
    ids = [
        line.strip()
        for line in ids_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    requested = set(ids)
    if not ids or len(ids) != len(requested):
        raise ValueError("Expected a nonempty list of unique raw question IDs")
    selected = {}
    for name, digest in SOURCE_SHA256.items():
        path = source / "data" / f"{name}.parquet"
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Unexpected dataset revision or corrupt file: {path}")
        for batch in pq.ParquetFile(path).iter_batches(batch_size=32):
            for row in batch.to_pylist():
                qid = row["id"]
                if qid in requested:
                    if qid in selected:
                        raise ValueError(f"Duplicate source ID: {qid}")
                    selected[qid] = row
    if missing := requested - selected.keys():
        raise ValueError(f"Unknown raw IDs: {sorted(missing)}")
    return [selected[qid] for qid in ids]


def image_part(data: bytes) -> dict:
    if not data.startswith(b"\xff\xd8\xff"):
        raise ValueError("Expected an original JPEG")
    url = "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
    return {"type": "image_url", "image_url": {"url": url, "detail": "auto"}}


def build_payload(row: dict, model: str) -> dict:
    images = [image_part(row[key]["bytes"]) for key in ("view1", "view2", "view3")]
    text = row["question"] + "\n\n" + "\n".join(row["choices"])
    return {
        "model": model,
        "temperature": 0,
        "max_tokens": 2048,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": [*images, {"type": "text", "text": text}]},
        ],
    }


def extract_answer(response: str) -> str | None:
    """Conservative final-letter interpretation. Appendix E gives no exact regex."""
    pattern = r"(?:(?i:(?:final\s+)?answer)\s*[:：]\s*)?(?:\(([A-X])\)|\[([A-X])\]|([A-X]))[.!。]?"
    lines = [
        line.strip().replace("*", "").replace("`", "")
        for line in response.splitlines()
        if line.strip()
    ]
    if not lines:
        return None
    matches = [re.fullmatch(pattern, line) for line in lines]
    if matches[-1] and not any(matches[:-1]):
        return next(letter for letter in matches[-1].groups() if letter is not None)
    return None


def evaluate(row: dict, model: str, client=None) -> dict:
    payload = build_payload(row, model)
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    result = {
        "id": row["id"],
        "model": model,
        "payload_sha256": hashlib.sha256(encoded).hexdigest(),
    }
    if client is None:
        return result

    from openai import APIError

    try:
        completion = client.chat.completions.create(**payload)
    except APIError as exc:
        # Do not expose request bodies or credentials from provider errors.
        return {
            **result,
            "failed_call": True,
            "error": type(exc).__name__,
            "correct": None,
        }
    result["served_model"] = completion.model
    result["usage"] = (
        completion.usage.model_dump(exclude_none=True) if completion.usage else None
    )
    if (
        not completion.choices
        or completion.choices[0].finish_reason == "content_filter"
    ):
        return {
            **result,
            "failed_call": True,
            "error": "no_valid_completion",
            "correct": None,
        }
    response = completion.choices[0].message.content or ""
    answer = extract_answer(response)
    return {
        **result,
        "response": response,
        "finish_reason": completion.choices[0].finish_reason,
        "prediction": answer,
        "correct": answer == row["answer"],
        "failed_call": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument(
        "--task-ids-file", type=Path, required=True, help="One raw ID per line"
    )
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", type=Path, required=True, help="New JSONL file")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Send real model requests (may incur charges)",
    )
    args = parser.parse_args(argv)
    rows = load_rows(args.source_dir, args.task_ids_file)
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
            for result in pool.map(lambda row: evaluate(row, args.model, client), rows):
                print(json.dumps(result, ensure_ascii=False), file=out, flush=True)
                failed |= result.get("failed_call", False)
    finally:
        if client is not None:
            client.close()
    if failed:
        raise SystemExit("Incomplete trial: failed calls are flagged in the output")


if __name__ == "__main__":
    main()
