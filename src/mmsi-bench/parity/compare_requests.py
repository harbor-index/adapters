"""Compare two captures of chat-completions requests (from capture_server.py).

Requests are grouped by their text item, the official prompt. A few questions
share the same text with different images, so each group is compared as a
multiset of payloads (JSON with sorted keys). Requests without an image, such
as the official harness's API check, are counted and ignored.

Usage: python compare_requests.py A.jsonl B.jsonl [--subset]
With --subset, every request in B must also be in A; without it the two
captures must hold the same requests. Exits 1 on any difference, and when
there is nothing to compare (no requests with images).
"""

import argparse
import json
import sys
from collections import Counter, defaultdict


def load(path: str) -> tuple[dict[str, Counter], int]:
    groups: dict[str, Counter] = defaultdict(Counter)
    without_images = 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            payload = json.loads(line)
            content = payload["messages"][-1]["content"]
            if not isinstance(content, list) or not any(item.get("type") == "image_url" for item in content):
                without_images += 1
                continue
            text = "\n".join(item["text"] for item in content if item.get("type") == "text")
            groups[text][json.dumps(payload, sort_keys=True)] += 1
    return groups, without_images


def first_difference(a, b, path="$"):
    """Return (path, a value, b value) of the first difference between two JSON values."""
    if type(a) is not type(b):
        return path, a, b
    if isinstance(a, dict):
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                return f"{path}.{key}", a.get(key, "<missing>"), b.get(key, "<missing>")
            found = first_difference(a[key], b[key], f"{path}.{key}")
            if found:
                return found
        return None
    if isinstance(a, list):
        for i, (x, y) in enumerate(zip(a, b)):
            found = first_difference(x, y, f"{path}[{i}]")
            if found:
                return found
        return (f"{path}.length", len(a), len(b)) if len(a) != len(b) else None
    return None if a == b else (path, a, b)


def short(value, limit=120) -> str:
    text = value if isinstance(value, str) else json.dumps(value)
    return text if len(text) <= limit else text[:limit] + f"... ({len(text)} chars)"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--subset", action="store_true", help="only check that B's requests are in A")
    args = parser.parse_args(argv)
    a, a_skipped = load(args.a)
    b, b_skipped = load(args.b)
    total = lambda groups: sum(sum(c.values()) for c in groups.values())
    print(f"A: {total(a)} requests with images ({a_skipped} without images ignored)")
    print(f"B: {total(b)} requests with images ({b_skipped} without images ignored)")

    keys = sorted(b) if args.subset else sorted(set(a) | set(b))
    matched, differing = 0, []
    for key in keys:
        in_a, in_b = a.get(key, Counter()), b.get(key, Counter())
        ok = not (in_b - in_a) if args.subset else in_a == in_b
        if ok:
            matched += sum(in_b.values())
        else:
            differing.append(key)
    checked = total({k: b[k] for k in keys if k in b}) if args.subset else max(total(a), total(b))
    if checked == 0:
        print("Failed: nothing to compare, no requests with images")
        return 1
    print(f"{matched} of {checked} requests identical ({len(keys)} prompts, {len(differing)} differ)")

    for key in differing[:3]:
        in_a, in_b = a.get(key, Counter()), b.get(key, Counter())
        print(f"\nPrompt {short(key.splitlines()[0], 80)!r}: {sum(in_a.values())} in A, {sum(in_b.values())} in B")
        only_a, only_b = list((in_a - in_b).elements()), list((in_b - in_a).elements())
        if only_a and only_b:
            where, x, y = first_difference(json.loads(only_a[0]), json.loads(only_b[0]))
            print(f"  first difference at {where}:\n    A: {short(x)}\n    B: {short(y)}")
    return 1 if differing else 0


if __name__ == "__main__":
    sys.exit(main())
