"""Check upstream's verdict for this task; test.sh turns it into the reward.

This runs in a separate verifier container (task.toml: environment_mode =
"separate") that the agent never touched. Its only input from the trial is
the verdict that the runtime settled after the agent's container had stopped
(environment/runtime/settle.py), collected by Harbor from the runtime's own
filesystem and placed at VERDICT.

Exit status: 0 = upstream's analyzer passes the result file (all of its turns
pass); 10 = it fails it; anything else = no valid verdict (missing, malformed,
or about a different test point), which is an infrastructure or integrity
error, not a score.
"""

import json
import os
import re
import sys

VERDICT = "/var/lib/wildagt/verdict/score.json"
EXPECTED = "/tests/expected.json"
OUT = "/logs/verifier"


class NoVerdict(Exception):
    pass


def check(verdict_path, expected_path, out_dir):
    """Return True (PASS) or False (FAIL); raise NoVerdict if there is no valid verdict."""
    expected = json.load(open(expected_path))
    try:
        result = json.load(open(verdict_path))
    except FileNotFoundError:
        raise NoVerdict("no verdict was collected from the runtime (%s missing)" % verdict_path)
    except ValueError as e:
        raise NoVerdict("the collected verdict is not valid JSON: %s" % e)
    if not isinstance(result, dict):
        raise NoVerdict("the collected verdict is not a JSON object")

    with open(os.path.join(out_dir, "score.json"), "w") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    if isinstance(result.get("analysis"), str):
        with open(os.path.join(out_dir, "analysis.txt"), "w") as f:
            f.write(result["analysis"])

    if not isinstance(result.get("passed"), bool):
        raise NoVerdict("no verdict: %s" % result.get("error"))

    # The verdict must be upstream's record of this task's test point.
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
        raise NoVerdict("malformed verdict: %r" % e)
    bad = [k for k, ok in checks.items() if not ok]
    if bad:
        raise NoVerdict("the verdict does not match this test point: %s" % ", ".join(bad))
    return result["passed"]


def main():
    try:
        passed = check(VERDICT, EXPECTED, OUT)
    except NoVerdict as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    print("upstream verdict: %s" % ("PASS" if passed else "FAIL"))
    sys.exit(0 if passed else 10)


if __name__ == "__main__":
    main()
