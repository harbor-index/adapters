"""Instruction text for MMSI-Bench tasks.

The adapter renders it; the parity agent parses it back into the image paths
and the exact text the official harness sends after the images.
"""

import re
from pathlib import Path
from typing import Sequence

# MMSIBenchDataset.build_prompt in the official harness.
POST_PROMPT = (
    "Answer with the option's letter from the given choices directly. "
    "Enclose the option's letter within ``."
)
OUTPUT_LINE = "Write your response to /logs/artifacts/answer.txt."
IMAGE_DIR = "/app/images"
TEMPLATE = Path(__file__).parent / "task-template" / "instruction.md"

_PLACEHOLDER = re.compile(r"\{(num_images|image_list|prompt)\}")
_HEADER = re.compile(
    r"The question below is about (\d+) images\. "
    r"They are in /app/images, and the question refers to them in this order:"
)
_IMAGE_LINE = re.compile(r"Image (\d+): (\S+)")
_SUFFIX = "\n\n" + OUTPUT_LINE + "\n"


def official_prompt(question: str) -> str:
    return f"{question}\n{POST_PROMPT}"


def render_instruction(image_paths: Sequence[str], question: str) -> str:
    values = {
        "num_images": str(len(image_paths)),
        "image_list": "\n".join(f"Image {k}: {p}" for k, p in enumerate(image_paths, 1)),
        "prompt": official_prompt(question),
    }
    # One pass, so placeholders inside the question are never substituted.
    return _PLACEHOLDER.sub(lambda m: values[m.group(1)], TEMPLATE.read_text(encoding="utf-8"))


def parse_instruction(text: str) -> tuple[list[str], str]:
    """Return (image paths in order, official prompt) from a rendered instruction."""
    if not text.endswith(_SUFFIX):
        raise ValueError("not an MMSI-Bench instruction: the answer-file line is missing")
    lines = text[: -len(_SUFFIX)].split("\n")
    header = _HEADER.fullmatch(lines[0])
    if header is None:
        raise ValueError("not an MMSI-Bench instruction: unexpected first line")
    n = int(header.group(1))
    if len(lines) < n + 4 or lines[1] != "" or lines[n + 2] != "":
        raise ValueError(f"not an MMSI-Bench instruction: expected {n} image lines")
    image_paths = []
    for k in range(1, n + 1):
        match = _IMAGE_LINE.fullmatch(lines[k + 1])
        if match is None or int(match.group(1)) != k:
            raise ValueError(f"not an MMSI-Bench instruction: bad line for image {k}")
        image_paths.append(match.group(2))
    return image_paths, "\n".join(lines[n + 3 :])
