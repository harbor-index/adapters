"""Compare this adapter's requests with the ones the original harness builds, offline.

For every generated task the original code is run for real: ``main.complete_item`` (and
through it ``zero_shot_cot``) with ``model.APIAgent`` and the upstream prompt templates, on the question from the upstream
input file and the task's images. Only the network client is replaced, by a recorder that
captures the arguments of ``client.chat.completions.create``. The same question then goes
through ``llm_request`` (instruction parsing, message construction, request parameters),
and the two request sequences must be equal.

Run it with the original harness's Python environment, because it imports upstream code:

    cd <MedXpertQA checkout>/eval && pip install -r harbor_parity/requirements.txt
    PYTHONPATH=<adapters>/src/medxpertqa-mm/src python -m medxpertqa_mm.check_fidelity \
        --upstream-eval . --dataset-dir <adapters>/datasets/medxpertqa-mm-parity

``--write-fixture`` saves the upstream requests of the first ``--limit`` tasks (images
replaced by their SHA-256) for ``tests/test_llm_request.py``, which repeats the comparison
without an upstream checkout.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import sys
import types
from pathlib import Path
from typing import Any

from . import llm_request as lr

RATIONALE = (
    "  Step 1: the image shows the key finding.\nStep 2: so the answer is clear.  "
)
ANSWER = " (C). "


def hash_images(payload: dict[str, Any]) -> dict[str, Any]:
    """Copy of a request with every base64 image replaced by a short digest."""
    payload = copy.deepcopy(payload)
    for message in payload["messages"]:
        if isinstance(message["content"], list):
            for part in message["content"]:
                if part.get("type") == "image_url":
                    url = part["image_url"]["url"]
                    head, _, data = url.partition(",")
                    digest = hashlib.sha256(data.encode()).hexdigest()[:16]
                    part["image_url"]["url"] = f"{head},<sha256:{digest}>"
    return payload


class _Recorder:
    """Stands in for ``openai.OpenAI``: records each request and returns a canned reply."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.chat = types.SimpleNamespace(
            completions=types.SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs: Any) -> Any:
        self.requests.append(copy.deepcopy(kwargs))
        text = RATIONALE if len(self.requests) % 2 == 1 else ANSWER
        message = types.SimpleNamespace(content=text)
        choice = types.SimpleNamespace(message=message, logprobs=None)
        return types.SimpleNamespace(choices=[choice])


def upstream_requests(
    eval_dir: Path, model: str, samples: list[dict[str, Any]], temperature: float
) -> list[list[dict[str, Any]]]:
    """Run upstream's ``complete_item`` on ``samples``; returns the requests per sample."""
    previous_cwd = os.getcwd()
    os.chdir(eval_dir)  # upstream resolves images/<name> relative to eval/
    sys.path.insert(0, str(eval_dir))
    os.environ.setdefault("OPENAI_API_KEY", "unused-offline")
    os.environ["MEDXPERTQA_PARITY_MODEL"] = model
    try:
        import main as upstream  # upstream eval/main.py
        from config import PromptTemplates
        from model import APIAgent

        agent = APIAgent(model)
        agent.temperature = temperature
        templates = PromptTemplates().load_templates("medxpertqa", model)
        run_args = argparse.Namespace(
            model=model, dataset="medxpertqa", method="zero_shot", prompting_type="cot"
        )
        recorded = []
        for index, sample in enumerate(samples, 1):
            agent.client = _Recorder()
            # The entry point main.py uses for every question (system role, zero_shot_cot,
            # answer cleansing, scoring).
            upstream.complete_item(
                run_args, "mm", agent, templates, copy.deepcopy(sample), [], index
            )
            recorded.append(agent.client.requests)
        return recorded
    finally:
        os.chdir(previous_cwd)
        sys.path.remove(str(eval_dir))


