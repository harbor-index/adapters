"""Shared, single-image Responses API client for the two parity paths."""

import base64
import hashlib
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

MODEL = "gpt-5.4-2026-03-05"
PROMPT = "Decode the Braille text shown in the image and output the transcription."


def payload(image: bytes) -> dict:
    uri = "data:image/png;base64," + base64.b64encode(image).decode("ascii")
    return {
        "model": MODEL,
        "store": False,
        "reasoning": {"effort": "medium"},
        "tools": [],
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": PROMPT},
                    {"type": "input_image", "image_url": uri, "detail": "high"},
                ],
            }
        ],
    }


def transcribe(image: bytes, directory: Path) -> str:
    body = json.dumps(payload(image)).encode()
    directory.mkdir(parents=True, exist_ok=True)
    request = Request(
        "https://api.openai.com/v1/responses",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + os.environ["OPENAI_API_KEY"],
        },
    )
    with urlopen(request, timeout=600) as response:
        result = json.load(response)
    (directory / "response.json").write_text(
        json.dumps(result, indent=2), encoding="utf8"
    )
    if result.get("status") != "completed" or result.get("model") != MODEL:
        raise RuntimeError("Missing completion or unexpected snapshot; trial invalid")
    texts = [
        part["text"]
        for item in result["output"]
        if item["type"] == "message"
        for part in item["content"]
        if part["type"] == "output_text"
    ]
    if not texts:
        raise RuntimeError("No output text; inspect the recorded response")
    answer = "".join(texts).strip()
    meta = {
        "model": MODEL,
        "input_sha256": hashlib.sha256(body).hexdigest(),
        "image_sha256": hashlib.sha256(image).hexdigest(),
        "usage": result.get("usage"),
    }
    (directory / "request.json").write_text(json.dumps(meta, indent=2))
    (directory / "answer.txt").write_bytes(answer.encode("utf8"))
    return answer
