"""Upstream MMMU-Pro constants and prompt construction.

Copied from MMMU-Benchmark/MMMU at UPSTREAM_COMMIT:
- PROMPTS: mmmu-pro/prompts.yaml
- parse_options, construct_prompt, replace_images_tokens: mmmu-pro/infer/infer_gpt.py
"""

from __future__ import annotations

import ast
import re

UPSTREAM_REPO = "https://github.com/MMMU-Benchmark/MMMU"
UPSTREAM_COMMIT = "e68841074635dfc9817be17059d747c095427fb7"
HF_DATASET = "MMMU/MMMU_Pro"
HF_REVISION = "0d7426df4ccb3d8704a992fe6850abee7c262127"

# The two settings that make up the official MMMU-Pro score.
SETTINGS = {
    "standard": "standard (10 options)",
    "vision": "vision",
}

PROMPTS = {
    "cot": {
        "vision": "Write out the multiple-choice question in the image and then solve it. The last line of your response should be of the following format: 'Answer: $LETTER' (without quotes) where LETTER is one of options. Think step by step before answering.",
        "standard": "Answer the preceding multiple choice question. The last line of your response should be of the following format: 'Answer: $LETTER' (without quotes) where LETTER is one of options. Think step by step before answering.",
    },
    "direct": {
        "vision": "Answer with the option letter from the given choices directly. The last line of your response should be of the following format: 'Answer: $LETTER' (without quotes) where LETTER is one of options.",
        "standard": "Answer with the option letter from the given choices directly.",
    },
}

# infer_gpt.py request_with_images
SYSTEM_PROMPT = "You are ChatGPT, a large language model trained by OpenAI, based on the GPT-4 architecture."
MAX_TOKENS = 4096
REQUEST_TIMEOUT_SEC = 60


def replace_images_tokens(input_string: str) -> tuple[str, list[int]]:
    image_order = [int(num) for num in re.findall(r"<image\s+(\d+)>", input_string)]
    input_string = re.sub(r"<image\s+\d+>", "<image>", input_string)
    return input_string, image_order


def parse_options(options: list[str]) -> str:
    option_letters = [chr(ord("A") + i) for i in range(len(options))]
    return "\n".join(f"{letter}. {option}" for letter, option in zip(option_letters, options))


def construct_prompt(question: str, options: str | list[str], mode: str) -> str:
    parsed_options = parse_options(ast.literal_eval(str(options)))
    return f"{question}\n{parsed_options}\n{PROMPTS[mode]['standard']}"


def build_prompt(record: dict, mode: str) -> tuple[str, list[int]]:
    """Return upstream's text prompt and the 1-based image numbers it sends, in order.

    Standard: question + lettered options + instruction, with `<image N>` tags
    replaced by `<image>`; images follow the order of the tags (repeats kept).
    Vision: the instruction alone, with the single screenshot.
    """
    if record["setting"] == "vision":
        return PROMPTS[mode]["vision"], [1]
    return replace_images_tokens(construct_prompt(record["question"], record["options"], mode))
