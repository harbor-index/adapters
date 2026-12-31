"""Settle the verdict. Harbor runs this in the runtime as a [[verifier.collect]]
hook after the agent's container has stopped. It ends any turn still open, runs
upstream's analyzer (through the runtime's /score), and writes the answer to
VERDICT_DIR, which Harbor collects as an artifact and hands to the separate
verifier (tests/score.py). The agent cannot write to this container's files.
"""

import json
import os
import sys
import time
import urllib.request

VERDICT_DIR = "/var/lib/wildagt/verdict"
URL = "http://127.0.0.1:%s/score" % os.environ.get("WILDAGT_PORT", "8000")


def main():
    result = None
    for _ in range(30):
        try:
            req = urllib.request.Request(URL, data=b"{}", method="POST", headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=240) as r:
                result = json.loads(r.read())
            break
        except OSError as e:  # the runtime is not answering yet
            print("waiting for the runtime: %s" % e, file=sys.stderr)
            time.sleep(2)
    if result is None:
        sys.exit("could not reach the wildagt runtime")
    os.makedirs(VERDICT_DIR, exist_ok=True)
    tmp = os.path.join(VERDICT_DIR, ".score.json.tmp")
    with open(tmp, "w") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    os.replace(tmp, os.path.join(VERDICT_DIR, "score.json"))
    print("verdict: %s" % ("PASS" if result.get("passed") else "FAIL" if "passed" in result else "none (%s)" % result.get("error")))


if __name__ == "__main__":
    main()
