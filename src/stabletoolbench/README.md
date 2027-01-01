# StableToolBench

## Overview

This adapter generates five tool-use tasks from the official `G1_instruction` split. An agent calls MirrorAPI-Cache and submits its answer with `Finish`. StableToolEval grades the resulting transcript using Solvable Pass Rate (SoPR).

| Query ID | Request | Tool |
|---|---|---|
| 608 | Find details and clips for a streaming channel | Kick.com API |
| 1073 | Find sites and keywords for birthday-party ideas | Keyword Analysis |
| 23982 | Find anime jokes by series and keyword, and browse the collection | Anime Jokes |
| 79620 | Find Dallas airports and look up DFW by code | Airports Finder |
| 88193 | Retrieve nutrition data for a recipe with three specified quantities | Nutrition by API-Ninjas |

## What is StableToolBench?

StableToolBench pairs natural-language requests with tool definitions and an API simulator. Its solvable-query dataset contains 765 queries in six splits. The five queries in this adapter belong to the 163-query `G1_instruction` split. [Upstream repository](https://github.com/THUNLP-MT/StableToolBench/tree/aa4ed9f4737ad98bd706663f01d63623c3427812)

## Adapter Features

- Each trial has its own Compose service named `broker`. It runs the original tool environment with the task's published tool schemas, the native 1,024-character observation budget, error codes and `Finish` handling.
- A CLI agent can use `stb-tool list` and `stb-tool call NAME JSON_ARGUMENTS`. The broker records simulator observations and closes the trace on a terminal action. It accepts full assistant turns only when the paired controller has initialized the trial.
- The separate verifier receives `/stb-trace/answer.json` from that broker. It runs the upstream converter and `eval_pass_rate.py` with three evaluations. Each label contributes 1 (Solved), 0.5 (Unsure), or 0 (Unsolved). The per-task reward is their arithmetic mean. Infrastructure errors leave the score pending.
- The reference solution starts from a published CoT@1 trajectory. The clip lookup also requests the first page explicitly. If the combined recipe observation is cut short, the reference solution queries each ingredient with its original quantity. It builds the final answer from the observations returned in the current trial. The original tool environment truncates long observations to the first 1,024 characters and appends `...`.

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

On Daytona, use the adapter's private relay to connect each broker to the simulator on the controller. The host-side paired driver reaches the model from the controller. For the supplementary Codex check, [prepare separate task copies with the pinned CLI and run the controller relay](RELAY.md#supplementary-codex-cli). The standard agent network stays offline. Verify private broker connectivity and agent network isolation on the selected backend before collecting live results. [Private Daytona relay](RELAY.md)

On Daytona with Harbor 0.26.0 and `claude-sonnet-4-6`, all five release tasks received three Solved votes each. All five no-action controls scored 0 without a Judge call. These measurements combine four retained tasks and one separately executed supplement. The live reference, parity and CLI results below predate the broker changes for late calls and malformed inputs. The archived checksums identify the measured versions. [Terminal capture](evidence/oracle-release.png) · [Votes, controls and checksums](evidence/oracle-release.json)

## Usage: Create Task Directories

```sh
cd src/stabletoolbench
uv sync --locked
uv run stabletoolbench --output-dir datasets/stabletoolbench --split parity
uv run stabletoolbench --output-dir datasets/single --task-ids 1073
```

The first generator command produces all five tasks using public inputs. It fetches the pinned StableToolBench code and queries, the five tool definitions, and the official baseline ZIP (about 38 MB). It verifies the tool documents and reference traces before writing the task directories. To reuse local copies, provide any of the following.

| Option | Environment variable | Local input |
|---|---|---|
| `--upstream-dir` | `STB_UPSTREAM_DIR` | Git checkout containing the pinned StableToolBench commit |
| `--toolenv-dir` | `STB_TOOLENV_DIR` | ToolBench tool directory containing the `Data`, `Entertainment` and `Travel` subdirectories |
| `--baseline-archive` | `STB_BASELINE_ARCHIVE` | Official `data_baselines.zip`, required for 23982, 79620, 88193 and the optional 66018 |

`--split parity` selects the same five fixed queries as the default generator. `--task-ids` selects individual query IDs or task directory names. `--limit` takes the first N in the selected order and `--overwrite` regenerates existing tasks. Use a fresh output directory when changing scope. To reproduce the original set, omit `--split` and pass `--task-ids 608 1073 23982 66018 79620`.

## Comparison with Original Benchmark (Parity)

**Primary result.** The [original five-query plan](evidence/parity-original-plan.json) retains 66018, which scored zero in every run on both sides. The original runs scored 0.733333, 0.600000 and 0.600000. Harbor scored 0.666667, 0.733333 and 0.800000. These ranges overlap. The means below exclude sanity and CLI checks.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---:|---|---:|---:|
| `stabletoolbench-cot@aa4ed9f` | `deepseek-v4.1-flash` | SoPR | 3 | 5 original queries | 0.644444 ± 0.044444 | 0.733333 ± 0.038490 |
| `stabletoolbench-cot@aa4ed9f` | `deepseek-v4.1-flash` | SoPR | 3 | 5 release queries, retrospective | 0.844444 ± 0.044444 | 0.933333 ± 0.038490 |

**Query 608 accounts for the full gap.** Across three runs, the Judge returned 2 of 9 Solved votes on the original side and 6 of 9 on Harbor. Mean SoPR for 608 was 0.222222 and 0.666667, respectively. The other four original queries had equal scores across environments. The separate sanity check had 0 of 3 Solved votes upstream and 3 of 3 in Harbor. It is excluded from the means.

The [eight recorded traces and submitted answers](https://github.com/HaoyueBai98/harbor-datasets/tree/7fd9e315d5511e1fea2a15e6cb3ce322402aa937/adapters/stabletoolbench/traces) show that the original agent retried with an empty cursor in every trial. Harbor used an empty cursor only in run 2 and otherwise repeated `"0"`. Neither side received an itemized clip list. The votes split on three of the six formal answers. Both the tool paths and answers varied, so these results cannot isolate Judge variability. The upstream evaluator retained labels and discarded explanations. The public traces mask identifiers, URLs and dates.

**Release set.** After the reference solution failed on 66018, we measured 88193 in a separate paired batch. Substituting its scores adds 0.2 to each of the six run means. The four shared queries retain their original results, so these rows describe overlapping samples. The per-query table below covers the release set.

| Query | Original 1 | Original 2 | Original 3 | Harbor 1 | Harbor 2 | Harbor 3 |
|---|---:|---:|---:|---:|---:|---:|
| 608 | 0.6667 | 0.0000 | 0.0000 | 0.3333 | 0.6667 | 1.0000 |
| 1073 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| 23982 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| 79620 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| 88193 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| Mean | 0.933333 | 0.800000 | 0.800000 | 0.866667 | 0.933333 | 1.000000 |

[Original benchmark](https://github.com/THUNLP-MT/StableToolBench/tree/aa4ed9f4737ad98bd706663f01d63623c3427812) · [Parity implementation](https://github.com/HaoyueBai98/adapters/tree/e6eda565b3c05663a1de6be4df8e02ae15af72ea/src/stabletoolbench) · [Adapter PR](https://github.com/harbor-index/adapters/pull/31) · [Per-query scores and labels](evidence/parity.json) · [Original five-query plan and scores](evidence/parity-original-plan.json) · [Separately paired query 88193](evidence/parity-backfill.json) · [Dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/395) · [Hugging Face parity PR](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/24)

The [Hugging Face files](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/e93662d4cd2244e1604b2a8a4a20faa28c37099c/adapters/stabletoolbench) include the [original plan summaries](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/e93662d4cd2244e1604b2a8a4a20faa28c37099c/adapters/stabletoolbench/original_plan/results_collection), the [release summaries](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/e93662d4cd2244e1604b2a8a4a20faa28c37099c/adapters/stabletoolbench/results_collection), the query 608 traces and SHA-256 checksums.

The original five-query comparison produced mean SoPR ± sample SEM of 0.644444 ± 0.044444 upstream and 0.733333 ± 0.038490 in Harbor. The revised scores reflect the change in task composition.

Each environment requested `deepseek-v4.1-flash`. The endpoint returned `deepseek-v4-1-flash-261214` in a compatibility check. Both sides used the same `claude-sonnet-4-6` Judge because GPT-4.1 was unavailable on the project endpoint. The evaluator and three-vote scoring rule were unchanged. The Harbor runs used Daytona, with the pinned agent and broker base images fetched through a registry mirror.

The standard-agent check covers Harbor only and has no paired CLI run range. Codex CLI 0.118.0 with `gpt-5.4-mini` averaged **0.933333 SoPR** on the release tasks. It used 27 model responses in total, with a maximum of 12 per query and 2,048 output tokens per response. Reasoning effort was low and web search was disabled. [CLI results for both task sets](evidence/cli.json) · [Task 1073 commands, tool observations and submitted answer](evidence/cli-1073.json)

**Tested revisions.** The [original cohort](https://github.com/HaoyueBai98/adapters/tree/a820abdb4f04bfda91e9015a1cc95d185365c798/src/stabletoolbench) used `a820abd`. The supplement used `e6eda56`. The paired drivers, runtime, broker and verifier are byte-identical across these revisions and `6d202ef`. Reference solutions and the default task selection changed. The wrapper reports the upstream algorithm revision `aa4ed9f`. The provider exposed model aliases and the probe alone cannot establish a dated snapshot for each call.

Both drivers omit a null legacy `function_call` field before recording assistant turns because the upstream converter interprets its presence as a function call. Both entry points execute the unchanged `single_chain`, tree and prompt definitions read from upstream commit `aa4ed9f`. The original entry point calls its native `rapidapi_wrapper`; the Harbor custom agent sends each complete assistant turn through `stb-tool turn`. The trusted broker executes and records the calls and observations. The same small OpenAI-compatible client is used on both sides because upstream `ChatGPTFunction` rejects model names not starting with `gpt`. Its settings are temperature 0, 1,024 output tokens, zero frequency/presence penalties, thinking disabled and no automatic retries. The prompts, function schemas and 1,024-character observation truncation are unchanged.

**The depth limit counts upstream chain nodes.** The root has depth 0; non-null assistant content (including an empty string) adds one Thought node; each tool call adds Action and Action Input nodes. All calls in a returned batch execute before the depth check. A nonterminal node at depth >=50 is pruned; a terminal node can finish beyond that threshold. The driver delegates those decisions to pinned upstream code. Ordinary CLI calls still close immediately after `Finish`; a paired-driver turn completes its current batch first. Its collected transcript also matches upstream's last training prefix, including its omission of final-batch tool replies.

Each trial writes `run.json` with the algorithm revision and hash, effective settings, final depth, stop reason, model requests and tool-call counts. `*_CoT@1.json` preserves the native trajectory, and `answer.json` wraps it for the generated grader. Both sides use an 870-second controller deadline, 60-second model request timeout and 110-second simulator I/O timeout. Harbor's 900-second agent watchdog allows time for controller cleanup. The broker snapshot has a five-second collection timeout. The broker owns the trace files. Its `/tools` response includes the public query ID. The agent has no shared mount for them and can only reach the public tool endpoints. The collector reads the snapshot over broker loopback.

Invalid tool inputs, including malformed UTF-8 arguments, receive an error observation and remain part of the scored attempt. For CLI trials the collector grades completed calls up to the cutoff. An unfinished attempt scores zero. A late call cannot undo an accepted `Finish`, and the collector does not wait for an outstanding call. The controller records provider failures, confirmed simulator transport failures and incomplete batches as infrastructure failures on both sides. The Harbor verifier gets this status from the trusted broker service. When a batch is interrupted, `tool_calls` is null and `counts_complete` is false. The requested call count remains available.

### Offline checks

These checks use scripted model messages and in-process fake tools, the actual pinned algorithm, and the actual upstream answer converter. They make no inference calls and do not start containers. Keep a local upstream Git checkout containing the pinned commit.

```sh
uv sync --python 3.11 --extra parity --group test
STB_UPSTREAM_DIR=/path/to/StableToolBench \
  uv run --locked --extra parity --group test python -m unittest discover -s tests -v
```

The boundary checks include exact depth 50, Thought/tool depth 51, batches crossing the limit, `Finish` at/beyond the limit and before another tool, give-up ordering, invalid batches, and transport failure. They compare converted broker and direct-upstream answers. The handler tests check that only the loopback collector can read the snapshot. The grader test confirms that a transport failure removes both prior outputs and exits without a score. The optional Harbor seam test is skipped unless Harbor is installed.

### Execution entry points

Use one Python environment containing both Harbor and this adapter for the custom agent. Harbor 0.26.0 requires Python 3.12; task generation and the standalone offline checks still support Python 3.11. For example, from this adapter directory:

```sh
uv venv --python 3.12 .parity-venv
uv pip install --python .parity-venv/bin/python \
  'harbor==0.26.0' 'supabase>=2,<3' -e '.[parity]'
STB_UPSTREAM_DIR=/path/to/StableToolBench \
  .parity-venv/bin/python -m unittest discover -s tests -p test_parity_agent.py -v
```

The Supabase bound avoids an incompatible 3.0 prerelease in the Harbor CLI dependency chain. Record the resolved environment before running. Set `STB_UPSTREAM_DIR`, `STB_AGENT_MODEL`, `STB_AGENT_BASE_URL`, `STB_AGENT_KEY`, `STB_MIRROR_URL` and the three Judge variables described above. The model key stays on the controller. Both sides must reach the same fixed simulator/weights/tool definitions. Regenerate task directories to include the new broker turn endpoint before using this driver.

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

That grader invokes the pinned converter and `eval_pass_rate.py` with three votes and the same Judge settings and SoPR mapping. The parent run directory and `run.json.side` identify the environment. To reproduce the primary comparison, generate with `--task-ids 608 1073 23982 66018 79620`. Finish sanity on both sides before the first full pair and then run the second and third pairs. To reconstruct the release summary, repeat those phases for `--task-ids 88193` separately and join by side and run number.

Keep a controller-owned JSON attempt plan with one entry for each planned run, side and query. Each entry has `run`, `side` (`original` or `harbor`), `query_id`, `record` (host `run.json`), and `details` (verifier `details.json`). Enter the file paths relative to that plan. Keep the full list of planned attempts, including attempts with missing output files. The report matches each verifier score to its controller attempt ID.

```sh
.parity-venv/bin/python -m stabletoolbench.accounting \
  --plan runs/attempts.json --output runs/accounting.json
```

The accounting report lists planned, attempted and scored counts for each side and run. It publishes a mean after all five attempts for that side and run have matching controller settings and valid scores. Resolve incomplete attempts before reporting parity. A plan must use the same five IDs in both environments and every run. Historical and release sets are validated independently.

## Notes & Caveats

The adapter covers five of the 163 `G1_instruction` queries. Each contributes 20% of the mean. The results describe these requests only. The published CoT@1 actions for 608 and 1073 come from the upstream sample. The other traces come from the official baseline archive. [Source paths and hashes](src/stabletoolbench/sources.json)

**Initial selection.** Before the first paired run we chose the two upstream examples and three additional single-tool workflows by hand. The archived actions and matching tool definitions let us build references for different lookup patterns. Query 23982 combines series and keyword searches with a full-list request. Query 79620 pairs a city lookup (Dallas) with a code lookup (DFW). In the pinned ChatGPT CoT@1 archive, 104 of 163 queries have a tool call followed by a terminal `Finish` with a nonempty `give_answer` response. This checks trace structure only. We have not established how many of the remaining queries have working references.

**Scope change after the first comparison.** Query 66018 asks for all movie sessions. MirrorAPI-Cache returns a description of that endpoint, with sessions only for a single movie on a separate lookup. Both sides scored zero on this query in every paired run. The [initial oracle](evidence/oracle-votes.json) and [revised oracle](evidence/oracle-recheck.json) also scored zero with the parity Judge. An earlier [GPT-4.1 check](evidence/oracle.json) used a different Judge and task revision. The generator retains 66018 for explicit reproduction and excludes it from the registry set.

The supplement uses 88193, a read-only request with fixed quantities and a published CoT@1 trace. We checked eligible queries in ascending ID order after 66018, requiring a single tool, a parameterized lookup, fixed public inputs, matching definitions and usable observations from the simulator. We excluded requests dependent on live rankings, changing account information or unavailable results. The reference and no-action checks preceded separate paired runs of 88193. The four retained tasks keep their original scores. For the new five-task mean, each supplemental score is joined to the same side and run number.

The upstream guide uses `gpt-4-turbo-preview` for standard judging and lists `gpt-4o` in its MirrorAPI-Cache results. The different Judge and task scope limit direct comparisons with those results. [Upstream evaluation guide and results](https://github.com/THUNLP-MT/StableToolBench/blob/aa4ed9f4737ad98bd706663f01d63623c3427812/README.md)

| Input | Fixed public revision |
|---|---|
| StableToolBench code, queries and sample traces | [`aa4ed9f4737ad98bd706663f01d63623c3427812`](https://github.com/THUNLP-MT/StableToolBench/tree/aa4ed9f4737ad98bd706663f01d63623c3427812) |
| StableToolBench baseline archive | [`ea70398f955e7b58f8807187936818e794ce5140`](https://huggingface.co/datasets/stabletoolbench/baselines/tree/ea70398f955e7b58f8807187936818e794ce5140) |
| ToolBench test tool definitions | [`0c25df5e6937aae854c2cc1bb203297600afce8b`](https://huggingface.co/datasets/Adorg/ToolBench/tree/0c25df5e6937aae854c2cc1bb203297600afce8b/toolenv/tools) |
| MirrorAPI-Cache weights | [`df8f586d0f8d17bcbbaee11f1e8f9dd178a28c68`](https://huggingface.co/stabletoolbench/MirrorAPI-Cache/tree/df8f586d0f8d17bcbbaee11f1e8f9dd178a28c68) |

StableToolBench source and the published baseline archive use Apache-2.0. The pinned MirrorAPI-Cache model card declares MIT. [Source license](https://github.com/THUNLP-MT/StableToolBench/blob/aa4ed9f4737ad98bd706663f01d63623c3427812/LICENSE) · [Baseline license](https://huggingface.co/datasets/stabletoolbench/baselines/blob/ea70398f955e7b58f8807187936818e794ce5140/README.md) · [Model card](https://huggingface.co/stabletoolbench/MirrorAPI-Cache/blob/df8f586d0f8d17bcbbaee11f1e8f9dd178a28c68/README.md)

The adapter reports SoPR for these five queries. A no-action control receives zero under the upstream missing-`Finish` rule and requires no model call. A missing trusted trace or grader failure terminates verification with a nonzero exit and no valid reward. Keep these trials out of the means until the infrastructure error is resolved. Harbor 0.26.0 on Daytona exercised separate verification, broker artifact collection and the collection hook. The five passing references establish Judge acceptance on this subset only. The registry count stays at zero until the dataset is published.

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
