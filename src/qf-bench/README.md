# QF-Bench

## Overview

| Source | Tasks |
|---|---:|
| [Selected QF-Bench tasks (PR #239)](https://github.com/QF-Bench/QuantitativeFinance-Bench/tree/18c315b4979a0001a99b97716c765d7bcd5d528e/tasks) | 14 |
| [Supplemental QF-Bench tasks (PR #240)](https://github.com/QF-Bench/QuantitativeFinance-Bench/tree/b19e856d71d6992a2da5a466b3458c364ed4b71b/tasks) | 11 |

## What is QF-Bench?

> State-aware, interactive benchmark for financial/quantitative agent tasks.

[QuantitativeFinance-Bench README](https://github.com/QF-Bench/QuantitativeFinance-Bench/blob/18c315b4979a0001a99b97716c765d7bcd5d528e/README.md)

## Adapter Features

[Task selection and packaging](src/qf_bench/adapter.py)

## Generated Task Structure

```text
<task-id>/
  task.toml
  instruction.md
  environment/
  solution/
  tests/
  LICENSE
```

## Run Evaluation / Harness

From the adapters repository root, after generating the tasks, run

```bash
harbor run -c src/qf-bench/run_qf-bench.yaml
```

## Usage: Create Task Directories

```bash
cd src/qf-bench
uv run --locked qf-bench --output-dir ../../datasets/qf-bench
uv run --locked qf-bench --split parity --output-dir ../../datasets/qf-bench-parity
```

## Comparison with Original Benchmark (Parity)

| Pilot task | Coverage |
|---|---|
| `american-option-fd-new` | American option pricing |
| `bollinger-backtest-aapl` | Trading strategy backtesting |
| `fama-french-factor-model-new` | Equity factor modeling |

| Agent | Model | Metric | Runs per side | Dataset size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| Qwen Code 0.10.1 | Claude Haiku 4.5 (`claude-haiku-4-5`) | Mean binary verifier reward (0–1) | 3 | 3 of 25 (12%) | 0.444444 ± 0.111111 | 0.333333 ± 0.000000 |

The three tasks come from the 14 selected tasks and cover pricing, backtesting and factor modeling. Each round scored Haiku once per task on each side, for 18 scored trials.

| Task set | Round 1 | Round 2 | Round 3 | Trials passed |
|---|---:|---:|---:|---:|
| Original (QF-Bench PR #239) | 2/3 | 1/3 | 1/3 | 4/9 |
| Harbor adapter | 1/3 | 1/3 | 1/3 | 3/9 |

The round-score ranges overlap at 1/3. The paired mean squared error is 0.037037 on the squared 0–1 scale. [Recorded results](parity_experiment.json) · [Adapter PR #81](https://github.com/harbor-index/adapters/pull/81) · [Dataset PR #347](https://github.com/harbor-framework/harbor-datasets/pull/347) · [Evidence PR #346](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/346) · [Verified evidence files](https://huggingface.co/datasets/jojocat001/qf-bench-parity-experiments/tree/c820555e33db4fcd08c3796716ebe13cd8f99a37/adapters/qf-bench)

To reproduce the three rounds, run the following from `src/qf-bench` after generating the parity split above. Set `QF_SOURCE` to the absolute path of a checkout at `18c315b4979a0001a99b97716c765d7bcd5d528e` and provide the PP API key through the environment.

```bash
(
  set -e
  : "${OPENAI_API_KEY:?Set OPENAI_API_KEY to your PP API key}"
  export OPENAI_API_KEY
  export OPENAI_BASE_URL=https://app.ppapi.ai/v1
  QF_PARITY=../../datasets/qf-bench-parity
  docker build -t qf-parity-preflight/sandbox:18c315b -t finance-bench-sandbox:latest \
    -f "$QF_SOURCE/docker/sandbox.Dockerfile" "$QF_SOURCE"

  runner=(uvx --from 'harbor==0.23.0' harbor run)
  settings=(-a qwen-coder --ak version=0.10.1 --ak "base_url=$OPENAI_BASE_URL"
    -m claude-haiku-4-5 -k 1 -n 2 --force-build --extra-docker-compose "$PWD/evidence/parity-base.yaml"
    --ve UV_HTTP_TIMEOUT=120)
  for round in 1 2 3; do
    "${runner[@]}" "${settings[@]}" --job-name "round-$round-original" -p "$QF_SOURCE/tasks" \
      -i american-option-fd-new -i bollinger-backtest-aapl -i fama-french-factor-model-new
    "${runner[@]}" "${settings[@]}" --job-name "round-$round-adapted" -p "$QF_PARITY"
  done
)
```

## Notes & Caveats

Both sides used the same PP API model alias. The gateway did not identify a dated model snapshot. Two American-option trials reached the 40-minute limit and earned a scored zero after verification. Two attempts interrupted by the provider were repeated, one on each side. The contributor paid $47.54 for the pilot.

The adapter packages the shared sandbox recipe and its requirements inside each build context. Both source revisions use the same shared sandbox recipe. All tasks keep their original prompts, inputs and reference solutions. Two supplemental tasks use a direct Python entry point for grading. `systematic-trend-cta` runs the upstream strategy check. `clustering-pairs-trading` computes the reference data once, checks all six tables and the report, and renders the eight charts in a temporary directory. Both verifiers run without pytest. [Verifier patches](src/qf_bench/verifier-patches)

[Selected tasks](https://github.com/QF-Bench/QuantitativeFinance-Bench/pull/239) · [Supplemental tasks](https://github.com/QF-Bench/QuantitativeFinance-Bench/pull/240) · [Source license (CC BY-NC 4.0)](https://github.com/QF-Bench/QuantitativeFinance-Bench/blob/18c315b4979a0001a99b97716c765d7bcd5d528e/LICENSE)

## Installation / Prerequisites

Git, Python 3.12+ on Linux or macOS, uv, Docker, and Harbor. Some upstream verifier scripts download test dependencies at runtime.

## Troubleshooting

[Upstream shared sandbox recipe](https://github.com/QF-Bench/QuantitativeFinance-Bench/blob/18c315b4979a0001a99b97716c765d7bcd5d528e/docker/sandbox.Dockerfile)

## Citation

```bibtex
@misc{quantitativefinancebench2026,
    title        = {{QuantitativeFinance-Bench}: Benchmarking {AI} Agents on Real-World Quantitative Finance Tasks},
    howpublished = {Accepted poster at the Agenthon workshop at {NeurIPS} 2026},
    year         = {2026},
    url          = {https://www.agenthon.net/#posters},
}
```

## Authors & Contributions

[QF-Bench contributors](https://github.com/QF-Bench/QuantitativeFinance-Bench/graphs/contributors) · [Adapter contributor](https://github.com/PQCat)