def adapter_requests(
    instruction: str, images: list[bytes], model: str, temperature: float
) -> list[dict[str, Any]]:
    """The two requests this adapter sends for a task, given the same canned replies."""
    task = lr.parse_instruction(instruction)
    first = lr.first_turn_messages(task.prompt, images)
    second = lr.second_turn_messages(
        first, RATIONALE.strip(), lr.cot_trigger(model, task.start, task.end)
    )
    return [
        lr.build_payload(model, first, temperature=temperature),
        lr.build_payload(model, second, temperature=temperature),
    ]


def task_inputs(task_dir: Path) -> tuple[str, str, list[bytes]]:
    instruction = (task_dir / "instruction.md").read_text(encoding="utf-8")
    truth = json.loads((task_dir / "tests" / "ground_truth.json").read_text())
    names = lr.parse_instruction(instruction).image_names
    images = [(task_dir / "environment" / "images" / n).read_bytes() for n in names]
    return truth["id"], instruction, images


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--upstream-eval", type=Path, required=True)
    parser.add_argument("--dataset-dir", type=Path, required=True)
    parser.add_argument("--model", action="append", default=None)
    parser.add_argument("--temperature", type=float, default=0)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--write-fixture", type=Path, default=None)
    args = parser.parse_args()
    models = args.model or [
        "deepseek-v4.1-flash",
        "o3-mini-2025-01-31",
        "deepseek-reasoner",
    ]

    eval_dir = args.upstream_eval.resolve()
    task_dirs = sorted(
        (p for p in args.dataset_dir.iterdir() if (p / "task.toml").is_file()),
        key=lambda p: int(re.search(r"(\d+)$", p.name).group(1)),
    )[: args.limit]
    inputs = [task_inputs(p) for p in task_dirs]
    with open(eval_dir / "data/medxpertqa/input/medxpertqa_mm_input.jsonl") as f:
        by_id = {s["id"]: s for s in map(json.loads, filter(str.strip, f))}

    # Upstream reads images from eval/images/<name>; give it this dataset's files.
    image_dir = eval_dir / "images"
    image_dir.mkdir(exist_ok=True)
    for task_dir in task_dirs:
        for image in (task_dir / "environment" / "images").iterdir():
            target = image_dir / image.name
            if not target.exists() or target.read_bytes() != image.read_bytes():
                target.write_bytes(image.read_bytes())

    fixture: dict[str, Any] = {"rationale": RATIONALE, "answer": ANSWER, "cases": []}
    mismatches = 0
    for model in models:
        samples = [by_id[source_id] for source_id, _, _ in inputs]
        theirs_all = upstream_requests(eval_dir, model, samples, args.temperature)
        for (source_id, instruction, images), theirs in zip(inputs, theirs_all):
            ours = adapter_requests(instruction, images, model, args.temperature)
            if ours != theirs:
                mismatches += 1
                print(f"MISMATCH {model} {source_id}")
                for index, (a, b) in enumerate(zip(ours, theirs), 1):
                    for key in sorted(set(a) | set(b)):
                        if a.get(key) != b.get(key):
                            print(f"  request {index}, {key}:")
                            print(f"    adapter : {str(hash_images(a).get(key))[:300]}")
                            print(f"    upstream: {str(hash_images(b).get(key))[:300]}")
            if args.write_fixture:
                fixture["cases"].append(
                    {
                        "model": model,
                        "id": source_id,
                        "instruction": instruction,
                        "image_sha256": [hashlib.sha256(i).hexdigest() for i in images],
                        "upstream_requests": [hash_images(r) for r in theirs],
                    }
                )
        print(f"{model}: {len(inputs)} tasks, {2 * len(inputs)} requests compared")

    if args.write_fixture:
        args.write_fixture.write_text(
            json.dumps(fixture, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"fixture written to {args.write_fixture}")
    print("FIDELITY", "FAILED" if mismatches else "OK", f"({mismatches} mismatches)")
    sys.exit(1 if mismatches else 0)


if __name__ == "__main__":
    main()
