"""Audit paired receipts against the frozen source and matching Harbor oracle."""

import argparse
import hashlib
import json
import re
import statistics
import zipfile
from pathlib import Path

from olymmath_lean.adapter import load_records
from olymmath_lean.original import prompt
from olymmath_lean.parity import DEEPSEEK_MODEL, MODEL, PARITY_IDS, request_bytes

ARMS = ("direct", "harbor")
ROUNDS = (1, 2, 3) if MODEL == DEEPSEEK_MODEL else (1, 2)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def audit(archives, oracle, source=None, *, archived=False):
    checksums = {r["task"]: r["checksum"] for r in oracle if r["reward"] == 1}
    require(len(oracle) == len(checksums) == len(PARITY_IDS), "Invalid oracle")
    records = load_records(source)
    expected = {}
    template = (
        Path(__file__).with_name("archived-instruction.md").read_text(encoding="utf-8")
        if archived
        else None
    )
    for task in PARITY_IDS:
        statement = records[task]["formal_statement"]
        payload = request_bytes(
            template.replace("{{statement}}", statement)
            if template
            else prompt(statement)
        )
        expected[task] = hashlib.sha256(payload).hexdigest()
    scores, responses, failures = {}, set(), []
    for archive in archives:
        with zipfile.ZipFile(archive) as z:
            roots = [
                n.removesuffix("README.md")
                for n in z.namelist()
                if n.endswith("adapters/olymmath-lean/README.md")
            ]
            require(len(roots) <= 1, "Ambiguous archive root")
            root = roots[0] if roots else ""
            for entry in z.infolist():
                if entry.is_dir():
                    continue
                if root and not entry.filename.startswith(
                    (
                        root + "original_parity/",
                        root + "harbor_parity/",
                    )
                ):
                    continue
                r = json.loads(z.read(entry))
                task, arm, rnd = r["task"], r["arm"], r["round"]
                key = f"r{rnd}-{task}-{arm}"
                require(task in expected and arm in ARMS and rnd in ROUNDS, key)
                side = "original" if arm == "direct" else "harbor"
                prefix = f"{root}{side}_parity/" if root else ""
                require(
                    r["key"] == key and entry.filename == prefix + key + ".json", key
                )
                if r["reward"] is None:
                    failures.append(key)
                    continue
                require(r["reward"] in (0, 1) and r["exit"] == 0, key)
                require(not r.get("exception") and not r.get("failure"), key)
                require(r["model"] in (MODEL, MODEL.removeprefix("openai.")), key)
                require(r["status"] in ("completed", "incomplete"), key)
                require(r["request_sha256"] == expected[task], f"Prompt drift: {key}")
                for field in ("response_id_sha256", "answer_sha256"):
                    require(re.fullmatch("[a-f0-9]{64}", r[field]), key)
                require(
                    r["response_id_sha256"] not in responses, f"Reused response: {key}"
                )
                responses.add(r["response_id_sha256"])
                if arm == "harbor":
                    require(r["checksum"] == checksums[task], f"Task drift: {key}")
                require((rnd, task, arm) not in scores, f"Duplicate score: {key}")
                scores[rnd, task, arm] = r["reward"]
    return scores, failures


def summarize(scores):
    n = len(PARITY_IDS)
    require(len(scores) == 2 * len(ROUNDS) * n, f"Only {len(scores)} scores")
    result = {}
    for arm in ARMS:
        counts = [sum(scores[r, t, arm] for t in PARITY_IDS) for r in ROUNDS]
        result[arm] = {
            "passes": counts,
            "rates": [k / n for k in counts],
            "mean": statistics.mean(counts) / n,
            "sem": statistics.stdev(counts) / (n * len(ROUNDS) ** 0.5),
        }
    a, b = (result[arm]["passes"] for arm in ARMS)
    # All runs share the same denominator, so compare counts exactly.
    result["overlap"] = max(a) >= min(b) and max(b) >= min(a)
    result["run_mse"] = statistics.mean(((x - y) / n) ** 2 for x, y in zip(a, b))
    result["disagreements"] = [
        {
            arm: [
                t
                for t in PARITY_IDS
                if scores[r, t, arm] == 1 and scores[r, t, other] == 0
            ]
            for arm, other in (ARMS, ARMS[::-1])
        }
        for r in ROUNDS
    ]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", type=Path, nargs="+")
    parser.add_argument("--oracle", type=Path, required=True)
    parser.add_argument("--source", type=Path)
    parser.add_argument(
        "--archived-instruction",
        action="store_true",
        help="Use the exact pre-clarification prompt for the published receipts.",
    )
    args = parser.parse_args()
    scores, failures = audit(
        args.archives,
        json.loads(args.oracle.read_bytes()),
        args.source,
        archived=args.archived_instruction,
    )
    print(json.dumps({"unscored": failures, **summarize(scores)}, indent=2))
