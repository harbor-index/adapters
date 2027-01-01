"""Grade one VisuLogic answer.

Reads /app/answer.txt as if it were the model's reply and takes the option out of
it with upstream's steps, in upstream's order:

1. the last ``\\boxed{...}``, or the whole text if it is just a letter;
2. fixed phrases such as ``Answer: C``;
3. a model that reads the text and names the option. This needs an API key, so it
   only runs when VISULOGIC_JUDGE_MODEL is set. Otherwise a lone letter in
   brackets, lower case or the like still counts, and any other text is wrong.

The reward is 1 if that option is the reference answer, otherwise 0. A missing
answer file, a link or directory in its place, and a file over MAX_ANSWER_BYTES
score 0. If the model in step 3 cannot be reached, the script fails and writes no
reward, because the answer has not been graded.
"""

import json
import os
import stat
import sys
import time
import urllib.request
from pathlib import Path

import upstream_extract as upstream

TASK_DATA = Path("/tests/task_data.json")
ANSWER_FILE = Path("/app/answer.txt")
LOGS_DIR = Path("/logs/verifier")
MAX_ANSWER_BYTES = 256 * 1024

JUDGE_ATTEMPTS = 4
JUDGE_TIMEOUT_SEC = 60


def read_answer(path):
    """Return the text of the answer file, or None if there is nothing to grade."""
    try:
        info = path.lstat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ANSWER_BYTES:
        return None
    text = path.read_bytes().decode("utf-8-sig", errors="replace")
    # Two things that happen to a file and not to a model's reply: the tool that
    # writes it adds a final newline, and printf and sh's echo turn the \b of
    # \boxed into a backspace.
    return text.strip().replace("\x08oxed{", "\\boxed{")


def ask_judge(text, model):
    """Upstream's third step: have a model name the option the text settles on."""
    base_url = os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
    messages = [
        {"role": "system", "content": upstream.JUDGE_SYSTEM},
        {"role": "user", "content": upstream.JUDGE_USER.format(ans=text)},
    ]
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps({"model": model, "messages": messages}).encode(),
        headers={
            "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
            "Content-Type": "application/json",
        },
    )
    for attempt in range(1, JUDGE_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=JUDGE_TIMEOUT_SEC) as reply:
                content = json.load(reply)["choices"][0]["message"]["content"]
            return upstream.parse_judge_reply(content)
        except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
            print(f"judge request {attempt} failed: {error!r}", file=sys.stderr)
            if attempt == JUDGE_ATTEMPTS:
                raise
            time.sleep(2**attempt)


def extract_answer(text, judge_model=None):
    """Return the option the text gives ("N" if none) and the step that found it."""
    boxed = upstream.extract_last_boxed_content(text).strip()
    if boxed in upstream.OPTIONS:
        return boxed, "box"
    phrase = upstream.extract_lang_content(text)
    if phrase in upstream.OPTIONS:
        return phrase, "lang"
    if judge_model:
        return ask_judge(text, judge_model), "judge"
    letter = text.strip(" \t\n.:()[]*_`'\"$").upper()
    return (letter, "letter") if letter in upstream.OPTIONS else ("N", "none")


def main():
    reference = json.loads(TASK_DATA.read_text(encoding="utf-8"))["answer"]
    text = read_answer(ANSWER_FILE)
    if text is None:
        option, step = "N", "no-answer"
    else:
        option, step = extract_answer(text, os.environ.get("VISULOGIC_JUDGE_MODEL"))

    reward = int(option.lower() == reference.lower())
    result = {"reference": reference, "extracted": option, "step": step}
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    (LOGS_DIR / "result.json").write_text(json.dumps(result) + "\n", encoding="utf-8")
    (LOGS_DIR / "reward.txt").write_text(f"{reward}\n", encoding="utf-8")
    print(json.dumps(result), f"reward: {reward}")


if __name__ == "__main__":
    main()
