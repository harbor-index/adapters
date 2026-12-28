# CMT-Benchmark

## Overview

This adapter converts all 50 problems in [CMT-Benchmark v2.1.0](https://huggingface.co/datasets/CMTBenchmark/cmt_benchmark/tree/35e1697c9ae50f7eba63762113aeb6d98964f245) to Harbor tasks. Run a single problem by its original zero-based index or generate the whole set. The task directory for index 16 is `cmt-016`.

## What is CMT-Benchmark?

[Pan, Roggeveen and colleagues](https://arxiv.org/abs/2510.05228) wrote problems about condensed matter theory. A response can be a number, a formula in the problem's variables or an expression involving a function. The authors supply both the reference expressions and a [LaTeX grader](https://github.com/JamesRoggeveen/cmt_benchmark_data/tree/c1141831af337724a4a47f66f2410c525c861b66).

## Adapter Features

The generator verifies the dataset and four grading modules against pinned SHA-256 hashes. Only the prompt, the original system instruction and the response path go into the task instructions. The reference expression and the parameter and function declarations stay in the separate verifier and oracle files.

The host-side `cmt-single-turn@0.1.1` agent reproduces the upstream OpenAI-compatible request with one system message and one user message. It removes the file submission instruction before inference, saves the unmodified answer and uploads it to the task. If the output budget runs out before any answer bytes arrive, the agent records the request hashes, served model, finish reason and available token counts without an answer hash. The attempt still scores zero. The API key stays on the host.

## Generated Task Structure

```text
cmt-016/
  task.toml
  instruction.md
  environment/Dockerfile
  solution/solve.sh
  tests/
    Dockerfile
    test.sh
    reference-cmt-016.json
    grade.py
    worker.py
    verifier_init.py
    requirements.txt
    upstream/
      evaluate.py
      cmtbench/
        evaluator.py
        parser.py
        parser_rules.py
```

## Run Evaluation / Harness

Registry publication is pending. Use local paths from this adapter directory after generating the tasks.

```sh
harbor run -c run_cmt-benchmark.yaml
harbor run -p datasets/cmt-benchmark -a nop -i cmt-001 -i cmt-004 -i cmt-009 -i cmt-016 -i cmt-037 -n 2 --max-retries 0
```

For one paid Harbor run, replace the oracle entry in `run_cmt-benchmark.yaml` with the commented `CMTAgent` block. Set `CMT_API_KEY` to an OpenRouter key on the host and `CMT_BASE_URL` to `https://openrouter.ai/api/v1`. In the Harbor environment described below, run `PYTHONPATH="$PWD/src" harbor run -c run_cmt-benchmark.yaml`.

I packed and extracted all 50 tasks with Harbor’s publisher before running the [oracle](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/blob/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark/packed/oracle.json) and [blank controls](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/blob/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark/packed/nop.json). All 50 references earned 1 and all five controls earned 0, with no errors or retries. [Reproduction steps](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/blob/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark/packed/README.md) include the task digests.

The oracle copies each reference answer to `/logs/artifacts/answer.txt`. The verifier reads that file in a separate container. A correct answer earns 1. For any other ordinary outcome, the verifier writes 0 and records `incorrect`, `ungraded`, `invalid` or `missing` in `grade.json`. An infrastructure failure must be investigated before computing scores.

## Usage: Create Task Directories

```sh
uv sync --frozen
uv run --frozen cmt-benchmark --output-dir datasets/cmt-benchmark
uv run --frozen cmt-benchmark --output-dir datasets/cmt-sanity --split sanity
uv run --frozen cmt-benchmark --output-dir datasets/cmt-selection --task-ids 16 cmt-037
```

If upgrading from the original `tests/reference.json` layout, generate into a new directory. Use `--limit` to take the first requested tasks and `--overwrite` to regenerate previously created tasks. The full and parity selections are identical. The five sanity indices are 1, 4, 9, 16 and 37. They cover the three grading routes and include corrected metadata, a long prompt and a multi-part answer.

For offline generation, use `--source-dir` with the pinned `cmt_data.jsonl` saved as `cmt.jsonl`, `scripts/evaluate.py` saved as `evaluate.py`, and `evaluator.py`, `parser.py` and `parser_rules.py` under `cmtbench/`. The SHA-256 checks are identical in both modes.

## Comparison with Original Benchmark (Parity)

[Dataset PR #375](https://github.com/harbor-framework/harbor-datasets/pull/375) · [Parity PR #372](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/372) · [Saved results](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/tree/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark) · [Run instructions](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/blob/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark/reproduction/RUN.md)

Both runners used the same 50 problems in each of three rounds. The five preliminary calls per side are separate. The table shows accuracy over all attempts and the sample standard error across rounds, in percentage points.

| Agent | Model | Metric | Runs per side | Dataset size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---:|---:|---|---|
| cmt-single-turn@0.1.0 | deepseek/deepseek-v4.1-flash-1214 | Accuracy (%) | 3 | 50 (100%) | 52.0000 ± 1.1547 | 49.3333 ± 1.7638 |

The original runner scored 25, 26 and 27 correct out of 50. Harbor scored 23, 25 and 26. The run ranges overlap from 50% to 52%. Each side had 12 unparsed answers. Two additional Harbor calls exhausted the output budget without a final answer. All 26 attempts scored zero. The two graders agreed on every submitted answer. The [per-task log](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/blob/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark/per-task.csv) and [recovery notes](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/blob/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark/report.md) cover the differences.

**Reproducing the measured runs.** The commands below pin adapter `a800f61` and agent `0.1.0`, before the worker and reference-file fixes. The paired scripts expect the old `tests/reference.json` layout. Keep that revision for this comparison. For a single run on the current tasks, follow [Run Evaluation / Harness](#run-evaluation--harness).

The [original-runner fork](https://github.com/Robby955/cmt_benchmark_data/tree/257c77daaa66bd3e8286bd67820c91d206d72505/harbor-parity) contains the measured scripts. The mirror adds a note in `RUN.md` identifying the measured revision. To reproduce both sides, download the scripts with the Hugging Face CLI. The [setup commands](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/blob/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark/reproduction/RUN.md#prepare-without-inference) install the measured Harbor revision in a separate environment and prepare the original runner. Use a clean working directory.

```bash
hf download TrickyRex/cmt-benchmark-parity-experiments --repo-type dataset --revision 42d2bca58349c1169b06e45bd1e0c3e1c069effa --include "adapters/cmt-benchmark/reproduction/*" --local-dir cmt-evaluation
cd cmt-evaluation/adapters/cmt-benchmark/reproduction
git init -q adapter
git -C adapter fetch --depth=1 https://github.com/Robby955/harbor-index-adapters.git a800f61ef028bb86f5ef27a67692e22a5d137814
git -C adapter checkout --detach FETCH_HEAD
git init -q harbor
git -C harbor fetch --depth=1 https://github.com/harbor-framework/harbor.git 3fec2719c2e0e4270e55d771df5898557eeba9c0
git -C harbor checkout --detach FETCH_HEAD
(cd harbor && uv sync --frozen --no-dev --python 3.13)
export PATH="$PWD/harbor/.venv/bin:$PATH"
export PYTHONPATH="$PWD/adapter/src/cmt-benchmark/src"
export HARBOR_TELEMETRY=0 PYTHONDONTWRITEBYTECODE=1
python prepare.py
```

For a fresh paid comparison, set `CMT_API_KEY` on the host. Each command runs the original runner and Harbor together. Inspect the sanity results before starting the full rounds. The client uses OpenRouter with DeepInfra FP8 only, no provider fallback, no tools, a 65,536-token output limit and a 600-second HTTP timeout.

```bash
bash run.sh --live sanity
bash run.sh --live round1 round2 round3
```

The [offline audit](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/blob/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark/README.md#check-the-saved-results) reproduces the scores from the published receipts without making model calls. For the adapter tests below, return to this adapter directory.

For local checks without inference, use the Harbor 0.28.0 environment above with `openai==2.24.0` and `httpx==0.28.1`. The request test uses `httpx.MockTransport`. To include the Docker regression for task 033, first generate the full dataset and set `export CMT_033_VERIFIER_IMAGE="$(docker build -q datasets/cmt-benchmark/cmt-033/tests)"`.

```sh
PYTHONPATH="$PWD/src" python -m unittest discover -s tests -v
```

## Notes & Caveats

- [Standard CLI check](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/blob/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark/packed/codex/README.md). Harbor ran `codex@0.171.0` with `openrouter/openai/gpt-5.4-mini` at medium reasoning effort on the five updated sanity tasks. All five returned valid rewards, with 1 correct and no errors or retries. Only the single-turn comparison contributes to parity.
- The [archive check](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/blob/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark/packed/cache/README.md) reproduced a Docker cache collision on tasks 013 and 015 when Harbor set archive timestamps to zero. Each reference now has a task-specific filename. Docker moves it to `/tests/reference.json` inside the verifier. All 50 reference contents and the scoring code are unchanged from dataset `7dc1f28`.
- The [measured dataset](https://github.com/Robby955/harbor-datasets/tree/1cc8228fc127c60e7dbdb9434153affd15d720ee/datasets/cmt-benchmark) predates the verifier fix. On a worker timeout or nonzero exit the controller checks the reference in a fresh worker. If the reference passes, the submission scores zero as `ungraded`. A broken reference or persistent worker failure remains a trial error. [Replaying the 310 saved calls](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/blob/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark/revision/fidelity/REPLAY.md) reproduced every status and reward.
- Two [upstream grading limitations](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/blob/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark/revision/fidelity/README.md) remain. Problem 001 can accept a repeated spin density. Problem 002 can reject reordered corners tied on the first coordinate. Both behaviors match the pinned grader. On problem 033 a tuple in place of a scalar now scores zero instead of losing the reward.
- The upstream query configuration points to an older anonymous snapshot. This adapter uses the [corrected release](https://huggingface.co/datasets/CMTBenchmark/cmt_benchmark#version-and-changelog). The single-question option in the upstream runner reindexes the selected prompt before reading the solution. This adapter carries each original index and its grading fields together.
- The [upstream DeepSeek route](https://github.com/JamesRoggeveen/cmt_benchmark_data/blob/c1141831af337724a4a47f66f2410c525c861b66/src/cmtbench/query.py#L153-L194) uses `query_together_async` to combine the instruction and task into one user message for [R1 and V3](https://github.com/JamesRoggeveen/cmt_benchmark_data/blob/c1141831af337724a4a47f66f2410c525c861b66/src/cmtbench/config/model_config.json#L30-L39). The pinned release does not list DeepSeek V4.1 Flash. Both sides of this comparison used the [`query_openai_async` format](https://github.com/JamesRoggeveen/cmt_benchmark_data/blob/c1141831af337724a4a47f66f2410c525c861b66/src/cmtbench/query.py#L89-L101) with a separate system message and user message. The original score therefore measures that format only.
- Two source prompts, indices 18 and 28, contain formatting examples that coincide with their references. Both are preserved. As in the original, format and ordering can affect parsing.
- In a [formatting check](https://github.com/harbor-index/adapters/pull/110#pullrequestreview-6381028905) with [per-task results](https://huggingface.co/datasets/TrickyRex/cmt-benchmark-parity-experiments/blob/42d2bca58349c1169b06e45bd1e0c3e1c069effa/adapters/cmt-benchmark/packed/formatting.json), removing only LaTeX spacing commands (backslash-space, `\,`, `\quad`) and `\left` and `\right` from the 24 ungraded answers made 12 score as correct, six per side. These were all six answers to `cmt-002`, four to `cmt-049` (original rounds 1 and 3, Harbor rounds 2 and 3), and one each to `cmt-011` (original round 1) and `cmt-037` (Harbor round 1). In particular, the six zeros on `cmt-002` reflect parsing failures. The published scores use the unmodified answers.
- The paper used human grading for some answers that failed to parse. The automated reward is provisional for such responses. Preserve the raw answers and report the ungraded count separately. A score with these responses counted as misses differs from a human-adjudicated score.
- The verifier imports the upstream grading code without its API clients. It evaluates the transformed mathematical expressions with a restricted arithmetic interpreter in an unprivileged worker. Unsupported syntax can fail to parse. The worker agreed with the upstream scorer on 900 archived responses using their original metadata and 150 controls on this release. This check measures agreement on those cases only.
- Both containers default to offline operation. For the five-task CLI check, mount the pinned Codex and ripgrep binaries read-only and allow only `openrouter.ai` during the agent phase. The linked scripts disable Codex web search. The host allowlist limits the container’s network connections but cannot prevent a provider from running tools on its servers. The verifier remains offline. The host-side parity agent makes a single inference request without tools.

## Installation / Prerequisites

Use Python 3.11 or later, uv, Docker and an external Harbor CLI. Local checks use [Harbor 0.28.0 at 3fec271](https://github.com/harbor-framework/harbor/commit/3fec2719c2e0e4270e55d771df5898557eeba9c0). Generation uses only the Python standard library. The first image build needs network access for pinned dependencies. Standalone model runs require host environment variables `CMT_API_KEY` and `CMT_BASE_URL`. The paired scripts pin the OpenRouter endpoint and only require `CMT_API_KEY`. Oracle and no-answer controls need neither.

## Troubleshooting

If a digest fails, check the source revision and filenames. If there is no reward, inspect the verifier logs and confirm that the Docker build completed. A missing submission and an unparseable expression have different statuses in `verifier/grade.json`. Keep the original spelling of the LaTeX box command.

## Citation

```bibtex
@misc{https://doi.org/10.48550/arxiv.2510.05228,
  doi = {10.48550/ARXIV.2510.05228},
  url = {https://arxiv.org/abs/2510.05228},
  author = {Pan,  Haining and Roggeveen,  James V. and Berg,  Erez and Carrasquilla,  Juan and Chowdhury,  Debanjan and Ganguli,  Surya and Ghimenti,  Federico and Hasik,  Juraj and Hunt,  Henry and Jiang,  Hong-Chen and Kamb,  Mason and Kao,  Ying-Jer and Khatami,  Ehsan and Lawler,  Michael J. and Luo,  Di and Neupert,  Titus and Qi,  Xiaoliang and Brenner,  Michael P. and Kim,  Eun-Ah},
  keywords = {Machine Learning (cs.LG),  Artificial Intelligence (cs.AI),  FOS: Computer and information sciences,  FOS: Computer and information sciences},
  title = {CMT-Benchmark: A Benchmark for Condensed Matter Theory Built by Expert Researchers},
  publisher = {arXiv},
  year = {2025},
  copyright = {Creative Commons Zero v1.0 Universal}
}
```

## Authors & Contributions

Haining Pan, James V. Roggeveen and coauthors developed CMT-Benchmark and its grading software. Rob Sneiderman implemented the Harbor adapter. Contact [Robby955](https://github.com/Robby955) on [the adapter PR](https://github.com/harbor-index/adapters/pull/110).
