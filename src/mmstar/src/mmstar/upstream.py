"""Upstream MMStar constants, prompt construction and scoring rule.

From MMStar-Benchmark/MMStar at UPSTREAM_COMMIT (eval/, a VLMEvalKit fork):
- the data is eval/vlmeval/utils/dataset_config.py's MMStar.tsv (Lin-Chen/MMStar);
- build_prompt follows TSVDataset.build_prompt in eval/vlmeval/utils/dataset.py
  for an API model (for_llm=False). MMStar.tsv has no A/B/C/D columns (the options
  are written inside `question`), so the prompt is "Question: {question}\n";
- the request defaults follow OpenAIWrapper in eval/vlmeval/api/gpt.py:
  no system prompt, temperature 0, max_tokens 1024 (run.py's --max-new-tokens
  default), images thumbnailed to 512 px and sent as JPEG with detail "low";
- score_prediction is the per-sample rule of MMStar_eval in
  eval/vlmeval/evaluate/mmstar.py.
"""

from __future__ import annotations

UPSTREAM_REPO = "https://github.com/MMStar-Benchmark/MMStar"
UPSTREAM_COMMIT = "88f243ab4a39cb339530085c33aecb22819881a1"
HF_DATASET = "Lin-Chen/MMStar"
HF_REVISION = "bc98d668301da7b14f648724866e57302778ab27"
HF_FILE = "MMStar.tsv"

# OpenAIWrapper defaults (eval/vlmeval/api/gpt.py) and run.py's --max-new-tokens default.
TEMPERATURE = 0
MAX_TOKENS = 1024
IMG_SIZE = 512
IMG_DETAIL = "low"
REQUEST_TIMEOUT_SEC = 60

# The 6 core capabilities and 18 sub-axes, 250 questions per core capability.
CATEGORIES = {
    "coarse perception": ["image scene and topic", "image style & quality", "image emotion"],
    "fine-grained perception": ["object counting", "recognition", "localization"],
    "instance reasoning": ["single-instance reasoning", "cross-instance attribute reasoning", "cross-instance relation reasoning"],
    "logical reasoning": ["code & sequence reasoning", "diagram reasoning", "common reasoning"],
    "science & technology": [
        "biology & chemistry & physics",
        "electronics & energy & mechanical eng.",
        "geography & earth science & agriculture",
    ],
    "math": ["geometry", "numeric commonsense and calculation", "statistical reasoning"],
}


def build_prompt(question: str) -> str:
    """TSVDataset.build_prompt for a multi-choice row with no option columns."""
    return f"Question: {question}\n"


def score_prediction(prediction: str, answer: str) -> bool:
    """MMStar_eval's rule: the answer letter must start the prediction.

    Both strings are lower-cased, stripped and have newlines replaced by spaces.
    The letter may also follow "(", "option " or "the answer is ". Anything else,
    including an empty prediction, is wrong.
    """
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
