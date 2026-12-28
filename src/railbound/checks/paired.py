"""Run from src/railbound with upstream and src/railbound/src on PYTHONPATH."""

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from benchmark import RunOptions, run_level
from models import ModelConfig, create_provider
from validator import validate

from railbound.receipt import save_receipt


def read(p):
    return json.loads(p.read_bytes())


def native(slug, config, out, levels):
    directory = out / "native" / slug
    provider = create_provider(config)
    call = provider.complete
    sent = False

    def once(messages):
        nonlocal sent
        if sent:
            raise SystemExit("Unexpected repeat")
        sent = True
        try:
            response = call(messages)
            save_receipt(response, directory / "receipt.json")
            if response.finish_reason != "stop" or not response.text.strip():
                raise SystemExit("Incomplete response")
            return response
        except Exception as exc:  # noqa: BLE001 - redact provider errors before logging
            raise SystemExit(
                f"{type(exc).__name__} status={getattr(exc, 'status_code', None)}"
            ) from None

    provider.complete = once
    try:
        level = read(levels / (slug.upper() + ".json"))
        result = run_level(provider, level, directory, RunOptions(rounds=1))
        assert result["status"] in ("success", "exhausted")
    finally:
        provider.close()


def verify(slug, config, out, levels):
    native_dir = out / "native" / slug
    (path,) = (out / "jobs").glob(f"*/{slug}__*/agent/receipt.json")
    a, b = read(native_dir / "receipt.json"), read(path)
    assert a["request_sha256"] == b["request_sha256"], slug
    assert a["id"] and b["id"] and a["id"] != b["id"]
    assert a["model"] == b["model"] == config.api_model
    assert a["finish"] == b["finish"] == "stop"
    level = read(levels / (slug.upper() + ".json"))
    scores = [int(validate(level, rec["text"])["success"]) for rec in (a, b)]
    original = read(native_dir / (slug.upper() + ".json"))
    assert scores[0] == int(original["status"] == "success")
    assert scores[1] == float((path.parents[1] / "verifier/reward.txt").read_text())
    return {
        "task": slug,
        "native": scores[0],
        "harbor": scores[1],
        "sha256": a["request_sha256"],
    }


def main():
    if not __debug__:
        raise RuntimeError("Run without -O")
    config = ModelConfig.load(os.environ["RAILBOUND_CONFIG"])
    mode, batch = sys.argv[1:]
    if batch in ("control", "spread"):
        from positive import select

        levels = Path("upstream/levels/extended/easy")
        ids = select(levels, batch)
        assert ids == sorted(p.name for p in (Path("tasks") / batch).iterdir())
    else:
        levels = Path("upstream/levels/extended-hard/hard")
        ids = sorted(p.name for p in (Path("tasks") / batch).glob("eh-*"))
        assert len(ids) in {"pilot": (1, 5), "rest": (15, 19), "all": (20,)}[batch]
    out = Path("results") / os.environ["RUN_LABEL"]

    if mode == "native":
        with ThreadPoolExecutor(5) as pool:
            list(pool.map(lambda slug: native(slug, config, out, levels), ids))
    elif mode == "verify":
        rows = [verify(slug, config, out, levels) for slug in ids]
        (out / "verified.json").write_text(json.dumps(rows, indent=2))
        print(
            "Matched and replayed:",
            len(rows),
            {k: sum(x[k] for x in rows) for k in ("native", "harbor")},
        )
    else:
        raise ValueError(mode)


if __name__ == "__main__":
    main()
