"""Reproduce original and Harbor Luna Low trials in separate sessions."""

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from harbor.agents.base import BaseAgent
from math_verify import parse, verify
from olymmath.adapter import OlymMathAdapter

MODEL = "gpt-6-luna"
EFFORT = "low"
MAX_OUTPUT = 32768
SUFFIX = (
    "\n\nWrite your complete response to /logs/artifacts/answer.txt.",
    "\n\n请将完整回答写入 /logs/artifacts/answer.txt。",
)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def completion(prompt):
    settings = {
        "model": MODEL,
        "reasoning": {"effort": EFFORT},
        "max_output_tokens": MAX_OUTPUT,
        "store": False,
    }
    key = os.environ["OPENAI_API_KEY"]
    if not key:
        raise RuntimeError("API secret not available")
    req = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(
            {**settings, "input": [{"role": "user", "content": prompt}]}
        ).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as f:
            data = json.load(f)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Luna HTTP {e.code}") from None
    result = "".join(
        c["text"]
        for item in data.get("output", [])
        for c in item.get("content", [])
        if c.get("type") == "output_text"
    )
    capped = (
        data.get("status") == "incomplete"
        and (data.get("incomplete_details") or {}).get("reason") == "max_output_tokens"
    )
    if (
        (not capped and (data.get("status") != "completed" or not result.strip()))
        or not data.get("id")
        or not data.get("model")
    ):
        raise RuntimeError(
            "Unusable Luna completion: status=%s reason=%s output_text=%s usage=%s"
            % (
                data.get("status"),
                (data.get("incomplete_details") or {}).get("reason"),
                bool(result.strip()),
                data.get("usage"),
            )
        )
    return {
        "response": result,
        "id": data["id"],
        "model": data["model"],
        "usage": data.get("usage"),
        "prompt_sha256": digest(prompt),
        "capped": capped,
    }


class LunaHarbor(BaseAgent):
    @staticmethod
    def name():
        return "olymmath-luna-single-completion"

    def version(self):
        return "1.0.0"

    async def setup(self, environment):
        pass

    async def run(self, instruction, environment, context):
        instruction = instruction.removesuffix("\n")
        suffixes = [s for s in SUFFIX if instruction.endswith(s)]
        if len(suffixes) != 1:
            raise ValueError("unexpected Harbor instruction suffix")
        prompt = instruction.removesuffix(suffixes[0])
        result = await asyncio.to_thread(completion, prompt)
        response = self.logs_dir / "luna-answer.txt"
        response.write_bytes(result["response"].encode())
        (self.logs_dir / "luna-receipt.json").write_text(
            json.dumps(result, ensure_ascii=False), encoding="utf-8"
        )
        await environment.upload_file(response, "/logs/artifacts/answer.txt")


def run_stage(label, shard):
    stage = Path("report") / label
    stage.mkdir(parents=True)
    tasks = Path("generated") / label
    adapter = OlymMathAdapter(tasks, Path("upstream"))
    release = adapter.full_rows()
    assert len(release) == 396 and len({row.task_id for row in release}) == 396
    rows = adapter.parity_rows() if shard is None else release[shard::4]
    n = 40 if shard is None else 99
    if len(rows) != n:
        raise ValueError("Unexpected scope size")
    task_ids = [row.task_id for row in rows]
    if adapter.run(split="full", task_ids=task_ids) != (n, 0):
        raise RuntimeError("Task generation failed")
    assert {p.name for p in tasks.iterdir() if p.is_dir()} == set(task_ids)
    helpers = {}
    exec(adapter.helpers, helpers)

    def verdict(raw, gold):
        boxes = helpers["extract_boxed"](raw)
        answer = boxes[-1] if boxes else ""
        try:
            norm = helpers["format_for_math_verify"]
            return int(bool(verify(parse(norm(gold)), parse(norm(answer)))))
        except Exception:
            try:
                return int(bool(helpers["string_compare_answers"](answer, gold)))
            except Exception:
                return 0

    prompts = {}
    for row in rows:
        english = row.split.startswith("EN")
        text = adapter.prompts["PROMPT_EN" if english else "PROMPT_CN"] + row.problem
        rendered = (tasks / row.task_id / "instruction.md").read_bytes().decode()
        if rendered != text + SUFFIX[0 if english else 1] + "\n":
            raise ValueError("Prompt equality failed: " + row.task_id)
        prompts[row.task_id] = text
    with ThreadPoolExecutor(max_workers=4) as pool:
        original = dict(
            zip(prompts, pool.map(completion, prompts.values()), strict=True)
        )
    for row in rows:
        original[row.task_id]["score"] = verdict(
            original[row.task_id]["response"], row.answer
        )
    (stage / "original.json").write_text(
        json.dumps(original, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    jobs = Path("jobs") / label
    subprocess.run(
        [
            "harbor",
            "run",
            "-p",
            str(tasks),
            "-a",
            "luna_paired:LunaHarbor",
            "--n-concurrent",
            "4",
            "--max-retries",
            "0",
            "--jobs-dir",
            str(jobs),
        ],
        check=True,
    )
    compared = {}
    for rec in jobs.glob("*/*/result.json"):
        trial = json.loads(rec.read_text())
        task = trial.get("task_name", "").split("/")[-1]
        if task not in original or task in compared or trial.get("exception_info"):
            raise ValueError("Unexpected Harbor trial or exception: " + task)
        receipt = json.loads(
            (rec.parent / "agent" / "luna-receipt.json").read_text(encoding="utf-8")
        )
        rewards = (trial.get("verifier_result") or {}).get("rewards") or {}
        reward = rewards.get("reward")
        if reward not in (0, 1):
            raise ValueError("missing binary reward: " + task)
        if receipt["prompt_sha256"] != original[task]["prompt_sha256"]:
            raise ValueError("prompt hash mismatch: " + task)
        if (
            verdict(
                receipt["response"],
                next(row.answer for row in rows if row.task_id == task),
            )
            != reward
        ):
            raise ValueError("scorers disagree on same response: " + task)
        receipt["score"] = int(reward)
        compared[task] = receipt
    if set(compared) != set(original):
        raise ValueError("missing paired trials")
    receipts = [x for arm in (original, compared) for x in arm.values()]
    if (
        len({x["model"] for x in receipts}) != 1
        or len({x["id"] for x in receipts}) != 2 * n
    ):
        raise ValueError("model version mismatch or response reuse")
    (stage / "harbor.json").write_text(
        json.dumps(compared, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    summary = {
        "n": n,
        "requested_model": MODEL,
        "returned_model": receipts[0]["model"],
        "reasoning_effort": EFFORT,
        "max_output_tokens": MAX_OUTPUT,
        "prompt_hash_matches": n,
        "same_response_scorer_matches": n,
        "original_correct": sum(x["score"] for x in original.values()),
        "harbor_correct": sum(x["score"] for x in compared.values()),
        "original_capped_ids": [k for k, v in original.items() if v["capped"]],
        "harbor_capped_ids": [k for k, v in compared.items() if v["capped"]],
        "original_scores": {k: v["score"] for k, v in original.items()},
        "harbor_scores": {k: v["score"] for k, v in compared.items()},
    }
    (stage / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(label, json.dumps(summary), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--round", type=int, required=True, choices=(1, 2, 3))
    parser.add_argument(
        "--shard",
        type=int,
        choices=range(4),
        help="Full release shard; omit for parity subset",
    )
    args = parser.parse_args()
    scope = "paired-40" if args.shard is None else f"full-396-s{args.shard}"
    run_stage(f"{scope}-r{args.round}", args.shard)
