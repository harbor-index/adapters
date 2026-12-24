"""Load the pinned Multi-Challenge release."""

from __future__ import annotations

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
CACHE_PATH = (
    Path.home()
    / ".cache"
    / "harbor-adapters"
    / "multi-challenge"
    / f"{UPSTREAM_COMMIT}.jsonl"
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
        return CACHE_PATH.read_text(encoding="utf-8")
    try:
        with urllib.request.urlopen(DATA_URL, timeout=60) as response:
            payload = response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(
            f"Could not download Multi-Challenge from {DATA_URL}: {exc}. "
            "Pass --data-file pointing at benchmark_questions.jsonl."
        ) from exc
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_bytes(payload)
    return payload.decode("utf-8")


def _validate(records: list[dict]) -> None:
    required = {"QUESTION_ID", "AXIS", "CONVERSATION", "TARGET_QUESTION", "PASS_CRITERIA"}
    if not records:
        raise ValueError("Multi-Challenge file has no records.")
    missing = required - set(records[0])
    if missing:
        raise ValueError(f"Multi-Challenge records are missing fields: {sorted(missing)}")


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
