"""Score one reply with the original evaluation/evaluate.py.

run_model_for_item turns a model reply into a result record (FinalAnswer, or the raw Response when
no answer is extracted), and get_answer scores a file of such records. This script builds the record
the same way from the reply file, runs get_answer on it, and reads the reward from its counting file.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import evaluate

# evaluate.py's command-line defaults: the tagged reasoning prompt and no tail fallback.
CHOICE_PROMPT = "choice_reasoning_tagged"
TAIL_FALLBACK = False


def result_record(question: dict, response: str) -> dict:
    """The record run_model_for_item writes for this reply (evaluate.py lines 631-656)."""
    spec = evaluate.PROMPT_LIBRARY[CHOICE_PROMPT]
    result = question.copy()
    result.update({"PromptName": spec["name"], "AnswerType": spec["answer_type"]})
    thinking = evaluate.extract_thinking(response)
    if thinking:
        result["ThinkingProcess"] = thinking
    final_answer = evaluate.extract_answer(response, spec["answer_type"], [], allow_tail_fallback=TAIL_FALLBACK)
    if final_answer:
        result["FinalAnswer"] = final_answer
    else:
        result["Response"] = response
    if "reasoning" in spec["name"].lower() and not thinking:
        result["Response"] = response
    return result


def score(question: dict, response: str) -> tuple[int, int, dict]:
    """(correct, scored, record): get_answer's counts for this one reply."""
    record = result_record(question, response)
    with tempfile.TemporaryDirectory() as work_dir:
        results_file = Path(work_dir) / "results_answer.jsonl"
        results_file.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
        evaluate.get_answer(str(results_file), work_dir, tail_fallback=TAIL_FALLBACK)
        counting = json.loads((Path(work_dir) / "results_answer_counting.json").read_text(encoding="utf-8"))
    return counting["total"]["correct_num"], counting["total"]["total_num"], record


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--answer", type=Path, required=True)
    parser.add_argument("--tests-dir", type=Path, required=True)
    parser.add_argument("--reward-file", type=Path, required=True)
    parser.add_argument("--report-file", type=Path, required=True)
    args = parser.parse_args()

    # The question sits in a directory named after the task; exactly one may be present.
    (question_file,) = args.tests_dir.glob("*/question.json")
    question = json.loads(question_file.read_text(encoding="utf-8"))
    if not args.answer.is_file():
        reward = 0
        report = {"status": "missing_answer", "gold": question["Answer"], "reward": reward}
    else:
        reward, scored, record = score(question, args.answer.read_text(encoding="utf-8", errors="replace"))
        # A reply of exactly "Failed!!!" is the original's failed-call marker, which get_answer leaves
        # out of the score. Here a failed call ends the parity trial without a reply, so the string can
        # only be the reply itself; it scores 0 instead of letting a trial drop itself from the score.
        report = {
            "status": "scored" if scored else "failed_call_marker",
            "gold": question["Answer"],
            "final_answer": record.get("FinalAnswer"),
            "reward": reward,
        }
    # The reward is written last, so a grader that fails at any earlier step leaves no reward.
    args.report_file.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    args.reward_file.write_text(f"{reward}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
