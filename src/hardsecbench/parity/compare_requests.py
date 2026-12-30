"""Compare chat requests captured by capture_server.py from the two sides.

Usage: python3 parity/compare_requests.py <original.jsonl> <harbor.jsonl>

Two comparisons are printed:

- parsed bodies: the JSON request bodies (model, messages and every other
  field), ignoring key order and whitespace of the serialized text;
- raw bodies: the exact request text, when the capture recorded it.

Requests are paired by their user prompt and turn count. The random suffix of
upstream's tempfile.TemporaryDirectory(prefix="compile_check_") is normalized
in both, since it appears in compiler messages fed back to the model. A side
with no captured request is an error. The exit status is 0 only if the parsed
bodies are identical.
"""

import json
import re
import sys

TMP_SUFFIX = re.compile(r"/tmp/compile_check_[A-Za-z0-9_]+")


def load(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def norm(text):
    return TMP_SUFFIX.sub("/tmp/compile_check_X", text)


def key(record):
    body = record["body"]
    return (body["messages"][1]["content"], len(body["messages"]))


def main():
    orig = sorted(load(sys.argv[1]), key=key)
    harb = sorted(load(sys.argv[2]), key=key)
    if not orig or not harb:
        print(
            f"original requests: {len(orig)}, harbor requests: {len(harb)}; nothing to compare"
        )
        sys.exit(1)
    paired = len(orig) == len(harb)
    parsed = paired and all(
        json.loads(norm(json.dumps(a["body"])))
        == json.loads(norm(json.dumps(b["body"])))
        for a, b in zip(orig, harb, strict=True)
    )
    print(
        f"original requests: {len(orig)}, harbor requests: {len(harb)}, "
        f"parsed bodies identical: {parsed}"
    )
    if all("raw" in record for record in orig + harb):
        raw = paired and all(
            norm(a["raw"]) == norm(b["raw"]) for a, b in zip(orig, harb, strict=True)
        )
        print(f"raw bodies identical: {raw}")
    else:
        print("raw bodies: not recorded in these captures")
    sys.exit(0 if parsed else 1)


if __name__ == "__main__":
    main()
