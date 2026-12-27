"""MMMU-Pro verifier: upstream answer parsing and exact-match scoring.

parse_multi_choice_response and get_multi_choice_info are copied from
MMMU-Benchmark/MMMU mmmu-pro/evaluate.py at e68841074635dfc9817be17059d747c095427fb7.
Changes from upstream:
- np.argmax(start_indexes) is written in plain Python (first maximum), so the
  verifier needs no numpy.
- When no letter can be parsed, upstream picks a random letter from a stream
  seeded once per result file, so the pick depends on earlier samples. Here the
  stream is seeded per task with "42:<task id>", so a task always gets the same pick.
- A missing /app/response.txt (the agent never answered) scores 0 with no guess.
  Upstream always has a response; a failed request is "" and gets the random pick.
"""

import ast
import json
import random
from pathlib import Path

RESPONSE_PATH = Path("/app/response.txt")
CONFIG_PATH = Path(__file__).with_name("config.json")
LOG_DIR = Path("/logs/verifier")


def get_multi_choice_info(options):
    start_chr = "A"
    all_choices = []
    index2ans = {}
    for i, option in enumerate(options):
        index2ans[chr(ord(start_chr) + i)] = option
        all_choices.append(chr(ord(start_chr) + i))
    return index2ans, all_choices


def _argmax(values):
    best = 0
    for i, value in enumerate(values):
        if value > values[best]:
            best = i
    return best


def parse_multi_choice_response(response, all_choices, index2ans, rng):
    last_answer_pos = response.rfind("Answer:")
    if last_answer_pos != -1:
        # Extract the string after "Answer:"
        answer_str = response[last_answer_pos + len("Answer:"):].strip()
        # Find a unique match in the options
        matching_options = [option for option in all_choices if option in answer_str]
        # If a unique match is found, return that option
        if len(matching_options) == 1:
            return matching_options[0]

    if isinstance(response, str):
        for char in [",", ".", "!", "?", ";", ":", "'"]:
            response = response.strip(char)
        response = " " + response + " "  # add space to avoid partial match
    else:
        response = ""

    index_ans = True
    ans_with_brack = False
    candidates = []
    for choice in all_choices:  # e.g., (A) (B) (C) (D)
        if f"({choice})" in response:
            candidates.append(choice)
            ans_with_brack = True

    if len(candidates) == 0:
        for choice in all_choices:  # e.g., A B C D
            if f"{choice} " in response:
                candidates.append(choice)

    if len(candidates) == 0:
        for choice in all_choices:  # e.g., A. B. C. D.
            if f"{choice}." in response:
                candidates.append(choice)

    # if all above doesn't get candidates, check if the content is larger than 5 tokens and try to parse the example
    if len(candidates) == 0 and len(response.split()) > 5:
        for index, ans in index2ans.items():
            if ans.lower() in response.lower():
                candidates.append(index)
                index_ans = False  # it's content ans.

    if len(candidates) == 0:  # still not get answer, randomly choose one.
        pred_index = rng.choice(all_choices)
    elif len(candidates) > 1:
        start_indexes = []
        if index_ans:
            if ans_with_brack:
                for can in candidates:
                    index = response.rfind(f"({can})")
                    start_indexes.append(index)  # -1 will be ignored anyway
            else:
                for can in candidates:
                    index = response.rfind(f" {can} ")
                    start_indexes.append(index)
        else:
            for can in candidates:
                index = response.lower().rfind(index2ans[can].lower())
                start_indexes.append(index)
        # get the last one
        pred_index = candidates[_argmax(start_indexes)]
    else:  # if only one candidate, use it.
        pred_index = candidates[0]

    return pred_index


def score(response: str, config: dict) -> dict:
    index2ans, all_choices = get_multi_choice_info(ast.literal_eval(str(config["options"])))
    rng = random.Random(f"42:{config['task_id']}")
    pred = parse_multi_choice_response(response, all_choices, index2ans, rng)
    return {"pred": pred, "answer": config["answer"], "reward": 1 if pred == config["answer"] else 0}


def main() -> None:
    config = json.loads(CONFIG_PATH.read_text())
    if RESPONSE_PATH.is_file():
        # An empty file is upstream's failed request (response ""), which
        # falls through to the random pick, as in upstream.
        result = score(RESPONSE_PATH.read_text(errors="replace"), config)
        result["response_found"] = True
    else:
        # The agent never answered: no guess is made for it.
        result = {"pred": None, "answer": config["answer"], "reward": 0, "response_found": False}
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    # reward.json would be read as numeric rewards, so details go elsewhere.
    (LOG_DIR / "details.json").write_text(json.dumps(result, indent=2))
    (LOG_DIR / "reward.txt").write_text(str(result["reward"]))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
