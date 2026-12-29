"""Render every MaritimeBench prompt the way upstream OpenCompass builds it.

Runs inside the parity image (see Dockerfile). It loads the dataset and builds
the prompts with OpenCompass's own code, as ``OpenICLInferTask`` does for
``GenInferencer``: the dataset config from
``opencompass/configs/datasets/maritimebench/maritimebench_gen.py``, its
retriever and its prompt template. Writes one JSON line per question with the
index, the rendered user message and the reference answer.

    python render_prompts.py /out/upstream_prompts.jsonl
"""

import json
import sys

from opencompass.configs.datasets.maritimebench.maritimebench_gen import (
    maritimebench_datasets,
)
from opencompass.registry import ICL_PROMPT_TEMPLATES, ICL_RETRIEVERS
from opencompass.utils import build_dataset_from_cfg


def main() -> None:
    out_path = sys.argv[1]
    cfg = maritimebench_datasets[0]
    dataset = build_dataset_from_cfg(cfg)
    infer_cfg = cfg["infer_cfg"]
    retriever_cfg = dict(infer_cfg["retriever"])
    retriever_cfg["dataset"] = dataset
    retriever = ICL_RETRIEVERS.build(retriever_cfg)
    template = ICL_PROMPT_TEMPLATES.build(infer_cfg["prompt_template"])

    test = dataset.test
    with open(out_path, "w", encoding="utf-8") as out:
        for idx in range(len(test)):
            prompt = retriever.generate_prompt_for_generate_task(
                idx, ice="", prompt_template=template
            )
            out.write(
                json.dumps(
                    {"idx": idx, "prompt": prompt, "answer": test[idx]["answer"]},
                    ensure_ascii=False,
                )
                + "\n"
            )
    print(f"wrote {len(test)} prompts to {out_path}")


if __name__ == "__main__":
    main()
