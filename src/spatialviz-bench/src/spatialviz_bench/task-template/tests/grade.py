"""Score one reply with the original evaluation/evaluate.py.

run_model_for_item turns a model reply into a result record (FinalAnswer, or the raw Response when
no answer is extracted), and get_answer scores a file of such records. This script builds the record
the same way from the reply file, runs get_answer on it, and reads the reward from its counting file.
"""

import argparse
import json
import multiprocessing
import resource
import signal
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import evaluate

# evaluate.py's command-line defaults: the tagged reasoning prompt and no tail fallback.
CHOICE_PROMPT = "choice_reasoning_tagged"
TAIL_FALLBACK = False
# Some replies (an unclosed <answer> followed by thousands of newlines) make the original's first answer pattern
# backtrack for minutes, past the 120 s verifier timeout, and Harbor would leave that trial out of the score.
# Stopping well inside the timeout keeps such a reply scored. The limit counts CPU time, so a slow disk or a
# paused container does not turn a correct reply into a 0. The kernel enforces it on a child process, because
# some of the regex engine's inner loops never check for Python signal handlers.
REPLY_CPU_LIMIT_SEC = 30
# A reply file this large is read into memory several times over and can exhaust the verifier's 1 GB, which would
# also leave the trial out of the score. Real replies are a few kilobytes.
REPLY_SIZE_LIMIT_BYTES = 10 * 1024 * 1024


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


def _score_in_child(sender, question: dict, response: str, limit_sec: int) -> None:
    # Past the soft limit the kernel sends SIGXCPU, which ends the process; the hard limit is only a backstop.
    resource.setrlimit(resource.RLIMIT_CPU, (limit_sec, limit_sec + 5))
    correct, scored, record = score(question, response)
    # Send only the small result, not the record holding the whole reply.
    sender.send((correct, scored, record.get("FinalAnswer")))
    sender.close()


def score_within_limit(question: dict, response: str, limit_sec: int = REPLY_CPU_LIMIT_SEC):
    """(correct, scored, final_answer) from score(), or None if grading uses more than limit_sec of CPU time."""
    context = multiprocessing.get_context("fork")
    receiver, sender = context.Pipe(duplex=False)
    child = context.Process(target=_score_in_child, args=(sender, question, response, limit_sec))
    child.start()
    sender.close()
    try:
        result = receiver.recv()
    except (EOFError, OSError):
        # The child ended before or while sending; its exit code below says why.
        result = None
    child.join()
    if child.exitcode == -signal.SIGXCPU:
        return None
    if child.exitcode != 0 or result is None:
        # Any other failure is a grader error, not a model answer: no reward is written.
        raise RuntimeError(f"Grading process exited with {child.exitcode}")
    return result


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
    result = None
    answer_present = args.answer.is_file()
    answer_too_large = answer_present and args.answer.stat().st_size > REPLY_SIZE_LIMIT_BYTES
    if answer_present and not answer_too_large:
        result = score_within_limit(question, args.answer.read_text(encoding="utf-8", errors="replace"))
    if not answer_present:
        reward = 0
        report = {"status": "missing_answer", "gold": question["Answer"], "reward": reward}
    elif answer_too_large:
        reward = 0
        report = {"status": "reply_too_large", "gold": question["Answer"], "final_answer": None, "reward": reward}
    elif result is None:
        reward = 0
        report = {"status": "reply_too_slow", "gold": question["Answer"], "final_answer": None, "reward": reward}
    else:
        reward, scored, final_answer = result
        # A reply of exactly "Failed!!!" is the original's failed-call marker, which get_answer leaves
        # out of the score. Here a failed call ends the parity trial without a reply, so the string can
        # only be the reply itself; it scores 0 instead of letting a trial drop itself from the score.
        report = {
            "status": "scored" if scored else "failed_call_marker",
            "gold": question["Answer"],
            "final_answer": final_answer,
            "reward": reward,
        }
    # The reward is written last, so a grader that fails at any earlier step leaves no reward.
    args.report_file.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    args.reward_file.write_text(f"{reward}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
