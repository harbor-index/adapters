"""Fetch upstream's verdict from the runtime; test.sh turns it into the reward.

Exit status: 0 = upstream's analyzer passes the result file (all of its turns
pass); 10 = it fails it; anything else = no valid verdict (the runtime cannot
produce one, or its answer does not belong to this task's test point), which
is an infrastructure or integrity error, not a score.

The runtime's address is looked up by asking Docker's embedded DNS server
directly, not through /etc/hosts or /etc/resolv.conf, which the agent can
edit; /tests/expected.json (uploaded only at verification time) names the
test point the answer must be about.
"""

import json
import os
import random
import re
import socket
import struct
import sys
import time
import urllib.error
import urllib.request

HOST = "wildagt-runtime"
PORT = 8000
DOCKER_DNS = "127.0.0.11"  # Docker's embedded DNS on user-defined (compose) networks
OUT = "/logs/verifier"


def resolve_with_docker_dns(name, timeout=3.0):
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
        rtype, _cls, _ttl, rdlen = struct.unpack(">HHIH", data[i : i + 10])
        i += 10
        if rtype == 1 and rdlen == 4:
            return socket.inet_ntoa(data[i : i + 4])
        i += rdlen
    return None


def runtime_address():
    try:
        ip = resolve_with_docker_dns(HOST)
        if ip:
            return ip
    except OSError as e:
        print("Docker DNS lookup failed (%s)" % e, file=sys.stderr)
    # Not on a Docker compose network (no embedded DNS): use the system resolver.
    print("warning: resolving %s with the system resolver" % HOST, file=sys.stderr)
    return socket.gethostbyname(HOST)


def fail(msg):
    print(msg, file=sys.stderr)
    sys.exit(1)


expected = json.load(open("/tests/expected.json"))
result = None
for attempt in range(30):
    try:
        url = "http://%s:%d/score" % (runtime_address(), PORT)
        req = urllib.request.Request(url, data=b"{}", method="POST", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=240) as r:
            result = json.loads(r.read())
        break
    except (urllib.error.URLError, ConnectionError, TimeoutError, socket.gaierror) as e:
        print("waiting for the runtime: %s" % e, file=sys.stderr)
        time.sleep(2)
if result is None:
    fail("could not reach the wildagt runtime")

with open(os.path.join(OUT, "score.json"), "w") as f:
    json.dump(result, f, indent=2, ensure_ascii=False)
if result.get("analysis"):
    with open(os.path.join(OUT, "analysis.txt"), "w") as f:
        f.write(result["analysis"])

if "passed" not in result:
    fail("no verdict: %s" % result.get("error"))

# The answer must be upstream's record of this task's test point.
m = re.fullmatch(r"Turn(\d+)_Step(\d+)_([a-z_]+)", expected["target"])
try:
    main = result["result"]["query_results"][0]
    checks = {
        "result file": result["result_file"] == "%s_TurnLevelTF_%s.json" % (expected["conversation"], expected["target"]),
        "conversation": result["result"]["filename"] == expected["conversation"] + ".jsonl",
        "target function": main["target_function"] == m.group(3),
        "target location": main["target_location"] == "Turn %s, Step %s" % (m.group(1), m.group(2)),
        "analysis status": ("Status: ✅ PASS" if result["passed"] else "Status: ❌ FAIL") in result.get("analysis", ""),
    }
except (KeyError, IndexError, TypeError) as e:
    fail("malformed runtime answer: %r" % e)
bad = [k for k, ok in checks.items() if not ok]
if bad:
    fail("runtime answer does not match this test point: %s" % ", ".join(bad))

print("upstream verdict: %s" % ("PASS" if result["passed"] else "FAIL"))
sys.exit(0 if result["passed"] else 10)
