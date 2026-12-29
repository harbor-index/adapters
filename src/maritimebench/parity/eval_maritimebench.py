"""OpenCompass run config for the original side of the parity experiment.

Upstream's dataset config (prompt, answer parser and evaluator) is imported
unchanged. The model is OpenCompass's ``OpenAISDK`` client pointed at
Anthropic's OpenAI-compatible endpoint. The key is read from OPENAI_API_KEY
(``key='ENV'``) so it never appears in the saved config.

    opencompass eval_maritimebench.py -w /out/run1

Parity runs on a 500-question subset picked by OpenCompass's own sampler: an
integer ``test_range`` shuffles the indices with ``random.Random(500)`` and
keeps the first 500. ``uv run maritimebench --split parity`` generates the
same 500 questions as Harbor tasks. Set PARITY_SUBSET to None to run all 1,888 questions.
"""

from mmengine.config import read_base
from opencompass.models import OpenAISDK

with read_base():
    from opencompass.configs.datasets.maritimebench.maritimebench_gen import (
        maritimebench_datasets,
    )

PARITY_SUBSET = 500

datasets = maritimebench_datasets
for _d in datasets:
    _d["reader_cfg"]["test_range"] = PARITY_SUBSET

models = [
    dict(  # noqa: C408 (OpenCompass config style)
        abbr="claude-haiku-5-5",
        type=OpenAISDK,
        path="claude-haiku-5-5",
        key="ENV",
        openai_api_base="https://api.anthropic.com/v1/",
        tokenizer_path="gpt-4o",
        query_per_second=4,
        max_out_len=1024,
        max_seq_len=8192,
        batch_size=8,
        retry=4,
        # Adaptive thinking is on by default for this model and counts against
        # max_out_len; on some questions it uses all of it and the reply has no
        # text, which OpenCompass treats as a failed call. Off on both sides.
        extra_body={"thinking": {"type": "disabled"}},
    )
]
