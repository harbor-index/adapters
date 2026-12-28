## P-Bench → Harbor Adapter

## Overview

This adapter extracts all 222 questions from the Hard split of P-Bench. I
intentionally left out the Easy split, because recent models already solve about
70% of it. As the [parity results](#comparison-with-original-benchmark-parity)
show, the scores roughly match the original benchmark (Strict pass@1: 62.1%
original vs. 65.2% Harbor).

For further details on the implementation, the parity protocol and the caveats,
please check [DETAILS.md](DETAILS.md). That file was written by an AI agent.

## What is P-Bench?

P-Bench tests whether a model can carry out a hypothesis test on its own. In
[its authors' words](https://huggingface.co/datasets/May2222/P-Bench):

> Given only a scientific hypothesis and a dataset, an agent must select an
> appropriate method, compute a p-value, and draw a conclusion.

Most of the tasks come from real datasets in economics, biology, and medicine.
[The paper](https://arxiv.org/abs/2608.07437) describes the sources and quality
checks as follows:

> Tasks are drawn from peer-reviewed economics and biology papers and from
> authoritative biostatistics teaching materials. Every answer key is grounded
> in a logged execution of the canonical reference analysis and audited by
> domain experts.

P-Bench is hard because it evaluates a model's ability to address real
challenges that require specific domain knowledge, rather than general topics
such as coding or NLP tasks.

Scoring: **Raw** (correct decision) and **Strict** (correct decision AND
|Δz| < 0.5 between predicted and gold p-values in two-tailed z-space,
floored at p = 2.2e-16, z clipped at 10), implemented here from the
paper's metric definition.

## Adapter Features

- For the parity test, I used a custom agent
  ([`pbench_parity_agent.py`](pbench_parity_agent.py)) that copies the original
  benchmark's prompt and loop.
- I also ensured that the model can't see the correct answer, by grading its
  answer in a separate container.

## Generated Task Structure

```
p-bench/
└── <task_id>/
    ├── task.toml
    ├── instruction.md            # research question and answer format
    ├── environment/
    │   ├── Dockerfile
    │   └── dataset.csv
    ├── solution/
    │   └── solve.sh              # oracle
    └── tests/
        ├── test.sh
        ├── grade_pbench.py       # Raw and Strict scoring
        └── answer_key.json       # not visible to the agent
```

## Run Evaluation / Harness

Run these commands from the root of this repository.

```bash
# From the registry (once the dataset is published)
harbor run -d p-bench/p-bench -a <agent> -m <model>

# From a local copy (see the next section)
harbor run -p datasets/p-bench -a <agent> -m <model>

# With the reference config, which runs the oracle by default
harbor run -c src/p-bench/run_p-bench.yaml

# A single task
harbor trial start -p datasets/p-bench/<task_id> -a <agent> -m <model>
```

## Usage: Create Task Directories

```bash
cd src/p-bench
uv sync
uv run p-bench --output-dir ../../datasets/p-bench
```

Add `--split parity` to generate only the 22 parity tasks.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| pbench-parity-agent@0.3.0 | deepseek-v4-1-flash-261214 | Strict pass@1 (%) | 3 | 22 (9.9% of 222) | 62.12 ± 4.01 | 65.15 ± 1.52 |
| pbench-parity-agent@0.3.0 | deepseek-v4-1-flash-261214 | Raw pass@1 (%) | 3 | 22 (9.9% of 222) | 84.85 ± 4.01 | 87.88 ± 1.52 |

Scores are mean ± sample SEM. For the parity test, I ran 22 of the 222 tasks
three times on each side, with the same model and settings. The subset is
[`parity_task_ids.txt`](src/p_bench/parity_task_ids.txt), sampled by category
with seed 42.

Links: [original benchmark](https://github.com/jmu27/FisherR1) ·
[patched fork](https://github.com/yuxinl915/FisherR1/tree/harbor-parity) ·
[adapter PR](https://github.com/harbor-index/adapters/pull/70) ·
[dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/416) ·
[parity results](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/14)

Original side, from a checkout of the patched fork:

```bash
export OPENAI_API_KEY=<key>
hf download May2222/P-Bench --repo-type dataset \
    --revision 402205db5904b45b3f1f0aca895980f712fd61d3 --local-dir data/pbench
docker build -f harbor_parity/Dockerfile -t pbench-original-parity .
while read -r TASK; do
  docker run --rm --cpus 1 --memory 2048m -e OPENAI_API_KEY \
      -v "$PWD/data/pbench/tasks:/tasks:ro" -v "$PWD/results/run_1:/out" \
      pbench-original-parity \
      --api-mode chat --model deepseek-v4.1-flash \
      --base-url https://app.ppapi.ai/v1 \
      --task-data-dir /tasks --output-dir /out --tasks "$TASK" --parallel 1
done < <this adapter>/src/p_bench/parity_task_ids.txt
```

Harbor side, from `src/p-bench`:

```bash
export OPENAI_API_KEY=<key>
uv run p-bench --split parity --output-dir ../../datasets/p-bench-parity
PYTHONPATH=. harbor run -p ../../datasets/p-bench-parity \
    -a pbench_parity_agent:PBenchParityAgent -m deepseek-v4.1-flash \
    --ak api_mode=chat --ak endpoint=https://app.ppapi.ai/v1 \
    --ak fisher_r1_dir=<FisherR1 checkout>
```

Scoring, from `src/p-bench`, after rerunning any attempt that did not finish:

```bash
uv run python score_parity_subset.py original <run1> <run2> <run3>
uv run python score_parity_subset.py harbor <job1> <job2> <job3>
```

## Notes & Caveats

I want to bring up some concerns:

1. Both sides used chat mode, because the API doesn't offer this model in the
   original mode.
2. I didn't give the agent access to the internet, as the answers are public
   online.
3. The oracle is just the known "right answer".
4. Two parity tasks often hit the 120-second R limit, and unfinished attempts
   were rerun. The two tasks are:
   - `ols_coefficient_test/v10_simpsons__dfeep__paper_157__task_6`
   - `ols_coefficient_test/dfeep__paper_187__task_5`
5. FisherR1 has no license, and
   [my public fork](https://github.com/yuxinl915/FisherR1/tree/harbor-parity)
   contains its code with a small patch.

[DETAILS.md](DETAILS.md#caveats-in-more-detail) has more on each of these, and
on how the task prompt and environment differ from the original.

## Installation / Prerequisites

- Docker, installed and running.
- Harbor 0.31.0, the version used for the runs above. The parity agent also
  needs the `openai` package in Harbor's Python environment.
- `uv`, to generate the tasks.

## Troubleshooting

- **Docker runs out of networks:** lower the number of concurrent trials with
  `-n`.
- **R hits the 120-second limit in a parity run:** rerun that trial with
  `harbor job resume -p <job> -f RTimeout`.
- **The agent cannot reach its model:** allow the model's host with
  `--allow-agent-host <host>`.

## Citation

```bibtex
@article{miao2026fisherr1,
  title={Fisher-R1: Training LLM Agents for Reliable Hypothesis Testing},
  author={Miao, Jiacheng and Mu, Jin and Chen, Guanhua and Zou, James},
  year={2026},
  url={https://arxiv.org/abs/2608.07437}
}
```

## Authors & Contributions

This adapter is developed and maintained by
[Yuxin Lu](mailto:yuxinlu@cs.cmu.edu).

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines

## Acknowledgement

API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).
