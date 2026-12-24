"""Grade one Multi-Challenge reply with the official instance-level judge.

The prompt and model match ekwinox117/multi-challenge evaluator.py at
5ccefcca6a39020d66c1383c4e6a809cb07afa33: gpt-4o-2024-08-06, temperature 0,
structured YES/NO. Placeholders are filled by splitting the template so a
brace inside the reply cannot be read as a format field.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

JUDGE_PROMPT = """You are tasked with evaluating a model response to see if it meets a specific criteria.
The criteria will always be YES/NO evaluation.

The model response is as follows:
<MODEL_RESPONSE>
{}
</MODEL_RESPONSE>

The criteria that the model response must meet is as follows. Be VERY STRICT!:
<CRITERIA>
{}
</CRITERIA>

Print your reasoning followed by your verdict, either "YES" or "NO"."""

JUDGE_MODEL = "gpt-4o-2024-08-06"


def fill_prompt(response: str, criteria: str) -> str:
    left, rest = JUDGE_PROMPT.split("{}", 1)
    middle, right = rest.split("{}", 1)
    return left + response + middle + criteria + right


def write_reward(reward: int) -> None:
    Path("/logs/verifier").mkdir(parents=True, exist_ok=True)
    Path("/logs/verifier/reward.txt").write_text(str(reward))


def main() -> int:
    log_dir = Path("/logs/verifier")
    log_dir.mkdir(parents=True, exist_ok=True)

    ground_truth_path = Path("/tests/ground_truth.json")
    response_path = Path("/workspace/response.txt")
    if not ground_truth_path.is_file():
        print("ERROR: /tests/ground_truth.json not found", file=sys.stderr)
        write_reward(0)
        return 1
    if not response_path.is_file():
        print("ERROR: /workspace/response.txt not found")
        write_reward(0)
        return 0

    ground_truth = json.loads(ground_truth_path.read_text(encoding="utf-8"))
    response = response_path.read_text(encoding="utf-8").strip()
    if not response:
        print("ERROR: response file is empty")
        write_reward(0)
        return 0

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        print("ERROR: OPENAI_API_KEY is not set", file=sys.stderr)
        return 1

    try:
        from openai import OpenAI
        from pydantic import BaseModel
        from typing import Literal
    except ImportError as exc:
        print(f"ERROR: judge dependencies missing: {exc}", file=sys.stderr)
        return 1

    class JudgeResponse(BaseModel):
        reasoning: str
        verdict: Literal["YES", "NO"]

    model_name = os.environ.get("MODEL_NAME", JUDGE_MODEL)
    prompt = fill_prompt(response, ground_truth["target_question"])
    client = OpenAI(api_key=api_key)
    try:
        parsed = client.beta.chat.completions.parse(
            model=model_name,
            temperature=0,
            messages=[{"role": "user", "content": prompt}],
            response_format=JudgeResponse,
        ).choices[0].message.parsed
    except Exception as exc:  # noqa: BLE001 - verifier error, not a wrong answer
        print(f"ERROR: judge call failed: {exc}", file=sys.stderr)
        return 1

    if parsed is None or parsed.verdict not in {"YES", "NO"}:
        print("ERROR: judge returned no verdict", file=sys.stderr)
        return 1

    passed = parsed.verdict == ground_truth["pass_criteria"]
    reward = 1 if passed else 0
    write_reward(reward)
    details = {
        "question_id": ground_truth["question_id"],
        "axis": ground_truth["axis"],
        "verdict": parsed.verdict,
        "pass_criteria": ground_truth["pass_criteria"],
        "passed": passed,
        "reward": reward,
        "reasoning": parsed.reasoning,
        "model": model_name,
    }
    (log_dir / "grading_details.json").write_text(
        json.dumps(details, indent=2),
        encoding="utf-8",
    )
    print(f"Verdict: {parsed.verdict} reward: {reward}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
