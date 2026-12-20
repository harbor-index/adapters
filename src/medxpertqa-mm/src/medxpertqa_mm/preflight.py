"""Check an endpoint before a MedXpertQA-MM run: key, model, parameters, image forwarding.

    export OPENAI_API_KEY=...            # and OPENAI_BASE_URL for another endpoint
    python -m medxpertqa_mm.preflight --model <model id>

The requests carry the same parameters as the agent (``llm_request.build_payload``) and
the image is attached exactly as in a run (a base64 ``image_url`` part labelled
``image/jpeg``). The image check asks the model to read a random number drawn into an
image. A model that receives the image returns the number; one behind a gateway that
drops image parts cannot. The same question is also sent without the image, to show the
difference in the reply and in the prompt-token count.

Exit status is 0 only if every check passes. ``--output`` saves the evidence as JSON.
Needs ``httpx`` and ``Pillow`` (``uv sync --extra parity``).
"""

from __future__ import annotations

import argparse
import io
import json
import os
import random
import sys
from typing import Any

import httpx

from .llm_request import SYSTEM_ROLE, build_payload, image_content

NUMBER_QUESTION = (
    "What number is written in the image? Reply with the digits only. "
    "If you were not given an image, reply with the single word NONE."
)


def number_image(number: str) -> bytes:
    """A white JPEG with ``number`` in large black digits."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        raise SystemExit(
            "Pillow is required for the image check: uv sync --extra parity"
        ) from None
    image = Image.new("RGB", (640, 240), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=150)
    left, top, right, bottom = draw.textbbox((0, 0), number, font=font)
    position = ((640 - (right - left)) / 2 - left, (240 - (bottom - top)) / 2 - top)
    draw.text(position, number, fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


class Endpoint:
    def __init__(self, args: argparse.Namespace):
        self.model = args.model.removeprefix("openai/")
        self.base = (
            args.api_base
            or os.environ.get("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        ).rstrip("/")
        self.key = os.environ.get(args.api_key_env, "")
        self.options = {
            "drop_params": tuple(
                p.strip() for p in (args.drop_params or "").split(",") if p.strip()
            ),
            "token_param": args.token_param or None,
            "max_tokens": args.max_tokens,
        }

    def ask(self, content: Any) -> dict[str, Any]:
        """One chat completion; returns a summary instead of raising."""
        messages = [
            {"role": "system", "content": SYSTEM_ROLE},
            {"role": "user", "content": content},
        ]
        payload = build_payload(self.model, messages, **self.options)
        parameters = {k: v for k, v in payload.items() if k != "messages"}
        try:
            response = httpx.post(
                f"{self.base}/chat/completions",
                headers={"Authorization": f"Bearer {self.key}"},
                json=payload,
                timeout=httpx.Timeout(600.0, connect=5.0),
            )
        except httpx.HTTPError as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if response.status_code != 200:
            return {
                "ok": False,
                "status": response.status_code,
                "error": response.text[:1500],
                "request_parameters": parameters,
            }
        data = response.json()
        choice = data["choices"][0]
        message = choice.get("message") or {}
        return {
            "ok": True,
            "served_model": data.get("model"),
            "finish_reason": choice.get("finish_reason"),
            "content": message.get("content"),
            "reasoning_chars": len(message.get("reasoning_content") or ""),
            "logprobs_returned": choice.get("logprobs") is not None,
            "usage": data.get("usage"),
            "request_parameters": parameters,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--model", required=True)
    parser.add_argument("--api-base", default=None)
    parser.add_argument("--api-key-env", default="OPENAI_API_KEY")
    parser.add_argument("--drop-params", default=None)
    parser.add_argument("--token-param", default=None)
    parser.add_argument("--max-tokens", type=int, default=None)
    parser.add_argument("--output", default=None, help="write the evidence as JSON")
    args = parser.parse_args()

    endpoint = Endpoint(args)
    report: dict[str, Any] = {
        "model": endpoint.model,
        "endpoint": endpoint.base,
        "checks": {},
    }
    checks = report["checks"]

    def show(name: str, passed: bool, detail: str) -> None:
        checks[name]["passed"] = passed
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {detail}")

    checks["api_key"] = {}
    show(
        "api_key",
        bool(endpoint.key),
        f"{args.api_key_env} is {'set' if endpoint.key else 'NOT set'}",
    )
    if not endpoint.key:
        sys.exit(1)

    text = endpoint.ask(
        "Q: Which vitamin deficiency causes scurvy?\nA: Let's think step by step."
    )
    checks["text_request"] = text
    if text["ok"]:
        show(
            "text_request",
            bool((text["content"] or "").strip()),
            f"served_model={text['served_model']} finish={text['finish_reason']} "
            f"usage={text['usage']} logprobs_returned={text['logprobs_returned']} "
            f"reasoning_chars={text['reasoning_chars']} reply={text['content']!r:.120}",
        )
    else:
        show(
            "text_request", False, f"status={text.get('status')} {text['error'][:600]}"
        )

    number = "".join(random.SystemRandom().choice("123456789") for _ in range(5))
    image = image_content(number_image(number))
    with_image = endpoint.ask([{"type": "text", "text": NUMBER_QUESTION}, image])
    without_image = endpoint.ask([{"type": "text", "text": NUMBER_QUESTION}])
    checks["image_forwarding"] = {
        "number": number,
        "with_image": with_image,
        "without_image": without_image,
    }
    if with_image["ok"] and without_image["ok"]:
        read = number in (with_image["content"] or "").replace(" ", "").replace(",", "")
        leaked = number in (without_image["content"] or "")
        tokens = [
            (r["usage"] or {}).get("prompt_tokens") for r in (with_image, without_image)
        ]
        show(
            "image_forwarding",
            read and not leaked,
            f"number={number} reply_with_image={with_image['content']!r:.60} "
            f"reply_without_image={without_image['content']!r:.60} "
            f"prompt_tokens with/without image={tokens[0]}/{tokens[1]}",
        )
    else:
        failed = with_image if not with_image["ok"] else without_image
        show(
            "image_forwarding",
            False,
            f"status={failed.get('status')} {failed['error'][:600]}",
        )

    report["passed"] = all(check.get("passed") for check in checks.values())
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
        print(f"evidence written to {args.output}")
    print("PREFLIGHT", "PASSED" if report["passed"] else "FAILED")
    sys.exit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
