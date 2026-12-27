"""Fail-closed local Responses client. Dollar counters stored as integer tenths of a microdollar."""

import http.client
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
from contextlib import closing
from pathlib import Path

MODEL = "gpt-6.2-sol"
UNIT = 10_000_000
CAP = 85 * UNIT
RESERVE = 5 * UNIT
MAX_OUTPUT = 4096
DB = Path(os.environ.get("ROBOESCAPE_LEDGER", Path.home() / ".roboescape-sol.sqlite3"))


class BudgetStop(RuntimeError):
    pass


def cost(usage):
    n, out = usage["input_tokens"], usage["output_tokens"]
    details = usage.get("input_tokens_details") or {}
    read = details.get("cached_tokens", 0)
    written = details.get("cache_write_tokens", n - read)
    if any(type(x) is not int or x < 0 for x in (n, out, read, written)):
        raise ValueError("Unrecognized usage")
    if read + written > n or n > 922000 or out > MAX_OUTPUT:
        raise ValueError("Out-of-contract usage")
    ttl = details.get("cache_write_tokens_details") or {}
    extended = ttl.get("ttl_12h_tokens", 0)
    if type(extended) is not int or not 0 <= extended <= written:
        raise ValueError("Invalid cache duration fields")
    if ttl and ttl.get("ttl_30m_tokens", 0) + extended != written:
        raise ValueError("Unknown cache write rate")
    total = ((n - read - written) * 20 + written * 25 + extended * 25 + read) * (
        2 if n > 272000 else 1
    )
    total += out * (150 if n > 272000 else 100)
    if not 0 < total <= RESERVE:
        raise ValueError("Cannot settle usage")
    return total


class Ledger:
    def __init__(self, db=DB):
        self.db = db
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS calls (
                id INTEGER PRIMARY KEY, trial TEXT NOT NULL, ts INTEGER NOT NULL,
                amount INTEGER NOT NULL, usage TEXT, response_id TEXT UNIQUE)""")

    def reserve(self, trial):
        with closing(sqlite3.connect(self.db, timeout=20)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            total, pending = conn.execute(
                "SELECT COALESCE(sum(amount),0),count(*)-count(usage) FROM calls"
            ).fetchone()
            if pending or total + RESERVE > CAP:
                raise BudgetStop(
                    "Pending request or insufficient headroom. Do not retry."
                )
            return conn.execute(
                "INSERT INTO calls(trial,ts,amount) VALUES(?,?,?)",
                (trial, int(time.time()), RESERVE),
            ).lastrowid

    def settle(self, idx, usage, response_id):
        charge = cost(usage)
        if not isinstance(response_id, str) or not response_id:
            raise ValueError("Missing response id")
        with closing(sqlite3.connect(self.db)) as conn, conn:
            cur = conn.execute(
                "UPDATE calls SET amount=?, usage=?, response_id=? WHERE id=? AND usage IS NULL",
                (charge, json.dumps(usage), response_id, idx),
            )
            if cur.rowcount != 1:
                raise BudgetStop("Unknown or duplicate settlement")
        return charge / UNIT

    def total(self):
        with closing(sqlite3.connect(self.db)) as conn:
            return (
                conn.execute("SELECT COALESCE(sum(amount),0) FROM calls").fetchone()[0]
                / UNIT
            )


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def call(trial, history, tools):
    ledger = Ledger()
    key = os.environ["OPENAI_API_KEY"]
    if not key.strip():
        raise BudgetStop("Missing host credential")
    body = {
        "model": MODEL,
        "input": history,
        "tools": tools,
        "store": False,
        "service_tier": "default",
        "reasoning": {"effort": "medium"},
        "include": ["reasoning.encrypted_content"],
        "max_output_tokens": MAX_OUTPUT,
        "parallel_tool_calls": False,
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    opener = urllib.request.build_opener(NoRedirect)
    idx = ledger.reserve(trial)
    try:
        with opener.open(req, timeout=300) as f:
            resp = json.load(f)
    except urllib.error.HTTPError as exc:
        safe = {}
        try:
            detail = json.loads(exc.read(16384)).get("error", {})
            for field in ("type", "code", "param"):
                value = detail.get(field)
                if (
                    isinstance(value, str)
                    and re.fullmatch(r"[\w.\[\]-]{1,70}", value)
                    and "sk-" not in value
                ):
                    safe[field] = value
        except (ValueError, AttributeError):
            pass
        raise BudgetStop(
            f"HTTP {exc.code} {safe}, pending reservation retained"
        ) from None
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise BudgetStop(
            f"{type(exc).__name__}, pending reservation retained"
        ) from None
    if not resp.get("model", "").startswith(MODEL) or resp.get("service_tier") not in (
        None,
        "default",
    ):
        raise BudgetStop("Unexpected response model or tier")
    ledger.settle(idx, resp["usage"], resp["id"])
    if resp.get("status") != "completed":
        raise RuntimeError("Model response incomplete. Exclude trial from parity.")
    return resp
