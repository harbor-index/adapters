# LiveMathematicianBench

## Overview

This adapter converts all 116 questions from the June 2026 hard split of LiveMathematicianBench v7 into Harbor tasks. Each task asks for one of five answer choices. The verifier scores the letter in the submitted file. The full set and the two smaller splits use the same task files for each question.

## What is LiveMathematicianBench?

[He et al.](https://arxiv.org/abs/2604.01754) use recent mathematical research to build questions for evaluating mathematical reasoning. This adapter covers the multiple-choice evaluation in the [June split](https://huggingface.co/datasets/hendrydong/livemath-v7-2603-2606/tree/9484874c918ce53b23f2195a27edcd78361369f9/202606/hard).

The [bench-pool entry](https://harbor-index.github.io/bench-pool/#/b/bp-000402) describes a 177-question hard set. The [v7 release](https://huggingface.co/datasets/hendrydong/livemath-v7-2603-2606/blob/9484874c918ce53b23f2195a27edcd78361369f9/README.md) contains 431 hard questions. I chose June, the latest complete month in that release, to evaluate one monthly set in full. This excludes March (112), April (108) and May (95). Compare these results with the June column only. The overall leaderboard uses all four months.

## Adapter Features

The converter reads the [pinned data file](https://huggingface.co/datasets/hendrydong/livemath-v7-2603-2606/blob/9484874c918ce53b23f2195a27edcd78361369f9/202606/hard/qaEval_202606_ge5_hard.json) and verifies its SHA-256 digest. The [original evaluator](https://github.com/LinyangHe/LiveMathematicianBench/blob/524d8fdc5a987c9d43948ccdbd7d76ba03fbd970/pipeline/scripts/test_qa_accuracy.py) shuffles the choices using seed `20260227`, the source ID and `ge5_hard`. The adapter repeats that shuffle and records the answer letter after shuffling.

The last line of each Harbor instruction gives the answer path. For the one-turn comparison, `livemathematicianbench.agent:SingleTurnAgent` removes that line before sending the original system and user messages. It writes the final response to `/logs/artifacts/answer.txt`. A separate Docker verifier reads the file without network access. It follows the upstream extraction order, beginning with the first boxed letter. The correct letter earns 1. A missing or incorrect answer earns 0.

## Generated Task Structure

For example, the source ID `2606.19742v1::alt1` becomes the following directory.

```text
lmb-2606-19742v1-alt1/
├── task.toml
├── instruction.md
├── environment/Dockerfile
├── solution/solve.sh
└── tests/
    ├── Dockerfile
    ├── grade.py
    └── test.sh
```

The source ID stays in `task.toml`. Harbor passes `GOLD_LETTER` from `[verifier].env` to the separate verifier when it runs. The agent container receives neither that variable nor the task manifest. The key remains visible to anyone who downloads the public dataset. The oracle writes the shuffled letter to the answer file.

## Run Evaluation / Harness

Once the June dataset is published, the registry command is `harbor run -d livemathematicianbench/livemathematicianbench -a oracle -n 4 --max-retries 0`. Until then, generate the tasks locally and run these commands from the adapter directory with Docker and the Harbor CLI.

```bash
harbor run -p datasets/livemathematicianbench -a oracle -n 4 --max-retries 0
harbor run -p datasets/livemathematicianbench-parity -a nop -n 2 --max-retries 0
```

The [packaged oracle run](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/packed-linear/oracle.json) earned 1 on all 116 tasks and [all eight blank controls](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/packed-linear/nop.json) earned 0. I used Harbor’s publisher to create local archives, extracted them with zero file timestamps and ran both jobs on the extracted tasks. [Reproduction steps](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/packed-linear/README.md) include the task digests.

For a paid single-turn run, set `LMB_API_KEY` in your shell. The profile requires OpenRouter and selects DeepInfra FP8 only, with no fallback. It requires support for the requested parameters, caps the prompt and completion prices at USD 0.20 and 0.60 per million tokens respectively and allows up to 65,536 output tokens. Omitting the profile uses the endpoint defaults.

```bash
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
export LMB_BASE_URL=https://openrouter.ai/api/v1
harbor run -p datasets/livemathematicianbench -a livemathematicianbench.agent:SingleTurnAgent \
  -m deepseek/deepseek-v4.1-flash-1214 --ak profile=deepinfra-fp8 -n 4 --max-retries 0
```

Run `harbor run -c run_livemathematicianbench.yaml` for the oracle. To change agents, replace the oracle entry with a commented example in the YAML file. Keep credentials on the host. The YAML key `extra_instructions` applies to every agent in a job. Use it only for the DSPy example. Remove it before switching back to `SingleTurnAgent` so the prompt matches the original.

The agent and verifier default to offline operation. The oracle, `SingleTurnAgent` and `dspy-rlm` work with the supplied image. In the initial offline installation checks, Codex and Claude Code could not download dependencies and Terminus 2 could not start `tmux`.

For [Codex setup and results](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/packed/codex/README.md), mount the pinned Codex 0.171.0 and ripgrep binaries read-only with `--mounts "$(cat mounts.json)"`. Use `--allow-agent-host openrouter.ai` for inference and disable web search. The linked scripts prepare the mounts and run the five sanity tasks with `openrouter/openai/gpt-5.4-mini`. All five produced valid rewards on the [runtime-key packages](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/packed/README.md) before the whitespace rule changed, with 2 correct and no errors or retries. The verifier stayed offline. This check is separate from parity.

For a [five-task check with Harbor's built-in DSPy agent](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/standard-agent/README.md), install Harbor with the `dspy` extra and Deno on the host. Set `OPENROUTER_API_KEY` there. The agent's Python interpreter and the container have different filesystems. Use the file tool to submit the answer.

```bash
harbor run -p datasets/livemathematicianbench-sanity -a dspy-rlm \
  -m openrouter/openai/gpt-4.1-mini --ak working_dir=/workspace \
  --extra-instruction 'Use the provided write_file tool to save /logs/artifacts/answer.txt in the task container before SUBMIT. Python open() writes to a different filesystem.' \
  -n 1 --max-retries 0
```

With this instruction the agent submitted all five files and earned two correct answers. Without it, the same model submitted no files. DeepSeek submitted four files without the extra instruction and had one parse error. These checks use the same offline tasks and separate verifier. They are excluded from the one-turn comparison.

## Usage: Create Task Directories

```bash
uv run --locked livemathematicianbench --output-dir datasets/livemathematicianbench
uv run --locked livemathematicianbench --split parity --output-dir datasets/livemathematicianbench-parity
uv run --locked livemathematicianbench --split sanity --output-dir datasets/livemathematicianbench-sanity
```

The default split is `202606`. To work offline, save the pinned input as `lm/hard-202606.json` and add `--data-dir lm`. Use `--task-ids` to select source IDs or task names within a split. Use separate directories for different splits.

## Comparison with Original Benchmark (Parity)

[Original benchmark](https://github.com/LinyangHe/LiveMathematicianBench) · [Native evaluation code](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/reproduction/proof/native.py) · [Adapter PR](https://github.com/harbor-index/adapters/pull/101) · [Dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/371) · [Parity PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/368) · [Experiment files](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/tree/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench)

Three paired runs used all 116 June questions. The [earlier eight-question pilot](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/pilot/README.md) used two questions per prompt-length quartile. The `--split parity` option reproduces that pilot selection. Use the default split for the full comparison. All 696 answers came from new calls.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| lmb-single-turn@0.2.0 | deepseek/deepseek-v4.1-flash-1214 | Accuracy (%) | 3 | 116/116 (100%) | 44.8276 ± 1.3168 | 43.3908 ± 1.0361 |

Native scores were 54/116, 49/116, 53/116. Harbor scores were 48/116, 52/116, 51/116. The run ranges overlap. The sample SEM uses three round accuracies per side on the same 116 questions. The paired mean squared difference in round accuracies was 0.00121383 on a 0 to 1 scale.

All 348 pairs had identical outgoing request hashes. Correctness differed on 67 pairs of independently generated answers. When given the same answer, [both graders](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/crossgrade.json) agreed on all 696 scores. The [measurement calls](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/measurements.csv) cost USD 1.724116.

To verify the published records without making model calls, run these commands in a fresh directory.

```bash
hf download TrickyRex/livemathematicianbench-parity-experiments \
  --repo-type dataset --revision d7c273ae58c5d6f5bface6775df12af2beb5cda7 \
  --include 'adapters/livemathematicianbench/*' --local-dir evidence
cd evidence/adapters/livemathematicianbench
python3 check_full.py
```

The [upstream fork](https://github.com/Robby955/LiveMathematicianBench/tree/48d546dbbc0bd4599e0d0449a0143a8201140e92/harbor-parity) contains the measured native runner and setup scripts. The reproduction scripts use the measured agent and verifier. To reproduce both sides from the same directory, set `LMB_API_KEY` on the host. The preparation step downloads the pinned inputs and checks the generated tasks. The last command makes paid calls.

```bash
(cd reproduction && bash prepare.sh)
bash reproduce.sh
```

## Notes & Caveats

- The [initial tasks](https://github.com/Robby955/harbor-datasets/tree/88a06a04b6dbe318ff943392ae908656dd504ee8/datasets/livemathematicianbench) put the key in `test.sh`. Docker could reuse a different task’s script after [archive timestamps were reset](https://github.com/harbor-framework/harbor/issues/3827). All verifier build inputs are now identical across tasks. [Replaying the saved submissions](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/packed-linear/replay/README.md) with the updated whitespace rule reproduced all 696 paired scores and the five scores from the [first Codex check](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/codex/README.md).
- Some shells and Python string literals interpret `\b` in `\boxed{A}` as a backspace. A backspace followed by `oxed{A}` scores zero under the upstream rules. In a shell, write the backslash literally with `printf '%s' '\boxed{A}' > /logs/artifacts/answer.txt`. In Python use a raw string such as `r"\boxed{A}"`.
- The comparison is independent. Confirmation of the June scope and agent settings is pending. The native runner loads seven functions from the pinned source and replaces the Azure setup. Both paths use OpenRouter with DeepInfra FP8 only, medium reasoning requested and a 65,536-token output limit. Upstream allows up to eight attempts on retryable errors with a 120-second timeout. Both paths used one attempt and a 600-second HTTP timeout.
- Docker ran out of networks when two Harbor batches overlapped. In round two, ten tasks needed a new container before inference and four needed verification of a saved answer. [Harbor regraded all 116 saved answers](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/harbor_parity/round2/provenance.json) and reproduced every existing score. Round three restarted before sending a Harbor request. No model response was resampled. Run the Harbor jobs sequentially.
- Three rate-limited calls during the [original sanity check](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/sanity/README.md) returned no answers. Only those requests were repeated.
- The published runs used `lmb-single-turn@0.2.0` at [`3c3fc27`](https://github.com/harbor-index/adapters/pull/101/commits/3c3fc27f073e81a195ae78d200717414bc672d75). All 696 recorded responses ended with `stop`. Version 0.2.1 keeps the same requests and excludes malformed provider replies, account failures and failed answer uploads from the mean. A completed empty answer, a refusal or a timeout still counts as a miss. The single attempt and time limit are part of the evaluation budget.
- The upstream fallback patterns can extract an unboxed letter. The last rule consumes whitespace without backtracking. Giving back a space cannot help match a period, a closing parenthesis or the end of the answer. The verifier rejects non-regular files, invalid UTF-8 and answers over 4 MiB.
- Membership follows the June data file, including `2607.00123v1::orig` and `2607.00181v1::orig`. The shared evidence repository was over its file limit, so the parity PR links to a verified public mirror.

## Installation / Prerequisites

Task generation requires Python 3.11 or later and uv. Docker is required to run the tasks. The comparison used Python 3.13.13, [Harbor `main` at `6b3b66f`](https://github.com/harbor-framework/harbor/commit/6b3b66fc9ee9fd28523931a008284630bd07d635) (reports version 0.28.0) and `openai==2.36.0`. The evidence download uses the Hugging Face CLI. For the standalone single-turn agent, set `LMB_BASE_URL` to an HTTPS endpoint and `LMB_API_KEY` on the host. The `deepinfra-fp8` profile supplies the routing and output limit for the full comparison.

## Troubleshooting

- If `SingleTurnAgent` reports an instruction error, remove `--extra-instruction`, `--extra-instruction-path` and their YAML equivalents. Harbor reports this setup error as `AgentAuthenticationError`, skips grading and excludes the trial from the score.
- A digest mismatch means the input bytes differ from the pinned release. Download that exact revision and check the local filename.
- If a destination contains another split, choose a fresh output directory. Regenerate an existing matching split with `--overwrite` only when those files can be replaced.
- An absent API key or invalid host setting stops the agent before grading. The [missing-key control](https://huggingface.co/datasets/TrickyRex/livemathematicianbench-parity-experiments/blob/d7c273ae58c5d6f5bface6775df12af2beb5cda7/adapters/livemathematicianbench/missing-key/result.json) has no verifier result.
- If a call fails, check the trial exception and the saved answer before interpreting a zero. The paired runner stops on incomplete results. Keep every scored response.

## Citation

```bibtex
@misc{he2026livemathematicianbenchlivebenchmarkresearchlevel,
      title={LiveMathematicianBench: A Live Benchmark for Research-Level Mathematical Reasoning with Proof Sketches},
      author={Linyang He and Qiyao Yu and Hanze Dong and Baohao Liao and Xinxing Xu and Micah Goldblum and Jiang Bian and Nima Mesgarani},
      year={2026},
      eprint={2604.01754},
      archivePrefix={arXiv},
      primaryClass={cs.CL},
      url={https://arxiv.org/abs/2604.01754},
}
```

## Authors & Contributions

Linyang He, Qiyao Yu, Hanze Dong, Baohao Liao, Xinxing Xu, Micah Goldblum, Jiang Bian and Nima Mesgarani created LiveMathematicianBench. The [source data](https://huggingface.co/datasets/hendrydong/livemath-v7-2603-2606) are distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Rob Sneiderman contributed the Harbor conversion, one-turn agent, verifier and comparison runs.
