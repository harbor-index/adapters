"""Oracle: replay the gold API calls of the target turn and, if upstream runs
it, the next turn, through the wildagt runtime.

The runtime reports how many API results the current turn already holds,
including the gold prefix that upstream replays before the agent starts, so the
next gold call is gold[calls_in_turn]; once the turn's gold calls are done, end
the turn.
"""

import json
import subprocess
import sys

gold = json.load(open(sys.argv[1]))


def wildagt(*args):
    out = subprocess.run(["wildagt", *args], capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit("wildagt %s failed: %s" % (args[0], out.stderr.strip()))
    return out.stdout


for _ in range(100):
    st = json.loads(wildagt("status"))
    if st["state"] == "finished":
        if st.get("error"):
            raise SystemExit("runtime error: %s" % st["error"])
        break
    seq = gold["main"] if st["phase"] == "main" else gold["next_turn"]
    n = st["calls_in_turn"]
    if seq is not None and n < len(seq):
        wildagt("call", json.dumps({"api": seq[n]["api"], "params": seq[n].get("params", {})}))
    else:
        wildagt("end-turn")
else:
    raise SystemExit("oracle did not finish")
