# StableToolBench

## Overview

This adapter generates five tool-use tasks from the official `G1_instruction` split. An agent calls MirrorAPI-Cache and submits its answer with `Finish`. StableToolEval grades the resulting transcript using Solvable Pass Rate (SoPR). Formal parity is pending.

| Query ID | Request | Tool |
|---|---|---|
| 608 | Find details and clips for a streaming channel | Kick.com API |
| 1073 | Find sites and keywords for birthday-party ideas | Keyword Analysis |
| 23982 | Find anime jokes by series and keyword, and browse the collection | Anime Jokes |
| 66018 | Look up movie listings and sessions for a particular film | Movie Showtimes |
| 79620 | Find Dallas airports and look up DFW by code | Airports Finder |

## What is StableToolBench?

StableToolBench pairs natural-language requests with tool definitions and an API simulator. Its solvable-query dataset contains 765 queries in six splits. The five queries in this adapter belong to the 163-query `G1_instruction` split. [Upstream repository](https://github.com/THUNLP-MT/StableToolBench/tree/aa4ed9f4737ad98bd706663f01d63623c3427812)

## Adapter Features

- Each trial has its own Compose service named `broker`. It runs the original tool environment with the task's published tool schemas, the native 1,024-character observation budget, error codes and `Finish` handling.
- A CLI agent can use `stb-tool list` and `stb-tool call NAME JSON_ARGUMENTS`. The broker accepts function calls, records observations it obtains from the simulator, and closes the trace on a terminal action.
- The separate verifier receives `/stb-trace/answer.json` from that broker. It runs the upstream converter and `eval_pass_rate.py` with three evaluations. Each label contributes 1 (Solved), 0.5 (Unsure), or 0 (Unsolved). The per-task reward is their arithmetic mean. Infrastructure errors leave the score pending.
- The reference solution replays the tool names and arguments from a published CoT@1 trajectory. It builds the final answer from the observations returned in the current trial. The original tool environment truncates long observations to the first 1,024 characters and appends `...`.

## Generated Task Structure

```text
g1-instruction-1073/
  task.toml
  instruction.md
  environment/{Dockerfile,client.py,docker-compose.yaml,broker/}
  solution/{solve.sh,oracle.py,calls.json}
  tests/{Dockerfile,test.sh,grade.py,query.json,tooleval/}
```

The agent container contains the CLI and joins an internal, isolated Compose network with the broker. The broker has a separate simulator network and receives the simulator address in its own environment. Task labels, archived tool responses, reference solutions and Judge credentials are absent from the agent image. After the agent stops, Harbor runs a collection command in the broker to export its trajectory. The Judge key goes to the separate verifier. [Docker isolated bridge mode](https://docs.docker.com/engine/network/port-publishing/#gateway-modes)

## Run Evaluation / Harness

For local Docker, use Engine 28 or later and export `STB_MIRROR_URL` in the Harbor launcher's shell. Use the full private `/virtual` URL reachable from the broker container. Compose passes that address to the broker. The simulator must load the tool definitions used to generate the tasks. Set `STABLETOOLBENCH_JUDGE_MODEL`, `STABLETOOLBENCH_JUDGE_BASE_URL` and `STABLETOOLBENCH_JUDGE_API_KEY` in the runner environment. Use the approved exact Judge model ID. It must accept the original function-calling request. The verifier creates a temporary key pool for the upstream client.

```sh
harbor run -e docker -p datasets/stabletoolbench -a nop -n 1
harbor run -e docker -p datasets/stabletoolbench -a oracle -n 1
```

On Daytona, use the adapter's private relay to connect each broker to the simulator on the controller. The host-side paired driver reaches the model from the controller. A standard in-container CLI will need a scoped inference route and its dependencies staged before the planned live run. Verify private broker connectivity and agent network isolation on the selected backend before collecting live results. [Private Daytona relay](RELAY.md)

**At revision `b9f7bf3`, all five oracle tasks scored 1.0 on Daytona.** The Judge (`gpt-4.1-2025-04-14`) gave three Solved votes on each task. All five no-action controls scored 0.0. For queries 608 and 1073, we verified that the generated files, executable permissions and both Harbor task hashes matched the previously graded tasks, then reused those results. Queries 23982, 66018 and 79620 ran with the same simulator and Judge settings. The current revision awaits a fresh oracle and no-action run and a standard CLI trajectory. [Terminal screenshot](evidence/oracle.png) · [Per-query results and checksums](evidence/oracle.json)

## Usage: Create Task Directories

```sh
cd src/stabletoolbench
uv sync --locked
uv run stabletoolbench --output-dir datasets/stabletoolbench
uv run stabletoolbench --output-dir datasets/single --task-ids 1073
```

The first generator command produces all five tasks using public inputs. It fetches the pinned StableToolBench code and queries, the five tool definitions, and the official baseline ZIP (about 38 MB). It verifies the tool documents and reference traces before writing the task directories. To reuse local copies, provide any of the following.

| Option | Environment variable | Local input |
|---|---|---|
| `--upstream-dir` | `STB_UPSTREAM_DIR` | Git checkout containing the pinned StableToolBench commit |
| `--toolenv-dir` | `STB_TOOLENV_DIR` | ToolBench tool directory containing the `Data`, `Entertainment` and `Travel` subdirectories |
| `--baseline-archive` | `STB_BASELINE_ARCHIVE` | Official `data_baselines.zip`, required for 23982, 66018 and 79620 |

`--task-ids` selects individual query IDs or task directory names. `--limit` takes the first N in the selected order and `--overwrite` regenerates existing tasks.

## Comparison with Original Benchmark (Parity)

Formal parity is pending team confirmation. The proposed comparison uses SoPR alone. SoWR and FAC are outside the current evaluation scope.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|---|---|---|---:|---|---|---|
| Pending team confirmation | Pending | SoPR | 0 | 5 proposed | — | — |

The proposed evaluated model is **DeepSeek V4.1 Flash**, with **`gpt-4.1-2025-04-14`** as the Judge. Freeze the exact model ID available through the team's provider before running. The proposal still covers the same five tasks: one sanity run per side, then three full runs per side, plus a separate Codex CLI check. The estimated budget is **$10**, using the existing MirrorAPI service. Codex's exact version/model remains to be confirmed.

Both entry points now execute the unchanged `single_chain`, tree and prompt definitions read from upstream commit `aa4ed9f`. The original entry point calls its native `rapidapi_wrapper`; the Harbor custom agent sends each complete assistant turn through `stb-tool turn`. The trusted broker executes and records the calls and observations. The same small OpenAI-compatible client is used on both sides because upstream `ChatGPTFunction` rejects model names not starting with `gpt`. Its explicit proposed settings are temperature 0, 1,024 output tokens, zero frequency/presence penalties, thinking disabled and no automatic retries. Verify provider support for these settings before the paid sanity check. The prompts, function schemas and 1,024-character observation truncation are unchanged.

**The depth limit counts upstream chain nodes.** The root has depth 0; non-null assistant content (including an empty string) adds one Thought node; each tool call adds Action and Action Input nodes. All calls in a returned batch execute before the depth check. A nonterminal node at depth >=50 is pruned; a terminal node can finish beyond that threshold. The driver delegates those decisions to pinned upstream code. Ordinary CLI calls still close immediately after `Finish`; a paired-driver turn completes its current batch first. Its collected transcript also matches upstream's last training prefix, including its omission of final-batch tool replies.

Each trial writes `run.json` with the algorithm revision and hash, effective settings, final depth, stop reason, model requests and tool-call counts. `*_CoT@1.json` preserves the native trajectory, and `answer.json` wraps it for the generated grader. Both sides use an 870-second controller deadline, 60-second model request timeout and 110-second simulator I/O timeout. Harbor's 900-second agent watchdog allows time for controller cleanup. The broker snapshot has a five-second collection timeout.

Invalid tool inputs receive an error observation and remain part of the scored attempt. The controller records provider failures, confirmed simulator transport failures and incomplete batches as infrastructure failures on both sides. The Harbor verifier gets this status from the trusted broker service. When a batch is interrupted, `tool_calls` is null and `counts_complete` is false. The requested call count remains available.

### Offline checks

These checks use scripted model messages and in-process fake tools, the actual pinned algorithm, and the actual upstream answer converter. They make no inference calls and do not start containers. Keep a local upstream Git checkout containing the pinned commit.

```sh
uv sync --python 3.11 --extra parity --group test
STB_UPSTREAM_DIR=/path/to/StableToolBench \
  uv run --locked --extra parity --group test python -m unittest discover -s tests -v
```

The boundary checks include exact depth 50, Thought/tool depth 51, batches crossing the limit, `Finish` at/beyond the limit and before another tool, give-up ordering, invalid batches, and transport failure. They compare converted broker and direct-upstream answers. The optional Harbor seam test is skipped unless Harbor is installed. Model parity and new oracle runs remain pending.

### Execution entry points (after protocol confirmation)

Use one Python environment containing both Harbor and this adapter for the custom agent. Harbor 0.26.0 requires Python 3.12; task generation and the standalone offline checks still support Python 3.11. For example, from this adapter directory:

```sh
uv venv --python 3.12 .parity-venv
uv pip install --python .parity-venv/bin/python \
  'harbor==0.26.0' 'supabase>=2,<3' -e '.[parity]'
STB_UPSTREAM_DIR=/path/to/StableToolBench \
  .parity-venv/bin/python -m unittest discover -s tests -p test_parity_agent.py -v
```

The Supabase bound avoids an incompatible 3.0 prerelease in the Harbor CLI dependency chain. Record the resolved environment before formal runs. Set `STB_UPSTREAM_DIR`, `STB_AGENT_MODEL`, `STB_AGENT_BASE_URL`, `STB_AGENT_KEY`, `STB_MIRROR_URL` and the three Judge variables described above. The model key stays on the controller. Both sides must reach the same fixed simulator/weights/tool definitions. Regenerate task directories to include the new broker turn endpoint before using this driver.

One original-side trial and one Harbor-side trial can then be launched as follows (these commands **call the configured models**):

```sh
.parity-venv/bin/stabletoolbench-parity \
  --upstream-dir "$STB_UPSTREAM_DIR" \
  --task-dir datasets/stabletoolbench/g1-instruction-608 \
  --output-dir runs/sanity/original/608
.parity-venv/bin/harbor run -e docker \
  -p datasets/stabletoolbench/g1-instruction-608 \
  -a stabletoolbench.parity_agent:StableToolBenchParityAgent \
  -m "$STB_AGENT_MODEL" -k 1 -n 1
```

Harbor runs its existing separate verifier automatically. For original-side grading, use a verifier environment with the dependencies pinned in `task-template/tests/Dockerfile`, and run the **same generated `grade.py`**:

```sh
"$STB_EVAL_PYTHON" datasets/stabletoolbench/g1-instruction-608/tests/grade.py \
  --trace runs/sanity/original/608/answer.json \
  --results runs/sanity/original/608/judge
```

That grader invokes the pinned converter and `eval_pass_rate.py` with three votes and the same Judge settings and SoPR mapping. The parent run directory and `run.json.side` identify the environment. Repeat each phase over IDs `608 1073 23982 66018 79620`, finishing both sides of sanity, then both sides of full run 1, then runs 2 and 3.

Keep a controller-owned JSON attempt plan with one entry for each planned run, side and query. Each entry has `run`, `side` (`original` or `harbor`), `query_id`, `record` (host `run.json`), and `details` (verifier `details.json`). Enter the file paths relative to that plan. Keep the full list of planned attempts, including attempts with missing output files. The report matches each verifier score to its controller attempt ID.

```sh
.parity-venv/bin/python -m stabletoolbench.accounting \
  --plan runs/attempts.json --output runs/accounting.json
```

The accounting report lists planned, attempted and scored counts for each side and run. It publishes a mean after all five attempts for that side and run have matching controller settings and valid scores. Resolve incomplete attempts before reporting parity. Live provider compatibility, container verification and formal parity remain pending.

## Notes & Caveats

The initial registry proposal covers these five fixed `G1_instruction` queries. We retained two queries evaluated during development (608 and 1073) and fixed three additional IDs before their Harbor oracle runs. Each has a published CoT@1 tool-call sequence ending in `Finish` and matching tool definitions, which provide a reproducible starting point for a live oracle. The actions for 608 and 1073 come from the repository's `data_example/answer/virtual_chatgpt_cot` sample. Those for 23982, 66018 and 79620 come from `data_baselines/chatgpt_cot/G1_instruction` in the official baseline archive. The source manifest records the exact paths and SHA-256 digests. [Five-task source manifest](src/stabletoolbench/sources.json)

This purposive sample covers five of the 163 queries in the split. Moving one query's SoPR from 0 to 1 moves the five-query mean by 20 percentage points, so report per-query results alongside the run means. The upstream guide uses `gpt-4-turbo-preview` for standard judging and lists `gpt-4o` in its MirrorAPI-Cache results. Our proposed `gpt-4.1-2025-04-14` Judge supports a paired comparison within this five-query scope. [Upstream evaluation guide and results](https://github.com/THUNLP-MT/StableToolBench/blob/aa4ed9f4737ad98bd706663f01d63623c3427812/README.md)

| Input | Fixed public revision |
|---|---|
| StableToolBench code, queries and sample traces | [`aa4ed9f4737ad98bd706663f01d63623c3427812`](https://github.com/THUNLP-MT/StableToolBench/tree/aa4ed9f4737ad98bd706663f01d63623c3427812) |
| StableToolBench baseline archive | [`ea70398f955e7b58f8807187936818e794ce5140`](https://huggingface.co/datasets/stabletoolbench/baselines/tree/ea70398f955e7b58f8807187936818e794ce5140) |
| ToolBench test tool definitions | [`0c25df5e6937aae854c2cc1bb203297600afce8b`](https://huggingface.co/datasets/Adorg/ToolBench/tree/0c25df5e6937aae854c2cc1bb203297600afce8b/toolenv/tools) |
| MirrorAPI-Cache weights | [`df8f586d0f8d17bcbbaee11f1e8f9dd178a28c68`](https://huggingface.co/stabletoolbench/MirrorAPI-Cache/tree/df8f586d0f8d17bcbbaee11f1e8f9dd178a28c68) |

StableToolBench source and the published baseline archive use Apache-2.0. The pinned MirrorAPI-Cache model card declares MIT. [Source license](https://github.com/THUNLP-MT/StableToolBench/blob/aa4ed9f4737ad98bd706663f01d63623c3427812/LICENSE) · [Baseline license](https://huggingface.co/datasets/stabletoolbench/baselines/blob/ea70398f955e7b58f8807187936818e794ce5140/README.md) · [Model card](https://huggingface.co/stabletoolbench/MirrorAPI-Cache/blob/df8f586d0f8d17bcbbaee11f1e8f9dd178a28c68/README.md)

The WIP reports SoPR for these five queries. A no-action control receives zero under the upstream missing-`Finish` rule and requires no model call. A missing trusted trace is an infrastructure error.

## Installation / Prerequisites

Python 3.11+, uv, Git, Harbor 0.26.0 and a Compose-capable environment are required for this workflow. The tool and Judge services must be reachable from their respective containers. The benchmark was developed against MirrorAPI-Cache revision `df8f586d0f8d17bcbbaee11f1e8f9dd178a28c68`. [MirrorAPI-Cache](https://huggingface.co/stabletoolbench/MirrorAPI-Cache/tree/df8f586d0f8d17bcbbaee11f1e8f9dd178a28c68)

## Troubleshooting

If the API response indicates a missing tool, verify that the simulator has the same five tool definitions as the generated tasks. Check broker reachability independently of the model’s OpenAI-compatible inference endpoint. A finished trial without all three Judge settings stops before the Judge call. Each scored trial writes the three native labels, converted execution graph and reward to the verifier logs.

## Citation

Zhicheng Guo, Sijie Cheng, Hao Wang, Shihao Liang, Yujia Qin, Peng Li, Zhiyuan Liu, Maosong Sun and Yang Liu. *StableToolBench: Towards Stable Large-Scale Benchmarking on Tool Learning of Large Language Models* (2024). [Paper](https://arxiv.org/abs/2403.07714)

```bibtex
@misc{guo2024stabletoolbench,
  title = {StableToolBench: Towards Stable Large-Scale Benchmarking on Tool Learning of Large Language Models},
  author = {Guo, Zhicheng and Cheng, Sijie and Wang, Hao and Liang, Shihao and Qin, Yujia and Li, Peng and Liu, Zhiyuan and Sun, Maosong and Liu, Yang},
  year = {2024},
  eprint = {2403.07714},
  archivePrefix = {arXiv}
}
```

## Authors & Contributions

StableToolBench was created by the benchmark authors listed above. Haoyue Bai is responsible for the Harbor adaptation.
