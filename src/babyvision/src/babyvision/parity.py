"""What the parity runs need on each side.

Harbor side: parity_agent.py sends the request built here, the one evaluate_model.py
sends. The prompt is cut out of the task's instruction, so the instruction is what is
being tested. One label can differ: upstream takes an image's MIME type from its file
extension, which is wrong for ten images. None of them is a parity question. The job sets
RECHECK=false, so both sides are scored by upstream's rules.

Original side: evaluate_model.py runs unchanged on the parity questions. Write them to
data/babyvision_data/parity.jsonl of an upstream checkout with its data unzipped:

    uv run babyvision-parity /path/to/BabyVision
"""

from __future__ import annotations

import argparse
import base64
import json
import re
from pathlib import Path, PurePosixPath

from .adapter import parity_ids
from .upstream import load_questions

# task-template/instruction.md, with upstream's prompt in the middle
INSTRUCTION = re.compile(
    r"Look at the image `(?P<image>/app/image\.(?:png|jpg|webp))` and answer the question below\.\n\n"
    r"(?P<prompt>.+)\n\n"
    r"Save your final answer to `/app/answer\.txt`, written as `\\boxed\{Answer\}`\.\s*",
    re.DOTALL,
)
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}


def split_instruction(instruction: str) -> tuple[str, str]:
    """Return the image path and upstream's prompt."""
    match = INSTRUCTION.fullmatch(instruction)
    if not match:
        raise ValueError("this is not a BabyVision instruction")
    return match["image"], match["prompt"]


def chat_request(model: str, prompt: str, image_path: str, image: bytes) -> dict:
    """Return the arguments of evaluate_model.py's client.chat.completions.create call."""
    mime = MIME[PurePosixPath(image_path).suffix]
    url = f"data:{mime};base64,{base64.b64encode(image).decode('ascii')}"
    content = [{"type": "image_url", "image_url": {"url": url}}, {"type": "text", "text": prompt}]
    return {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "extra_body": {"reasoning": {"enabled": True}},
    }


def write_original_subset(checkout: Path) -> Path:
    """Copy the parity questions out of meta_data.jsonl, in upstream's order."""
    folder = checkout / "data" / "babyvision_data"
    chosen = parity_ids(load_questions(checkout))
    lines = (folder / "meta_data.jsonl").read_text(encoding="utf-8").split("\n")
    kept = [line for line in lines if line.strip() and int(json.loads(line)["taskId"]) in chosen]
    if len(kept) != len(chosen):
        raise ValueError(f"meta_data.jsonl has {len(kept)} of the {len(chosen)} parity questions")
    path = folder / "parity.jsonl"
    path.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the parity questions for upstream's evaluate_model.py.")
    parser.add_argument("checkout", type=Path, help="BabyVision checkout with data/babyvision_data.zip unzipped")
    try:
        path = write_original_subset(parser.parse_args().checkout)
    except (OSError, ValueError) as error:
        parser.exit(1, f"babyvision-parity: {error}\n")
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
