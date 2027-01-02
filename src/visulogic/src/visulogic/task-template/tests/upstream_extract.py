"""Answer extraction from VisuLogic-Eval, the benchmark's own evaluation code.

Copied from ``evaluation/eval_model.py`` in
https://github.com/VisuLogic-Benchmark/VisuLogic-Eval at commit
00fba6ddafdc0d6805a4b9455c8df36502aeda2a (Apache-2.0, see LICENSE-VisuLogic-Eval).
Changes: the methods of ``ModelEvaluator`` are functions here and the code is
reformatted. What they return is the same.
"""

import re

OPTIONS = ["A", "B", "C", "D"]

# extract_gpt(), upstream's third step, sends these two messages.
JUDGE_SYSTEM = "You are a helpful and precise assistant for extract the final option in the answer."
JUDGE_USER = (
    "Extract the option in the solution. Just answer only capital letters. "
    "If solution have multi options or has no clear option just answer None.\n"
    "Solution: {ans}\n"
)


def extract_last_boxed_content(text):
    stack = []
    last_boxed_content = None
    text = str(text)
    if len(text) < 3:
        return text

    pattern = re.finditer(r"\\boxed\{|[^\\]\}", text)

    try:
        for match in pattern:
            if match.group().endswith(r"\boxed{"):
                stack.append(match.end())
            elif match.group().endswith("}") and stack:
                start = stack.pop()
                if not stack:
                    last_boxed_content = text[start : match.start() + 1]

        if last_boxed_content:
            latex_commands = [r"\text{", r"\rm{", r"\mathbf{", "$"]
            for cmd in latex_commands:
                last_boxed_content = last_boxed_content.replace(cmd, "")
            last_boxed_content = last_boxed_content.replace("}", "")

            if (
                "LETTER".lower() in last_boxed_content.lower()
                or "or" in last_boxed_content
                or len(last_boxed_content) > 2
            ):
                last_boxed_content = text

    except Exception:
        last_boxed_content = text

    return "N" if last_boxed_content is None else last_boxed_content


def extract_lang_content(ans):
    ans = str(ans)
    ans = ans.replace("<|endoftext|>", "")
    for c in OPTIONS:
        if (
            ans.endswith(f" {c}.")
            or ans.endswith(f" ({c}).")
            or ans.startswith(f"{c}\n")
            or ans.startswith(f"({c})\n")
            or ans.startswith(f"({c}) {c}\n")
        ):
            return c

    lower_ans = ans.lower()
    for flag in [
        "answer:",
        "the final answer is:",
        "the answer is option:",
        "the answer is:",
        "the correct answer is option:",
        "the correct answer is:",
        "the answer should be:",
        "the final answer is",
        "the answer is option",
        "the answer is",
        "the correct answer is option",
        "the correct answer is",
        "the answer should be",
    ]:
        if flag in lower_ans:
            lower_ans = lower_ans.split(flag)[-1].strip()
            lower_ans = lower_ans.split("\n")[0].split(".")[0]
            upper_ans = lower_ans.upper()
            if upper_ans in OPTIONS:
                return upper_ans

    return ans


def parse_judge_reply(reply):
    extracted_answer = reply.strip()
    extracted_answer = extracted_answer.split("\n")[0].split(".")[0]
    return "N" if "none" in extracted_answer.lower() else extracted_answer
