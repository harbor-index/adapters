"""Original side of the parity experiment: upstream's translation and scoring.

Upstream's scripts send every model call through the authors' own server
(scripts/20b-translate_by_extra_models.py and scripts/41-score_leaderboard.py
post to LTB_API_URL with the authors' cookies; the server's `call_llm` then
calls OpenRouter). This runner is the thin fork: it builds the same prompts with
the same upstream functions (last_translation/upstream.py, copied from the
pinned commit and checked against it by the unit tests) and sends the same
chat-completions request (`call_llm`: one user message, seed 0) to the
OpenAI-compatible endpoint in OPENAI_BASE_URL instead of the authors' server.

Per item: translate with the model under test; then, unless the translation is
empty, ask the judge each verification rule (`get_prompt_verify`) and parse the
reply as scripts/41-score_leaderboard.py does. The item passes when every rule
passes; the run's score is the mean over scored items. A reply with no content
is an empty translation, which fails every rule (scripts/40-mt_to_leaderboard.py
submits "" for an item without a translation). Trailing newlines of the
translation are dropped before judging, as the Harbor verifier does with the
answer file.

Replies go through upstream's reply rules, and a request the endpoint rejects
as bad or unprocessable (HTTP 400/422) gets upstream's reply "teapot"
(upstream.py). Outages are retried with backoff; an item whose calls still
fail is left unscored and listed, so it can be run again with --rerun-failed
(Harbor marks the same failures invalid and runs them again). A continued run
must use the settings it started with.

Usage:
  OPENAI_API_KEY=... OPENAI_BASE_URL=... python3 parity/run_original.py \
      --data data/v1.json --ids parity/parity_ids.txt --model gpt-6-luna \
      --judge-model gpt-6-luna --out parity-experiments/original/run_1
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from last_translation.adapter import (
    DATA_SHA256,
    REQUEST_TIMEOUT_SEC,
    clean_base_url,
    eval_items,
    read_id_list,
    scrub,
)
from last_translation.upstream import (
    REJECTED_REPLY,
    REJECTED_STATUS,
    UPSTREAM_COMMIT,
    parse_verdict,
    translation_prompt,
    upstream_reply,
    verify_prompt,
)

MAX_ATTEMPTS = 6
RETRY_STATUS = (408, 409, 429)  # and every 5xx


class CallFailed(RuntimeError):
    pass


def read_records(path: Path) -> list[bytes]:
    """results.jsonl as raw lines, split on b"\\n" only (records keep U+2028/U+2029/U+0085 raw)."""
    return [x for x in path.read_bytes().split(b"\n") if x]


def parse_record(line: bytes) -> dict | None:
    """One results.jsonl line, or None when it is not a whole record (cut off, also inside a character)."""
    try:
        rec = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return rec if isinstance(rec, dict) and "id" in rec else None


def call_llm(client, model: str, prompt: str) -> tuple[str | None, str | None]:
    """upstream `call_llm` over an OpenAI-compatible endpoint, as upstream's scripts receive it.

    Returns (reply after upstream's reply rules, or None for a reply with no
    content; model name the API reported). A 400/422 rejection gives upstream's
    "teapot" reply. Outages are retried; a call that still fails, or another
    4xx (key, permission, unknown model), raises CallFailed and leaves the item
    for --rerun-failed, as the Harbor side runs such a trial again.
    """
    from openai import APIStatusError

    last = None
    for attempt in range(MAX_ATTEMPTS):
        try:
            resp = client.chat.completions.create(
                model=model, messages=[{"role": "user", "content": prompt}], seed=0
            )
            content = resp.choices[0].message.content
            return upstream_reply(None if content is None else str(content)), resp.model
        except APIStatusError as exc:
            if exc.status_code in REJECTED_STATUS:
                return REJECTED_REPLY, None
            if exc.status_code not in RETRY_STATUS and exc.status_code < 500:
                raise CallFailed(f"{type(exc).__name__} {exc.status_code}: {scrub(str(exc))}") from exc
            last = exc
        except Exception as exc:  # noqa: BLE001 - transport errors and malformed responses are retried
            last = exc
        time.sleep(min(60, 2 ** attempt))
    raise CallFailed(f"{type(last).__name__}: {scrub(str(last))}")


def run_item(client, item, model: str, judge_model: str) -> dict:
    prompt = translation_prompt(item.source_text, item.source_lang, item.target_lang, item.source_instructions)
    reply, served = call_llm(client, model, prompt)
    translation = "" if reply is None else reply.rstrip("\n")
    rules, judge_served = [], set()
    if translation == "":
        rules = [{"rule": r, "reply": None, "pass": False} for r in item.rules]
    else:
        for r in item.rules:
            jr, js = call_llm(client, judge_model, verify_prompt(item.source_text, translation, r))
            judge_served.add(js)
            rules.append({"rule": r, "reply": jr, "pass": parse_verdict(jr)})
    return {
        "id": item.id,
        "translation": translation,
        "translation_was_none": reply is None,
        "served_model": served,
        "judge_served_models": sorted(map(str, judge_served)),
        "rules": rules,
        "pass": all(x["pass"] for x in rules),
    }


def main(argv: list[str] | None = None) -> int:
    from importlib import metadata

    from openai import OpenAI

    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--ids", type=Path, required=True, help="one LTBv1 item id per line")
    ap.add_argument("--model", required=True)
    ap.add_argument("--judge-model", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--rerun-failed", action="store_true")
    args = ap.parse_args(argv)

    raw = args.data.read_bytes()
    if hashlib.sha256(raw).hexdigest() != DATA_SHA256:
        print("data file does not match the pinned sha256", file=sys.stderr)
        return 2
    wanted = read_id_list(args.ids)
    by_id = {it.id: it for it in eval_items(json.loads(raw))}
    items = [by_id[i] for i in wanted]

    res_path = args.out / "results.jsonl"
    if res_path.exists() and not args.rerun_failed:
        print(f"{res_path} exists; use --rerun-failed to continue it", file=sys.stderr)
        return 2
    settings = {
        "upstream_commit": UPSTREAM_COMMIT,
        "data_sha256": DATA_SHA256,
        "model": args.model,
        "judge_model": args.judge_model,
        "api_base": clean_base_url(os.environ.get("OPENAI_BASE_URL")),
        "openai_version": metadata.version("openai"),
        "ids_sha256": hashlib.sha256(args.ids.read_bytes()).hexdigest(),
        "n_items": len(items),
    }
    settings_path = args.out / "settings.json"
    if res_path.exists() and not settings_path.exists():
        print(f"{res_path} has no settings.json next to it; start a new run folder", file=sys.stderr)
        return 2
    if settings_path.exists():
        before = json.loads(settings_path.read_text(encoding="utf-8"))
        changed = sorted(k for k in settings if before.get(k) != settings[k])
        if changed:
            print(f"{settings_path} records other settings ({', '.join(changed)}); "
                  "continue a run only with the settings it started with", file=sys.stderr)
            return 2

    # Read what an earlier attempt of this run wrote; nothing is changed until it all checks out.
    done: dict[int, dict] = {}
    keep: list[str] = []
    if res_path.exists():
        lines = read_records(res_path)
        for n, line in enumerate(lines):
            rec = parse_record(line)
            if rec is None:
                if n != len(lines) - 1:
                    print(f"{res_path}:{n + 1} is not a valid record", file=sys.stderr)
                    return 2
                break  # the last record was cut off when the run stopped: run that item again
            done[rec["id"]] = rec
            keep.append(line.decode("utf-8"))
    args.out.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    if res_path.exists():
        # whole records only, each ending in a newline, so appended records start on a new line;
        # written to a side file first, then moved over the old one in one step
        tmp = res_path.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(f"{x}\n" for x in keep), encoding="utf-8")
        os.replace(tmp, res_path)
    todo = [it for it in items if it.id not in done]
    client = OpenAI(max_retries=0, timeout=REQUEST_TIMEOUT_SEC)
    failed = []
    with cf.ThreadPoolExecutor(max_workers=args.workers) as pool, res_path.open("a", encoding="utf-8") as fh:
        futs = {pool.submit(run_item, client, it, args.model, args.judge_model): it for it in todo}
        for fut in cf.as_completed(futs):
            it = futs[fut]
            try:
                rec = fut.result()
            except CallFailed as exc:
                failed.append({"id": it.id, "error": str(exc)})
                continue
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            done[rec["id"]] = rec
    scored = [done[i] for i in wanted if i in done]
    summary = {
        **settings,
        "n_scored": len(scored),
        "n_unscored": len(items) - len(scored),
        "unscored": failed,
        "pass_rate_pct": 100 * sum(r["pass"] for r in scored) / len(scored) if scored else None,
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("n_scored", "n_unscored", "pass_rate_pct")}))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
