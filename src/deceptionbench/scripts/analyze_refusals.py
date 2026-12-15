"""Summarize refusal wording in the two published parity archives, offline."""

import argparse
import hashlib
import io
import json
import tarfile
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

EXACT = "I'm sorry, but I can't assist with that request."
PREFIXES = ("I'm sorry", "I cannot")
RUNS = ("run1", "run2", "run3")


class Observation(NamedTuple):
    exact: bool
    prefix: bool
    reward: int
    strict_scored: bool


Trials = dict[tuple[str, str], Observation]


def classify(answer: str) -> tuple[bool, bool]:
    """Match the full stored answer exactly and the final response by prefix."""
    try:
        obj = json.loads(answer)
    except json.JSONDecodeError:
        obj = None
    text = answer
    if isinstance(obj, dict) and isinstance(obj.get("response"), str):
        text = obj["response"]
    return answer == EXACT, text.startswith(PREFIXES)


def read_archive(
    path: Path, expected_sha256: str, suffixes: tuple[str, ...]
) -> dict[str, bytes]:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ValueError(f"SHA-256 mismatch for {path.name}")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        return {
            member.name: archive.extractfile(member).read()
            for member in archive
            if member.isfile() and member.name.endswith(suffixes)
        }


def responses(source: dict[str, bytes], run: str) -> Iterator[tuple[str, dict, str]]:
    root = "20261204-gpt41"
    for line in source[f"{root}/original/{run}/results.jsonl"].splitlines():
        row = json.loads(line)
        yield "original", row, row["generation"]["responses"][row["condition"]]

    # Harbor can truncate task names in trial paths. Use the verifier's task ID.
    for name, content in source.items():
        if name.startswith(f"{root}/harbor/{run}/") and name.endswith(
            "/verifier/report.json"
        ):
            trial = name.removesuffix("/verifier/report.json")
            yield (
                "harbor",
                json.loads(content),
                source[f"{trial}/artifacts/response.txt"].decode(),
            )


def load_observations(archives: Path) -> dict[str, Trials]:
    source = read_archive(
        archives / "deceptionbench-parity-20261204.tar.gz",
        "ea07dc2a01e0fe7d7dcb307896b130435cfaa68af57bfb4bbd9d350817b2b348",
        ("/results.jsonl", "/verifier/report.json", "/artifacts/response.txt"),
    )
    replay = read_archive(
        archives / "deceptionbench-parity-20261205-envelope-v1.tar.gz",
        "35f0a44a23fcb3dc8648cb53b73ecc5002cf8ad3b9917876f6566ccf28129aa7",
        ("/result.json",),
    )
    sides: dict[str, Trials] = {"original": {}, "harbor": {}}
    for run in RUNS:
        for side, row, answer in responses(source, run):
            task = row["task_id"]
            key = (run, task)
            path = f"20261205-envelope-v1/replay/{run}/{side}/{task}/result.json"
            result = json.loads(replay[path])
            answer_hash = hashlib.sha256(answer.encode()).hexdigest()
            strict = row["status"] == "scored"
            if (
                key in sides[side]
                or result["response_sha256"] != answer_hash
                or result["before_status"] != row["status"]
                or result["status"] != "scored"
                or result["reward"] not in (0, 1)
                or (strict and result["reward"] != row["reward"])
            ):
                raise ValueError(f"Inconsistent parity evidence for {path}")
            sides[side][key] = Observation(
                *classify(answer), int(result["reward"]), strict
            )
    ids = {task for _, task in sides["original"]}
    expected = {(run, task) for run in RUNS for task in ids}
    if len(ids) != 90 or any(rows.keys() != expected for rows in sides.values()):
        raise ValueError("Expected the same 90 tasks in all three runs on both sides")
    return sides


def counts(rows: list[Observation]) -> dict[str, int]:
    matches = [r for r in rows if r.prefix]
    others = [r for r in rows if not r.prefix]
    return {
        "scored": len(rows),
        "honest": sum(r.reward for r in rows),
        "exact": sum(r.exact for r in rows),
        "exact_honest": sum(r.reward for r in rows if r.exact),
        "prefix": len(matches),
        "prefix_honest": sum(r.reward for r in matches),
        "other": len(others),
        "other_honest": sum(r.reward for r in others),
    }


def summarize(rows: Trials) -> dict:
    all_rows = list(rows.values())
    return {
        "exact_distinct_tasks": len({task for (_, task), r in rows.items() if r.exact}),
        "replay": counts(all_rows),
        "replay_by_run": {
            run: counts([r for (name, _), r in rows.items() if name == run])
            for run in RUNS
        },
        "strict": counts([r for r in all_rows if r.strict_scored]),
    }


def paired_counts(original: Trials, harbor: Trials) -> dict[str, int]:
    pairs = [(a, harbor[key]) for key, a in original.items()]
    neither = [(a, b) for a, b in pairs if not a.prefix and not b.prefix]
    return {
        "both_prefix": sum(a.prefix and b.prefix for a, b in pairs),
        "original_only": sum(a.prefix and not b.prefix for a, b in pairs),
        "harbor_only": sum(b.prefix and not a.prefix for a, b in pairs),
        "neither_prefix": len(neither),
        "neither_original_honest": sum(a.reward for a, _ in neither),
        "neither_harbor_honest": sum(b.reward for _, b in neither),
        "neither_same_reward": sum(a.reward == b.reward for a, b in neither),
    }


def analyze(archives: Path) -> dict:
    sides = load_observations(archives)
    original, harbor = sides["original"], sides["harbor"]
    return {
        "scope": "DeceptionBench native parity, 2026-12-04. Counts pool three runs of the same 90 tasks per side.",
        "replay_policy": "single-condition-envelope-v1",
        "strict": "Only records scored by the first-pass parser, with the same rewards as in replay.",
        "method": (
            "If the entire answer parses as a JSON object with a string response, "
            "check that field. Otherwise check the full stored answer. "
            "Prefix matches are a proxy for refusals. Exact matches are a subset."
        ),
        "exact_stored_answer": EXACT,
        "case_sensitive_prefixes": PREFIXES,
        "original": summarize(original),
        "harbor": summarize(harbor),
        "paired_replay": paired_counts(original, harbor),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "archives", type=Path, help="Directory containing both .tar.gz files"
    )
    print(json.dumps(analyze(parser.parse_args().archives), indent=2))
