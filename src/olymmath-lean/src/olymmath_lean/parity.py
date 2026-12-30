"""Shared whole-proof request and response contract for both parity arms."""

import hashlib
import json
import os
import urllib.request
from pathlib import Path

BEDROCK_MODEL = "openai.gpt-5.4-2026-03-05"
DEEPSEEK_MODEL = "deepseek-v4.1-flash-1214"
MODEL = os.environ.get("OLYMMATH_MODEL", BEDROCK_MODEL)
if MODEL not in (BEDROCK_MODEL, DEEPSEEK_MODEL):
    raise ValueError("Unknown OlymMATH model snapshot")
ENDPOINT = "https://bedrock-mantle.us-east-1.api.aws/openai/v1/responses"
PARITY_IDS = tuple(
    f"lean-{i}" for i in json.loads(Path(__file__).with_name("split.json").read_bytes())
)
PREFIX = "Return only the complete Lean source. The harness saves your reply as Candidate.lean.\n\n"


def request_bytes(instruction: str) -> bytes:
    if MODEL == DEEPSEEK_MODEL:
        payload = {
            "model": MODEL,
            "messages": [{"role": "user", "content": PREFIX + instruction.strip()}],
            "temperature": 0.6,
            "reasoning_effort": "high",
            "max_tokens": 32768,
            "stream": False,
        }
        return json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    payload = {
        "model": MODEL,
        "input": PREFIX + instruction.strip(),
        "reasoning": {"effort": "medium"},
        "max_output_tokens": 32768,
        "tools": [],
        "store": False,
    }
    return json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()


def chat_result(data: dict) -> dict:
    if data.get("error") or len(data.get("choices", [])) != 1:
        raise RuntimeError("Invalid chat response")
    choice = data["choices"][0]
    reason = choice.get("finish_reason")
    if reason not in ("stop", "length"):
        raise RuntimeError("Unexpected chat interruption")
    message = choice["message"]
    if message.get("role") != "assistant" or message.get("tool_calls"):
        raise RuntimeError("Unexpected chat message")
    text = message.get("content")
    if text is None and reason == "length":
        text = ""
    if not isinstance(text, str) or (not text and reason == "stop"):
        raise RuntimeError("Missing final chat content")
    return {
        "id": data["id"],
        "model": data["model"],
        "usage": data.get("usage"),
        "status": "completed" if reason == "stop" else "incomplete",
        "incomplete_details": {"reason": "max_output_tokens"}
        if reason == "length"
        else None,
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": text}]}
        ],
    }


def post(body: bytes) -> dict:
    chat = MODEL == DEEPSEEK_MODEL
    token = os.environ["DEEPSEEK_API_KEY" if chat else "AWS_BEARER_TOKEN_BEDROCK"]
    endpoint = (
        os.environ["DEEPSEEK_BASE_URL"].rstrip("/") + "/chat/completions"
        if chat
        else ENDPOINT
    )
    req = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if chat
        else urllib.request.build_opener()
    )
    if chat:
        req.add_unredirected_header("Authorization", req.headers.pop("Authorization"))
    with opener.open(req, timeout=1500) as res:
        result = json.load(res)
    return chat_result(result) if chat else result


def complete(instruction: str, dest: Path, transport=post) -> Path:
    dest.mkdir(parents=True, exist_ok=False)
    body = request_bytes(instruction)
    (dest / "request.json").write_bytes(body)
    result = transport(body)
    if result.get("status") not in {"completed", "incomplete"} or result.get("error"):
        raise RuntimeError("Incomplete API transaction; no proof scored")
    if result.get("model") not in {MODEL, MODEL.removeprefix("openai.")}:
        raise RuntimeError("Unexpected model snapshot")
    if (
        result["status"] == "incomplete"
        and (result.get("incomplete_details") or {}).get("reason")
        != "max_output_tokens"
    ):
        raise RuntimeError("Unscored response interruption")
    messages = [
        item
        for item in result["output"]
        if item["type"] == "message"
        and item.get("role", "assistant") == "assistant"
        and item.get("phase") in (None, "final_answer")
    ]
    final = next(
        (m for m in reversed(messages) if m.get("phase") == "final_answer"),
        messages[-1] if messages else None,
    )
    parts = final["content"] if final else []
    if not parts and result["status"] == "completed":
        raise RuntimeError("No final message in completed response")
    answer = "".join(p["text"] for p in parts if p["type"] == "output_text").encode()
    path = dest / "Candidate.lean"
    path.write_bytes(answer)
    receipt = {
        "model": result["model"],
        "status": result["status"],
        "usage": result.get("usage"),
        "request_sha256": hashlib.sha256(body).hexdigest(),
        "response_id_sha256": hashlib.sha256(result["id"].encode()).hexdigest(),
        "answer_sha256": hashlib.sha256(answer).hexdigest(),
        "content": parts,
    }
    (dest / "receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return path
