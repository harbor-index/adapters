"""Verifier: close the session, fetch upstream's per-round results, write the reward.

Unanswered messages are answered with "" by the quizmaster (/finish), which is what
upstream records when the agent returns nothing; their checks still run. So by the time
the results are read, every round has run and been checked.

Exit status: 0 = reward written. Anything else = no valid result (the quizmaster cannot
be reached, upstream's loop failed, or rounds are missing): an infrastructure error,
not a score, so no reward is written and Harbor reports the trial as failed.

The quizmaster's address is looked up by asking Docker's embedded DNS server directly,
not through /etc/hosts or /etc/resolv.conf, which the agent can edit.
"""
import argparse
import json
import random
import socket
import struct
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HOST = "quizmaster"
PORT = 8000
DOCKER_DNS = "127.0.0.11"  # Docker's embedded DNS on user-defined (compose) networks
ap = argparse.ArgumentParser()
ap.add_argument("--reward-file", type=Path, default=Path("/logs/verifier/reward.txt"))
REWARD = ap.parse_args().reward_file
OUT = REWARD.parent  # results.json and summary.json go next to the reward
CFG = json.loads((Path(__file__).parent / "config.json").read_text(encoding="utf-8"))


def resolve_with_docker_dns(name: str, timeout: float = 3.0) -> str | None:
    qid = random.randint(0, 0xFFFF)
    qname = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
    query = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0) + qname + struct.pack(">HH", 1, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(query, (DOCKER_DNS, 53))
        data, _ = s.recvfrom(4096)
    finally:
        s.close()
    rid, _flags, _qd, an, _ns, _ar = struct.unpack(">HHHHHH", data[:12])
    if rid != qid:
        return None
    i = 12
    while data[i] != 0:
        i += data[i] + 1
    i += 5
    for _ in range(an):
        if data[i] & 0xC0 == 0xC0:
            i += 2
        else:
            while data[i] != 0:
                i += data[i] + 1
            i += 1
        rtype, _cls, _ttl, rdlen = struct.unpack(">HHIH", data[i:i + 10])
        i += 10
        if rtype == 1 and rdlen == 4:
            return socket.inet_ntoa(data[i:i + 4])
        i += rdlen
    return None


def quizmaster_address() -> str:
    try:
        ip = resolve_with_docker_dns(HOST)
        if ip:
            return ip
    except OSError as e:
        print(f"Docker DNS lookup failed ({e})", file=sys.stderr)
    # Not on a Docker compose network (no embedded DNS): use the system resolver.
    print(f"warning: resolving {HOST} with the system resolver", file=sys.stderr)
    return socket.gethostbyname(HOST)


def fail(msg: str) -> None:
    print(f"no valid result: {msg}; no reward written", file=sys.stderr)
    sys.exit(1)


def call(method: str, path: str, timeout: float = 3600) -> dict:
    headers = {"Content-Type": "application/json", "X-Verifier-Token": CFG["verifier_token"]}
    for attempt in range(30):
        try:
            url = f"http://{quizmaster_address()}:{PORT}{path}"
            req = urllib.request.Request(url, data=b"{}" if method == "POST" else None,
                                         method=method, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            fail(f"{method} {path} returned HTTP {e.code}")
        except (urllib.error.URLError, ConnectionError, TimeoutError, socket.gaierror) as e:
            print(f"waiting for the quizmaster: {e}", file=sys.stderr)
            time.sleep(2)
    fail("could not reach the quizmaster")


finish = call("POST", "/finish")
res = call("GET", "/results")
(OUT / "results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")

excluded = set(CFG["excluded_rounds"])
by_id = {r["round_id"]: r for r in res["rounds"]}
scored = [rid for rid in CFG["round_ids"] if rid not in excluded]
passed = [rid for rid in scored if by_id.get(rid, {}).get("passed")]
missing = [rid for rid in CFG["round_ids"] if rid not in by_id]
error = res.get("error") or finish.get("error")
summary = {
    "scenario": CFG["scenario"], "scored_rounds": len(scored),
    "passed_rounds": len(passed), "excluded_rounds": sorted(excluded),
    "excluded_results": {rid: by_id.get(rid, {}).get("passed") for rid in sorted(excluded)},
    "failed_rounds": [rid for rid in scored if rid not in passed],
    "missing_rounds": missing, "quizmaster_error": error,
}
if error or missing or not res.get("done"):
    summary["reward"] = None
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    fail(f"quizmaster error={bool(error)}, missing rounds={missing}, done={res.get('done')}")
reward = len(passed) / len(scored) if scored else 0.0
summary["reward"] = reward
(OUT / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
REWARD.write_text(f"{reward:.6f}\n")
print(json.dumps(summary, indent=1))
