"""Load the pinned Multi-Challenge release."""

from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.request
from pathlib import Path

UPSTREAM_REPO = "https://github.com/ekwinox117/multi-challenge"
UPSTREAM_COMMIT = "5ccefcca6a39020d66c1383c4e6a809cb07afa33"
DATA_URL = (
    "https://raw.githubusercontent.com/ekwinox117/multi-challenge/"
    f"{UPSTREAM_COMMIT}/data/benchmark_questions.jsonl"
)
DATA_SHA256 = "06c72d1ffa387481910d100b146295f28ab68c4ba0032743eac5c9195edb596e"
EXPECTED_ROWS = 273
CACHE_DIR = Path.home() / ".cache" / "harbor-adapters" / "multi-challenge"
CACHE_PATH = CACHE_DIR / f"{UPSTREAM_COMMIT}.jsonl"
RESPONSES_URL = (
    "https://raw.githubusercontent.com/ekwinox117/multi-challenge/"
    f"{UPSTREAM_COMMIT}/data/final_model_responses"
)
# Strongest published model first. The release does not label which replies passed.
RESPONSE_FILES = (
    "claude-3-5-sonnet-20241022_responses.jsonl",
    "o1-preview_responses.jsonl",
    "gpt-4o-2024-08-06_responses.jsonl",
    "gemini-1.5-pro-002_responses.jsonl",
    "llama3-1-405b-instruct-v1_responses.jsonl",
    "mistral-large-latest_responses.jsonl",
    "llama-3-3-70b-instruct.jsonl",
    "qwen2-5_72b.jsonl",
    "qwen2-5_14b.jsonl",
    "qwen2_72b.jsonl",
    "llama-3-2-3b-instruct.jsonl",
    "mixtral-8x7b-instruct.jsonl",
)

PARITY_SEED = 20260323
PARITY_FRACTION = 0.10


def load_records(data_file: Path | None = None) -> list[dict]:
    """Load benchmark rows from ``data_file`` or the pinned upstream file."""
    if data_file is not None:
        text = Path(data_file).read_text(encoding="utf-8")
    else:
        text = _cached_upstream()
    records = [json.loads(line) for line in text.splitlines() if line.strip()]
    _validate(records)
    return records


def _cached_upstream() -> str:
    if CACHE_PATH.is_file() and CACHE_PATH.stat().st_size > 0:
        payload = CACHE_PATH.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        if digest != DATA_SHA256:
            raise RuntimeError(
                f"Cached Multi-Challenge file hash {digest} does not match {DATA_SHA256}. "
                f"Delete {CACHE_PATH} and download it again."
            )
        return payload.decode("utf-8")
    try:
        with urllib.request.urlopen(DATA_URL, timeout=60) as response:
            payload = response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(
            f"Could not download Multi-Challenge from {DATA_URL}: {exc}. "
            "Pass --data-file pointing at benchmark_questions.jsonl."
        ) from exc
    digest = hashlib.sha256(payload).hexdigest()
    if digest != DATA_SHA256:
        raise RuntimeError(
            f"Multi-Challenge download hash {digest} does not match {DATA_SHA256}."
        )
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_bytes(payload)
    return payload.decode("utf-8")


def _validate(records: list[dict]) -> None:
    required = {
        "QUESTION_ID",
        "AXIS",
        "CONVERSATION",
        "TARGET_QUESTION",
        "PASS_CRITERIA",
    }
    if not records:
        raise ValueError("Multi-Challenge file has no records.")
    for index, record in enumerate(records):
        missing = required - set(record)
        if missing:
            raise ValueError(f"Record {index} is missing fields: {sorted(missing)}")
    if len(records) != EXPECTED_ROWS:
        raise ValueError(
            f"Expected {EXPECTED_ROWS} Multi-Challenge rows, found {len(records)}."
        )


def load_replies(responses_dir: Path | None = None) -> dict[str, list[dict[str, str]]]:
    """Every non-empty published reply for each question, strongest model first.

    Each item is ``{"text": ..., "source": <filename>}``. The files do not say
    whether the judge accepted the reply.
    """
    chosen: dict[str, list[dict[str, str]]] = {}
    for name in RESPONSE_FILES:
        for question_id, text in _response_rows(name, responses_dir).items():
            if not text.strip():
                continue
            chosen.setdefault(question_id, []).append(
                {"text": text.strip(), "source": name}
            )
    return chosen


def _response_rows(name: str, responses_dir: Path | None) -> dict[str, str]:
    if responses_dir is not None:
        payload = (Path(responses_dir) / name).read_text(encoding="utf-8")
    else:
        payload = _cached_response(name)
    rows: dict[str, str] = {}
    for line in payload.splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        reply = item.get("RESPONSE")
        text = ""
        if isinstance(reply, list):
            for attempt in reply:
                if isinstance(attempt, str) and attempt.strip():
                    text = attempt
                    break
        elif isinstance(reply, str):
            text = reply
        question_id = str(item.get("QUESTION_ID", ""))
        if question_id:
            rows[question_id] = text
    return rows


def _cached_response(name: str) -> str:
    path = CACHE_DIR / "responses" / name
    if path.is_file() and path.stat().st_size > 0:
        return path.read_text(encoding="utf-8")
    url = f"{RESPONSES_URL}/{name}"
    try:
        with urllib.request.urlopen(url, timeout=120) as response:
            payload = response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(
            f"Could not download {url}: {exc}. "
            "Pass --responses-dir pointing at data/final_model_responses."
        ) from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return payload.decode("utf-8")


def parity_ids(records: list[dict]) -> set[str]:
    """Stratified 10% sample, stable for ``PARITY_SEED``.

    About one in ten tasks from each axis, and at least one task per axis.
    """
    import random
    from collections import defaultdict

    grouped: dict[str, list[str]] = defaultdict(list)
    for record in records:
        grouped[record["AXIS"]].append(record["QUESTION_ID"])

    rng = random.Random(PARITY_SEED)
    chosen: list[str] = []
    for axis in sorted(grouped):
        ids = sorted(grouped[axis])
        count = max(1, round(len(ids) * PARITY_FRACTION))
        chosen.extend(rng.sample(ids, count))
    return set(chosen)
