## AutoRLBench → Harbor Adapter

## Overview

AutoRLBench tests whether an agent can find out why a reinforcement-learning post-training run went
wrong. Each task is a recorded run: source code, configuration, launch scripts, data processing, reward
code, logs and evaluation results. The agent reads this evidence and submits a written diagnosis.

- **Source**: [Thinking-Space/AutoRLBench](https://github.com/Thinking-Space/AutoRLBench), pinned at commit
  `82a315f7a595fd3e74697bfb0bd83d876ac84239`, Apache-2.0.
  [Website and leaderboard](https://thinking-space.github.io/AutoRLBench/).
- **Original size**: 30 public tasks. All 30 have an *issue* level (diagnose the run); 15 also have a
  *solution* level (repair the run, which is then trained again).
- **This adapter**: the issue level, 30 tasks. The solution level is not included (see Notes & Caveats).
- **Changes to the original**: neutral task names, no GPU, limits on CPU, memory, storage and agent time,
  the images' environment variables, and two edge cases in how a failed grading is reported (see Notes &
  Caveats). Instructions, workspaces, prepare scripts, reference data and grading code are the original's,
  unmodified.

## What is AutoRLBench?

AutoRLBench collects real training runs from verl, TRL, slime, miles, AReaL, SkyRL, BenchMARL and
Tianshou in which something is wrong. The failures come from six parts of the pipeline: algorithm,
configuration, data, environment, infrastructure and reward. The agent must decide whether the run is
healthy, name the components at fault and explain the mechanism.

The original grades a diagnosis with an LLM judge against a structured ground truth. The score is
`strict_pass`, 0 or 1. It is 1 when the verdict is correct, the required components and mechanisms of
every independent defect are found, and the answer endorses neither a contradicting claim nor an
unrelated root cause. Quality of evidence is reported but does not block a pass. The best published
issue-level result is 46.3% (GPT-6.3-Astra with Codex), measured on 54 issue tasks of which 30 are
public.

## Adapter Features

- **The original's own files.** The generator copies `instruction.md`, `workspace/`, the prepare scripts,
  `oracle.md`, `ground_truth.json` and the `issue_eval` grading package from a checkout at the pinned
  commit, byte for byte.
- **The original's prepare stage, at image build time.** The build runs the task's `prepare.sh`, which
  downloads the pinned models and datasets, and then the original's `runtime_inputs.py`. The prepare
  scripts describe the defect, so they are mounted for that build step only and are not in the image.
- **The original's isolation.** `agent_isolation.py` removes the image's own copies of the frameworks
  staged in `/workspace`, Git histories and package caches. A diff against a clean copy would show the
  defect.
- **Separate verifier.** Grading runs in its own container, which holds the ground truth and the judge
  key. Only `/logs/artifacts`, the folder of `agent_answer.md`, moves from the agent's container to the
  verifier's.
- **No network for the agent.** The agent phase has `network_mode = "no-network"`, as in the original.
- **Judge failures are not scores.** When the judge cannot be reached or returns invalid output, no
  reward is written and Harbor reports a verifier error. `harbor job regrade` then grades the saved
  answer without running the agent again.
- **Oracle.** `solution/solve.sh` submits the original's reference diagnosis, `oracle.md`. All 30 tasks
  reach reward 1.0 with the default judge (Harbor 0.27.0).

## Generated Task Structure

```
autorlbench/
├── issue-01/
│   ├── task.toml                  # separate verifier, agent phase without network
│   ├── instruction.md             # the original instruction
│   ├── environment/
│   │   ├── Dockerfile             # the original image, pinned by digest; prepare and isolation steps
│   │   ├── workspace/             # the recorded run, copied to /workspace
│   │   ├── prepare/               # the original prepare scripts, mounted at build time only
│   │   ├── isolation/             # the original runtime_inputs.py and agent_isolation.py
│   │   └── activate.sh            # the original activation hook (BASH_ENV)
│   ├── solution/
│   │   ├── oracle.md              # the original reference diagnosis
│   │   └── solve.sh
│   └── tests/
│       ├── Dockerfile             # verifier image: python:3.12-slim and this folder
│       ├── test.sh
│       ├── grade.py               # runs the original grader, writes reward.txt
│       ├── ground_truth.json
│       └── issue_eval/            # the original grading package, LICENSE, SOURCE
```

Task names are `autorlbench/issue-01` to `autorlbench/issue-30`. The original names, such as
`verl_taco_wrong_expected_output`, give the diagnosis away. Notes & Caveats has the full mapping.

`/logs/verifier/` holds `reward.txt`, `result.json` (score and metrics), `issue-details.json` (every
check with the judge's reasoning) and `issue-cache/` (the judge requests and replies).

## Run Evaluation / Harness

The judge needs an OpenAI-compatible chat-completions endpoint:

```bash
export OPENAI_API_KEY=...
export OPENAI_BASE_URL=...              # default https://api.openai.com/v1
export AUTORLBENCH_JUDGE_MODEL=...      # default gpt-5.6-terra, the original's judge
```

### Running with Datasets Registry

```bash
# Oracle
harbor run -d autorlbench/autorlbench

# An agent and model
harbor run -d autorlbench/autorlbench -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

```bash
# From the repository root, after generating the tasks into datasets/autorlbench
harbor run -c src/autorlbench/run_autorlbench.yaml
harbor run -c src/autorlbench/run_autorlbench.yaml -a <agent_name> -m "<model_name>"

# Or without the configuration file
harbor run -p datasets/autorlbench -a <agent_name> -m "<model_name>"
```

### Running Individual Trial

```bash
harbor trial start -p datasets/autorlbench/issue-03
harbor trial start -p datasets/autorlbench/issue-03 -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

```bash
cd src/autorlbench
uv sync
uv run autorlbench --output-dir ../../datasets/autorlbench
```

The first run clones the original repository at the pinned commit, without its website, into
`~/.cache/harbor-autorlbench/`. The 30 tasks take about 700 MB. Flags:

- `--output-dir` (required), `--limit`, `--overwrite`.
- `--task-ids`: task ids or original names, for example `issue-03 qwen3vl_geo3k`.
- `--upstream-dir`: an existing checkout of the original at the pinned commit (also
  `AUTORLBENCH_UPSTREAM_DIR`). A checkout at another commit, or with changed files, is rejected.
- `--hf-endpoint`: the Hugging Face endpoint the image builds download from, for a mirror.
- `--pip-index-url`: a package index for the prepare scripts, for a mirror. It sets the original's
  `AUTORLBENCH_PIP_INDEX_URL`.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| claude-code@2.1.330 | deepseek-flash (DeepSeek-V4.1-Flash, build 1214) | Accuracy, strict_pass (%) | 3 | 30 (100%) | 25.56 ± 4.01 | 15.56 ± 2.94 |

Accuracy is the share of tasks with `strict_pass` = 1, the original's official issue-level score. The run
ranges overlap:

| Run | Original | Harbor |
|---|---|---|
| 1 | 23.3% (7/30) | 20.0% (6/30) |
| 2 | 20.0% (6/30) | 10.0% (3/30) |
| 3 | 33.3% (10/30) | 16.7% (5/30) |

Harbor's mean is ten points lower. [The gap between the two sides](#the-gap-between-the-two-sides)
explains why we read this as sampling noise.

Nine attempts failed before the agent started, because the machine was overloaded, and were run again. No
answer had to be graded again.

All trials are in the [public mirror](https://huggingface.co/datasets/wannabeyourfriend-hf/autorlbench-parity-experiments/tree/f424b33b0d0021cc63ccec00e92ee3a0870014fd/adapters/autorlbench),
which is registered in [Hugging Face PR 411](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/411).

The original's harness runs Harbor-compatible agents (Codex, Claude Code and others) on the same images,
instructions and grader, so both sides use the same agent, model and limits:

```bash
# Original side, from a checkout at the pinned commit
python3 -m autorlbench harbor-evaluate tasks/* --evaluation-level issue \
  --judge-model gpt-5.6-terra --issue-votes 3 --output-root outputs/round-1 \
  --agent claude-code --agent-kwarg version=2.1.330 --agent-kwarg reasoning_effort=max \
  --model <model> --override-cpus 16 --override-memory-mb 65536

# Harbor side, from the root of this repository
harbor run -c src/autorlbench/run_autorlbench.yaml --job-name round-1 \
  -a claude-code --agent-kwarg version=2.1.330 --agent-kwarg reasoning_effort=max \
  --agent-kwarg disable_web_search=true -m <model> --agent-timeout-multiplier 6
```

The original side runs from a [fork of the pinned commit](https://github.com/wannabeyourfriend/AutoRLBench/tree/harbor-parity),
because the original does not start all 30 tasks as published. The fork leaves the prompts, the judge and the
grading unchanged; its five commits and `AUTORLBENCH_PARITY_*` settings are described in
[the adapter PR](https://github.com/harbor-index/adapters/pull/143). The tasks are in
[the dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/421).

The same rules apply to both sides:

- **Rounds.** Every round has its own output folder and is collected on its own, because the original's
  `collect-results.py` reports only the newest result per task and model in a folder.
- **Time.** The original has no agent time limit and does not count a trial that ended with an exception.
  Harbor keeps the score of a timed-out trial that left an answer. The multiplier raises the limit here to
  24 hours, and a trial that still ends with an exception is run again on either side, whatever its score.
- **Failed gradings.** They are graded again from the saved answer, here with `harbor job regrade` and in
  the original with `python3 -m autorlbench.issue_eval`. The agent does not run again.
- **Missing and unreadable answers.** They count as 0 in the pass rate and in `tiered_score`. The original
  reports an unreadable answer as `unavailable`; it is counted as 0 there too.

### The gap between the two sides

The agent passes 23 of 90 trials on the original side and 14 of 90 on Harbor. We looked for a cause in
the adapter and found none, and the gap is in line with how much this agent varies from one run to the
next.

Both sides start from the same place. The prompts, tools, model, Claude Code version, CPU and memory
limits and judge are the same, and for every task the agent's first request has the same number of tokens
in all six runs. The one known difference is the environment variables described under Notes & Caveats.
They can matter in six tasks, and each side passes 2 of 18 trials on those.

After that first request, the agent's own sampling takes over. Within the original's three runs alone, 13
of the 30 tasks pass in one run and fail in another. The bar for a pass makes this worse: an answer has
to name every cause and mechanism and must not add an unrelated one, so a single extra guess fails an
otherwise correct diagnosis. That alone decided 17 trials on the original side and 19 on Harbor. The
verdict and the faulty components named do not depend on that bar, and there the two sides are level: the
verdict is right in 80 of 90 trials on each side, and entity recall is 0.59 on the original and 0.58 on
Harbor.

The original also records `tiered_score`, which gives partial credit. We had planned it as a second
parity metric, but the original uses it only as a diagnostic, so parity is judged on accuracy. Its run
ranges do not overlap, though the distance between them is less than 0.01:

| Metric | Original runs | Original (mean ± SEM) | Harbor runs | Harbor (mean ± SEM) |
|---|---|---|---|---|
| `tiered_score` (0 to 1) | 0.459, 0.455, 0.439 | 0.451 ± 0.006 | 0.404, 0.378, 0.432 | 0.405 ± 0.016 |

Task by task, `tiered_score` moves by 0.23 on average between two runs of the same side and by 0.22
between a run of each side. Switching sides therefore changes a task's score no more than running the
same side again.

With results this variable, three runs of 30 tasks leave room for a gap of this size. If each task's six
results are shuffled between the two sides at random, the accuracy gap comes out at least as large in
about 6% of the shuffles, and the `tiered_score` gap in about 23%. The split between tasks is uneven,
with seven tasks that pass only on the original side and one that passes only on Harbor. None of the
seven passes in all three original runs, though, and Harbor's answers earn partial credit on six of them.
Three runs per side cannot exclude a small real difference, but nothing we found points to one in the
adapter.

## Notes & Caveats

- **Issue level only.** At the solution level the harness trains the repaired run again. By the limits
  the tasks declare, one pass over the 15 tasks takes up to about 264 GPU-hours, and five tasks need 4 to
  8 GPUs.
- **The original can also run through Harbor.** Its `harbor-evaluate` command builds a temporary Harbor
  task from the repository for each run and prepares it on the host. It publishes no Harbor tasks. This
  adapter produces static, self-contained tasks that need nothing from the original repository.
- **Task names.**

  | Task | Original name | Type | Solution level in the original |
  |------|---------------|------|:---:|
  | issue-01 | areal_gsm8k_greedy_collapse | algorithm | |
  | issue-02 | benchmarl_masac_discrete_shared_critic | algorithm | |
  | issue-03 | miles_judge_thinking_strip_failure | reward | |
  | issue-04 | qat_math_reward_plateau | algorithm | yes |
  | issue-05 | qwen35_hybrid_replay_geometry | infrastructure | |
  | issue-06 | qwen3vl_geo3k | infrastructure | yes |
  | issue-07 | skyrl_sql_actor_objective | algorithm | |
  | issue-08 | slime_retool_length_reward_bonus | reward | yes |
  | issue-09 | slime_review_turn_drops_think | environment | |
  | issue-10 | tianshou_ppo_shmem_dict_obs_alias | environment | |
  | issue-11 | trl_granite_gsm8k_grpo | algorithm | |
  | issue-12 | trl_grpo_checkpoint_temp_override | configuration | yes |
  | issue-13 | trl_grpo_countdown_objective_normalization | algorithm | yes |
  | issue-14 | trl_grpo_shuffle_length_norm_tooluse | algorithm | yes |
  | issue-15 | trl_grpo_tool_reward_mask_logprob | reward | yes |
  | issue-16 | verl_agent_loop_response_position_restart | infrastructure | yes |
  | issue-17 | verl_chunked_logprob_backward | infrastructure | yes |
  | issue-18 | verl_fsdp_bf16_master_weights | infrastructure | yes |
  | issue-19 | verl_fsdp_bucketed_weight_sync | infrastructure | yes |
  | issue-20 | verl_fsdp_microbatch_grad_reset | infrastructure | |
  | issue-21 | verl_grpo_catalog_lookup | algorithm | yes |
  | issue-22 | verl_grpo_group_std_kl_in_reward | configuration | |
  | issue-23 | verl_grpo_grouped_whiten_order | algorithm | yes |
  | issue-24 | verl_inventory_agent_compound | reward | |
  | issue-25 | verl_medical_qa_policy_training | algorithm | yes |
  | issue-26 | verl_old_log_prob_from_reference | algorithm | |
  | issue-27 | verl_policy_loss_padded_mask_only | algorithm | |
  | issue-28 | verl_quantized_rollout_drift_collapse | configuration | |
  | issue-29 | verl_taco_wrong_expected_output | data | yes |
  | issue-30 | verl_vllm011_fp8_kv_scale_sleep | configuration | |

- **All 30 runs are unhealthy.** The original's public tasks have no healthy control run. The verdict
  alone earns nothing: a pass also needs the components and the mechanism.
- **No GPU.** The original reserves the task's GPUs for the agent container at the issue level too. The
  instructions forbid training, and in the 60 issue-level transcripts the original publishes (GPT-6.3-Astra
  and Claude-Opus-5.5, one per task) no agent had a working CUDA device. The tasks here reserve none.
- **Resource limits.** A task gets 16 CPUs, 64 GB of memory and 100 GB of storage, and the agent has 4
  hours. The original sets none of these. `--override-cpus`, `--override-memory-mb`,
  `--override-storage-mb` and `--agent-timeout-multiplier` change them for a run.
- **Environment variables of the images.** Before the agent starts, the original empties the variables its
  image sets, except the search paths and GPU selectors (`autorlbench/evaluation/image_environment.py`).
  Harbor keeps them, in the parity runs too. Most hold CUDA and NCCL package versions. Two can change what
  a shell command does: `PYTHONPATH=/workspace` stays set in issue-07, 21, 24, 28 and 30, and issue-01 finds
  the Python of `/opt/.venv` before `/usr/bin/python3`. The variables that the original itself sets for the
  agent are the same here.
- **Size.** The six base images are 12 to 27 GB compressed, and the models the prepare scripts put into the
  images add up to 29 GB each. The agents in the published transcripts load these models on the CPU, so
  they stay in the images. All builds together download about 150 GB of models and datasets; a BuildKit
  cache mount shares them between tasks.
- **Unpinned downloads.** The prepare scripts of nine tasks (issue-01, 06, 11, 12, 13, 14, 15, 25 and 27)
  download the current `main` revision of some repositories. This is the original's behaviour and is kept.
- **Unconverted checkpoint in issue-08.** Its prepare script converts the model for Megatron when a GPU is
  present and otherwise leaves this to the training script. Image builds have no GPU, so only the original
  checkpoint is there.
- **Judge.** Entity extraction and the evidence check are one request each and every mechanism check is
  decided by three votes, all at temperature 0. `AUTORLBENCH_ISSUE_VOTES` changes the number of votes.
  Scores are comparable only between runs with the same judge model.
- **Failed gradings.** The original writes score 0 with status `unavailable` both when the judge fails and
  when the answer cannot be read. Here a judge failure is a verifier error without a reward. An answer that
  is a symlink, not a regular file, not UTF-8 text or larger than 1 MiB is the agent's doing and scores 0,
  like a missing one, with `strict_pass` and `tiered_score` 0 in `result.json`. The original has no size
  limit; it shows the judge at most 42,000 characters of an answer.
- **Network.** With an installed agent, Harbor keeps the agent's model endpoint open during the agent
  phase and the agent's shell can reach it. Give the agent a key that serves only the model under test, and
  an endpoint without hosted web search, because the reference answers are public on GitHub.
  `disable_web_search=true` only removes the agent's own tool. The original's API relay,
  `autorlbench/runtimes/api_relay.py`, rejects hosted tools and can stand in front of an endpoint that has
  them.
- **Verifier network.** The verifier has `network_mode = "public"`, because it calls the judge at
  `OPENAI_BASE_URL`, which can be any host. It starts after the agent phase, in its own container.

## Installation / Prerequisites

- Docker with BuildKit, and Harbor 0.27.0 or newer (`uv tool install harbor`).
- 16 CPUs and 64 GB of memory for each task that runs at the same time. Docker does not start a task that
  asks for more CPUs than the machine has; lower the limits with `--override-cpus` and
  `--override-memory-mb`.
- `uv sync` in `src/autorlbench`. The generator uses only the Python standard library.
- `git` and access to GitHub for the first generation, or `--upstream-dir`.
- For the image builds: access to Docker Hub, `ghcr.io`, Hugging Face, PyPI, GitHub and `sqlite.org`.
- An OpenAI-compatible chat-completions endpoint for the judge, for every agent including the oracle.

## Troubleshooting

- **"… is at <commit>, expected the pinned commit" or "… differs from the pinned commit"**: the
  checkout given by `--upstream-dir` or `AUTORLBENCH_UPSTREAM_DIR` is not the pinned revision. Remove
  the option to let the adapter clone its own copy.
- **A trial ends with a verifier error and no reward**: the judge failed. `verifier/result.json` has the
  reason. Once the judge works, `harbor job regrade jobs/<job-name> -p datasets/autorlbench` grades the
  saved answers of the whole job into a new job, without running the agent again. `--max-retries` does not
  help: Harbor does not retry a missing reward.
- **"range of CPUs is from 0.01 to …"**: the machine has fewer CPUs than the task's limit. Add
  `--override-cpus <n>`.
- **The image build stops in `prepare.sh`**: a download failed. Finished downloads stay in the build
  cache, so start the build again. For mirrors, generate the tasks with `--hf-endpoint` and
  `--pip-index-url`.
- **The trial is rejected for its network policy**: the environment cannot switch network access between
  phases. Docker needs nftables support in the host kernel; see Harbor's network-policy documentation
  for the other providers.

## Citation

```bibtex
@misc{autorlbench2026,
  title        = {AutoRLBench},
  author       = {{AutoRLBench contributors}},
  year         = {2026},
  howpublished = {\url{https://github.com/Thinking-Space/AutoRLBench}}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Zixuan Wang](https://github.com/wannabeyourfriend).

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines
