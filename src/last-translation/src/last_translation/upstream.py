"""Pieces of the Last Translation Benchmark copied from upstream.

Source: https://github.com/zouharvi/last-translation-benchmark at commit
dff586840aa9adb0a7a1b23dc6cd642b0037323a (MIT, Copyright (c) 2026 Vilém Zouhar).
Only the text-only branches are copied, because every LTBv1-eval item is text
only. Each function names the upstream function it mirrors; the unit tests pin the
prompts to the upstream strings at that commit.

This module has no dependencies; tests/judge.py, which runs in the verifier
container, carries copies of the functions it needs, and a unit test keeps them
identical.
"""

from __future__ import annotations

import zlib

UPSTREAM_REPO = "https://github.com/zouharvi/last-translation-benchmark"
UPSTREAM_COMMIT = "dff586840aa9adb0a7a1b23dc6cd642b0037323a"
HF_DATASET = "zouhar/last-translation-benchmark"
HF_REVISION = "a483825ddbe2d7756f5bdfb1e4f611bee9026c4c"
UPSTREAM_JUDGE_MODEL = "google/gemini-3.8-flash"  # scripts/41-score_leaderboard.py


def translation_prompt(
    text: str, src_lang: str, tgt_lang: str, source_instructions: str | None = None
) -> str:
    """server/services.py `translate_openrouter`, text-only branch.

    Identical to scripts/20b-translate_by_extra_models.py `get_prompt` for an
    item without source media.
    """
    prompt = (
        f"Translate the following text from {src_lang} to {tgt_lang}. "
        f"Output only the translation and nothing else:\n{text}"
    )
    if source_instructions:
        prompt += f'\nAdditional instructions for this translation are: "{source_instructions}"'
    return prompt


def verify_prompt(source_text: str, translation: str, rule: str) -> str:
    """server/utils.py `get_prompt_verify`, without source media."""
    return (
        "Your goal is to verify whether a translation fulfills a criterion.\n\n"
        f"Criterion: {rule}\n\nInput: {source_text}\n\n"
        f"Translation to verify: {translation}\n\n"
        "Output only pass or fail and nothing else."
    )


def parse_verdict(res_text: str | None) -> bool:
    """scripts/41-score_leaderboard.py: one judge reply to pass (True) / fail.

    A reply that is None counts as fail; a reply with neither word counts as
    fail. The last token is read first, then the whole reply.
    """
    if res_text is None:
        return False
    tokens = res_text.strip().lower().strip(" \t\n\r.,!?\"'*").split()
    text_clean = tokens[-1] if tokens else ""
    if "pass" in text_clean:
        return True
    if "fail" in text_clean:
        return False
    if "pass" in res_text.lower():
        return True
    if "fail" in res_text.lower():
        return False
    return False


def is_doomlooped_entropy(text: str, threshold: float = 0.03) -> bool:
    """server/utils.py `is_doomlooped_entropy` (returns True for empty text)."""
    if not text:
        return True
    raw_bytes = text.encode("utf-8")
    return len(zlib.compress(raw_bytes)) / len(raw_bytes) < threshold


def postprocess_reply(content: str) -> str:
    """server/services.py `call_llm`: a degenerate reply becomes '"teapot"'."""
    if is_doomlooped_entropy(content):
        return '"teapot"'
    return content


# scripts/utils.py `request_post_with_backoff`, the client every upstream script
# uses: HTTP 418 (the server's answer when the provider rejects a request as a
# bad request or unprocessable) and a reply with "our " 1,000 or more times both
# become the reply "teapot" (the JSON body b'"teapot"', decoded).
REJECTED_REPLY = "teapot"
REJECTED_STATUS = (400, 422)  # BadRequest / UnprocessableEntity, which upstream's server maps to 418


def client_reply(text: str) -> str:
    """scripts/utils.py: a reply with "our " 1,000 or more times becomes "teapot"."""
    if text.count("our ") >= 1_000:
        return REJECTED_REPLY
    return text


def upstream_reply(content: str | None) -> str | None:
    """A chat-completions reply as upstream's scripts receive it (server rule, then client rule)."""
    if content is None:
        return None
    return client_reply(postprocess_reply(content))
