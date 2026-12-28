"""Single-turn, independent DeepSeek API calls, with an offline request audit."""

import base64
import hashlib
import json
import os
import time
from pathlib import Path

from ds_transport import MODEL, api_request, read_key

PROJECT = Path(os.environ["REFSPATIAL_WORK"]).resolve()
ROOT = PROJECT
SOURCE = PROJECT / "source"
PLAN = json.loads((SOURCE / "protocol.json").read_text())
PARAMS = {
    "model": MODEL,
    "thinking": {"type": "disabled"},
    "temperature": 0,
    "max_tokens": 128,
    "stream": False,
}
VERSION = "1.0.0"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def selected(stage):
    if stage not in ("pilot", "r1", "r2", "r3"):
        raise ValueError("Unknown stage")
    return {
        item["id"]: item
        for item in PLAN["items"]
        if stage != "pilot" or item["id"] in PLAN["pilot"]
    }


def build(image, prompt):
    raw = Path(image).read_bytes()
    prompt = prompt.strip()
    image_hash, text_hash = sha(raw), sha(prompt.encode())
    (item,) = [
        row
        for row in PLAN["items"]
        if (row["image_sha256"], row["prompt_sha256"]) == (image_hash, text_hash)
    ]
    if raw.startswith(b"\xff\xd8"):
        mime = "image/jpeg"
    elif raw.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    else:
        raise ValueError("Unsupported image")
    url = "data:" + mime + ";base64," + base64.b64encode(raw).decode("ascii")
    content = [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": url, "detail": "original"}},
    ]
    body = {**PARAMS, "messages": [{"role": "user", "content": content}]}
    return item["id"], json.dumps(body, separators=(",", ":")).encode()


def unpack(data):
    (choice,) = data["choices"]
    text = choice["message"]["content"]
    if choice["finish_reason"] not in ("stop", "length") or not isinstance(text, str):
        raise RuntimeError("Abnormal completion. Review before continuing.")
    usage = data["usage"]
    tokens = {
        k: int(usage.get(k, 0))
        for k in (
            "prompt_tokens",
            "completion_tokens",
            "prompt_cache_hit_tokens",
            "prompt_cache_miss_tokens",
        )
    }
    tokens["prompt_tokens"] = int(usage["prompt_tokens"])
    tokens["completion_tokens"] = int(usage["completion_tokens"])
    return {
        "text": text,
        "finish_reason": choice["finish_reason"],
        "usage": tokens,
        "response_model": data["model"],
        "response_id": data["id"],
    }


def query(image, prompt, stage, side, output):
    if side not in ("original", "harbor"):
        raise ValueError("Bad side")
    task, body = build(image, prompt)
    if task not in selected(stage) or stage != os.environ.get(
        "REFSPATIAL_DEEPSEEK_STAGE"
    ):
        raise ValueError("Request outside the selected stage")
    phase = ROOT / "runs" / stage
    if (ROOT / "paused").exists() or (phase / "stopped").exists():
        raise RuntimeError("Requests paused")
    key = read_key()
    output = Path(output)
    output.mkdir(exist_ok=True, parents=True)
    ledger = phase / "requests" / side
    ledger.mkdir(parents=True, exist_ok=True)
    # A transport error may still be billable. Never reissue the request automatically.
    with (ledger / task).open("x") as f:
        f.write(sha(body))
    try:
        start = time.time()
        record = unpack(api_request(key, body, timeout=90))
        record.update(
            id=task,
            model=MODEL,
            settings=PARAMS,
            body_sha256=sha(body),
            started=start,
            duration=round(time.time() - start, 3),
        )
        with (output / "point-result.json").open("x", encoding="utf-8") as f:
            json.dump(record, f, indent=2)
        return record
    except Exception:
        (phase / "stopped").touch()
        raise


def split_instruction(instruction):
    header, prompt = instruction.strip().split("\n\n", 1)
    for name in ("scene.png", "scene.jpg"):
        if (
            header
            == "Use the image at /workspace/"
            + name
            + ". Write your answer to /workspace/answer.txt."
        ):
            return name, prompt
    raise ValueError("Unexpected routing instructions")
