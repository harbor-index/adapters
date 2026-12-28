"""MMStar verifier: upstream's exact-match rule.

score_prediction is the per-sample rule of MMStar_eval in
MMStar-Benchmark/MMStar eval/vlmeval/evaluate/mmstar.py at
88f243ab4a39cb339530085c33aecb22819881a1 (also in mmstar/upstream.py). The answer
letter must be the first character of the response (after lower-casing and
stripping), or follow "(", "option " or "the answer is ".

Changes from upstream:
- A missing /app/response.txt (the agent never answered) scores 0. Upstream always
  has a prediction; a failed API call is its fail message, which also scores 0.
"""

import json
from pathlib import Path

RESPONSE_PATH = Path("/app/response.txt")
CONFIG_PATH = Path(__file__).with_name("config.json")
LOG_DIR = Path("/logs/verifier")


def score_prediction(prediction: str, answer: str) -> bool:
    answer = str(answer).lower().strip().replace("\n", " ")
    predict = str(prediction).lower().strip().replace("\n", " ")
    try:
        if answer == predict[0]:
            return True
        if predict[0] == "(" and answer == predict[1]:
            return True
        if predict[0:7] == "option " and answer == predict[7]:
            return True
        if predict[0:14] == "the answer is " and answer == predict[14]:
            return True
    except IndexError:
        pass
    return False


def main() -> None:
    config = json.loads(CONFIG_PATH.read_text())
    if RESPONSE_PATH.is_file():
        response = RESPONSE_PATH.read_text(errors="replace")
        correct = score_prediction(response, config["answer"])
        result = {"response_found": True, "response_start": response.strip()[:80], "answer": config["answer"], "reward": int(correct)}
    else:
        result = {"response_found": False, "response_start": None, "answer": config["answer"], "reward": 0}
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    # reward.json would be read as numeric rewards, so details go elsewhere.
    (LOG_DIR / "details.json").write_text(json.dumps(result, indent=2))
    (LOG_DIR / "reward.txt").write_text(str(result["reward"]))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
