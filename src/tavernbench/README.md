# TavernBench → Harbor Adapter

## Overview

This adapter converts [TavernBench](https://github.com/MCG-NJU/AutoTavern/blob/main/docs/TAVERNBENCH.md) into Harbor tasks. TavernBench asks questions about Hearthstone Battlegrounds: which actions are legal, how a combat will end, where to place a minion, what to buy, how to play a turn. Every task is a self-contained prompt answered with one JSON object.

- **Source:** [`MCG-NJU/AutoTavern`](https://github.com/MCG-NJU/AutoTavern), `tavernbench/data/`, pinned to commit `fb61201a557ddd36a411cf44aac51ce4d9b606ce` (tag `v1.0.0`). The adapter checks the SHA-256 of every file it reads.
- **Paper:** Ma and Wang, [*Build, Don't Play: Self-Improving LLM Research Agents Develop a Hearthstone Battlegrounds AI That Rivals Top Players*](https://arxiv.org/abs/2610.33845).
- **License:** MIT for the tasks, labels and scoring code. The card names and card texts inside the prompts are game content of Blizzard Entertainment; see the upstream [NOTICE](https://github.com/MCG-NJU/AutoTavern/blob/main/NOTICE).
- **Adapted size:** 368 tasks, the `eval` split. This is the fixed set every system answers in the paper: 8 tasks from each of 37 scenarios, plus all tasks of the three play-out scenarios D4 (16), N1 (29) and N2 (27). `--split full` generates all 960 tasks of the benchmark; `eval` is a subset of it. `--split parity` generates the 30 tasks used for parity.
- **Metric:** accuracy, the share of tasks whose answer is correct under the task's scoring rule. Each task has a reward of 1 or 0.

The prompts are not changed. The adapter puts the benchmark's one-line system prompt in front of each prompt and adds one closing sentence that tells the agent to write the JSON object to `/app/answer.json`.

## What is TavernBench?

TavernBench is the benchmark released with AutoTavern. It has 960 tasks in 40 scenarios and eight categories (rules, economy, combat, positioning, ordering, targets, selection, strategy), all for patch 36.6.3. A prompt holds a summary of the game rules, the player's view of the current state, the rules text of every card in that view, a question and the answer format.

The labels come from TavernGym, the simulator released with the benchmark: rule tasks are labelled by executing the stated actions, and decision tasks by simulating hundreds or thousands of combats after each option. The paper reports the mean accuracy over the 30 play scenarios ("Play") and over the 10 rule-execution scenarios ("Rules").

Each label names one scoring rule:

| Scoring | An answer is correct when | Tasks (eval / full) |
|---|---|---|
| `exact` | it equals the label (strings case-insensitively) | 232 / 552 |
| `set` | it has the same elements as the label | 8 / 24 |
| `brier` | the most likely outcome matches and the Brier score is at most 0.1 | 16 / 48 |
| `numeric_rel` | the error is at most max(1, tol × label) | 8 / 24 |
| `numeric_abs` | the error is at most tol | 8 / 24 |
| `value_map`, `value_map_str`, `value_json` | the chosen option's simulated value is within tol of the best option's | 96 / 288 |

## Adapter Features

- Downloads the two JSONL files of the requested split at the pinned commit, verifies their SHA-256 and caches them. `--source-dir` reads a local AutoTavern checkout instead.
- Writes one Harbor task per benchmark item, in the benchmark's order. Task ids are the upstream ids in lower case (`R1-000` becomes `r1-000`).
- Keeps the label out of the agent's reach: it is stored in `tests/`, and grading runs in a separate verifier container built from the same image (`[verifier] environment_mode = "separate"`). Only `/app/answer.json` is carried from the agent's container to the verifier's (`artifacts`), so the label never enters the container the agent ran in.
- Limits the agent's network to its model's API. The labels and released model answers are public upstream, so the agent phase uses `[agent] network_mode = "allowlist"` with an empty list: Harbor adds the agent's inference host (for Claude Code, the host of `ANTHROPIC_BASE_URL`, else `api.anthropic.com`), and `--allow-agent-host` adds any other host an agent needs. Agent installation runs before the agent phase and keeps public network. With Docker, Harbor enforces the list with its egress-control sidecar; an environment that cannot enforce it rejects the trial instead of running it unrestricted.
- Verifies with the benchmark's own scoring rules. `tests/score.py` holds `parse` and `score_item` from `tavernbench/tavernbench/score.py` with the same behaviour.
- Records the graded score (0 to 1) and the parsed answer in `/logs/verifier/score.json` next to the reward.
- Keeps grader failures, and only those, out of the score. An answer that is missing, has no JSON object or makes the scoring fail scores 0, as upstream; so does an answer file over 64 KiB or an answer path that is not a regular file. The score record is written as strict ASCII JSON, so no answer text can keep it from being written or read; an answer holding a number that JSON cannot represent, such as `1e999` or `NaN`, is left out of the record, with the reason. When the grader itself fails (an unreadable or malformed label, or a score record that cannot be saved to disk), `score.py` exits with 2 and `test.sh` writes no reward, so Harbor records the trial as an error (`RewardFileNotFoundError`) and leaves it out of the mean.
- Includes an oracle that writes an answer built from the label. For the `value_*` rules it picks the option with the highest value.
- Has no dependencies outside the Python standard library, in the adapter and in the verifier. The task image is `python:3.13-slim` plus the packages command-line agents need for their own installation (curl, git, Node.js, npm, procps), so agent setup does not run `apt` in every trial.

## Generated Task Structure

```text
datasets/tavernbench/
├── r1-000/
│   ├── task.toml             # name, authors, scenario, category, scoring rule; separate verifier, agent network allowlist
│   ├── instruction.md        # system line + prompt + where to write the answer
│   ├── environment/
│   │   └── Dockerfile        # python:3.13-slim, working directory /app
│   ├── solution/
│   │   └── solve.sh          # writes the reference answer to /app/answer.json
│   └── tests/
│       ├── test.sh           # runs score.py and writes /logs/verifier/reward.txt (none if the grader fails)
│       ├── score.py          # the benchmark's scoring rules
│       └── label.json        # the task's label
├── r1-001/
└── ...
```

Every task is named `mcg-nju/tavernbench__<task id>` in `task.toml`. The `[metadata]` table records the upstream id, scenario, category and scoring rule, so results can be grouped the way the paper groups them.

## Run Evaluation / Harness

Once the dataset is published to the Harbor registry (planned name `mcg-nju/tavernbench`), run it with:

```bash
harbor run -d mcg-nju/tavernbench -a oracle
harbor run -d mcg-nju/tavernbench -a <agent_name> -m "<model_name>"
```

Until then, generate the tasks locally. Harbor is an external CLI; install it with `uv tool install harbor`. From the repository root:

```bash
cd src/tavernbench
uv run tavernbench --output-dir ../../datasets/tavernbench
cd ../..
```

Run the oracle (Docker must be running; no model credentials are needed):

```bash
harbor run -c src/tavernbench/run_tavernbench.yaml
# Equivalent:
harbor run -p datasets/tavernbench -a oracle
```

Run an agent, or a single task:

```bash
harbor run -p datasets/tavernbench -a <agent_name> -m "<model_name>"
harbor trial start -p datasets/tavernbench/r1-000 -a <agent_name> -m "<model_name>"
```

The mean reward of a job is the accuracy over its tasks. Each trial's `verifier/score.json` holds the graded score and the answer that was scored.

## Usage: Create Task Directories

```bash
cd src/tavernbench
uv run tavernbench --output-dir ../../datasets/tavernbench
```

Flags:

- `--output-dir` — directory to write the tasks to (default: `datasets/tavernbench` at the repository root)
- `--limit N` — generate only the first N tasks
- `--overwrite` — replace task directories that already exist (they are skipped otherwise)
- `--task-ids ...` — generate only these tasks; accepts upstream ids (`R1-000`), task ids (`r1-000`) and full task names
- `--split eval|full|parity` — `eval` (default) is the paper's 368-task evaluation set, `full` is all 960 tasks, `parity` is the 30-task subset of `eval` used for the parity experiments
- `--source-dir PATH` — root of a local AutoTavern checkout, used instead of downloading
- `--cache-dir PATH` — where downloaded source files are kept (default: `~/.cache/harbor-adapters/tavernbench`)

A small subset for a smoke test:

```bash
uv run tavernbench --output-dir ../../datasets/tavernbench-smoke --limit 5
```

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| claude-code@2.1.330 | deepseek-v4.1-flash | accuracy (%) | 3 | 30 (8.2% of the 368 `eval` tasks) | 68.89 ± 4.84 | 64.44 ± 1.11 |

Per run: original 60.00, 76.67 and 70.00; Harbor 66.67, 63.33 and 63.33. The ranges, 60.00 to 76.67 and 63.33 to 66.67, overlap. Per task over the three runs, 5 tasks did better on Harbor, 7 on the original side and 18 equally well (sign test p = 0.77). One task, E3-000, was right in all three runs on the original side and wrong in all three on Harbor, where all three agents hit the 600 s limit before writing an answer; in the pilot it was right on both sides. Results, logs and a summary: [`parity-results`](https://github.com/mingyin1/adapters/tree/parity-results/runs/parity-isolated) on the adapter author's fork.

**Isolation, both sides.** While the agent ran, it could reach only the model API. On Harbor this is the tasks' `[agent]` allowlist, enforced by Harbor's Docker egress-control sidecar. On the original side, `run_agent.py` starts each container behind the same sidecar, built from Harbor's own build context, with the same host (`app.ppapi.ai`). Before its agents started, each of the 12 jobs checked from inside a task container that only that host answered and that `/tests` did not exist. Harbor graded every trial in a separate verifier container. Agents still tried the network in 14 of 90 runs on the original side and 11 of 90 on Harbor (game wikis, card databases, search engines, GitHub); every attempt was refused ([list](https://github.com/mingyin1/adapters/blob/parity-results/runs/parity-isolated/network_use.md)).

**Earlier runs, withdrawn.** The first parity runs (label `parity` on the results branch) were made before this, with an open network, while the labels and released model answers are public upstream. 18 of their 180 agent runs used the internet. In one, B6-001 in Harbor run 2, the agent cloned the upstream repository and copied its task's label from `tavernbench/data/eval/labels.jsonl`; in another, T4-007 in Harbor run 1, a code search returned the task's label line (its answer was still wrong). Those runs (original 67.78 ± 2.94, Harbor 72.22 ± 4.84) are not used and stay on the results branch only for the record. The adapter now grades in a separate container and limits the agent's network (see Adapter Features), and every run in this section was made after that change.

**Subset.** The Harbor team asked for parity on about 30 tasks, with `deepseek-v4.1-flash`. `--split parity` generates the 30 tasks used, a subset of `eval`. They are stratified by category in proportion to `eval` (largest remainder: combat 4, selection 4, economy 3, strategy 5, ordering 3, positioning 3, rules 5, targets 3). They contain the 10 pilot tasks, which cover all 8 categories and all 8 scoring rules. The other 20 come from scenarios the pilot does not use, one per scenario while unused ones remain, drawn with seed 2026 ([`make_parity_ids.py`](https://github.com/mingyin1/adapters/blob/parity-ci/parity/make_parity_ids.py)). The 30 tasks span 27 of the 40 scenarios.

**Original side (Scenario 2).** The original runners make one model call per task, so the [`harbor-parity`](https://github.com/mingyin1/AutoTavern/tree/harbor-parity) branch of a fork of AutoTavern adds `tavernbench/run_agent.py`. It runs Claude Code exactly as Harbor's `claude-code` agent does:

- **Container and instruction:** a container from the task's image definition plus Claude Code, given the text of the Harbor task's `instruction.md`.
- **Commands and limits:** the same setup and launch scripts, environment and CLI flags, the same 600 s, 1 CPU and 2 GB limits.
- **Network:** only the model API host, through Harbor's egress-control sidecar (`--egress-image`).
- **Scoring:** it reads `/app/answer.json` and scores it with the unchanged `tavernbench.score`.

Before every run, a check that uses Harbor's own code confirms that both sides send identical scripts, environment and flags; that both give the agent identical instructions for all 368 tasks; and that the agent-phase network policy Harbor computes for every task is an allowlist of exactly the host the original side allows. A run that ends in a model-API error counts as 0 on both sides; the original side applies Harbor's error policy with Harbor's own classifier. A timeout is graded on the answer left, as Harbor does. No API errors occurred.

**Settings, both sides:**

- **Agent:** Claude Code 2.1.330 with `disable_web_search=true` and default reasoning settings.
- **Model:** `deepseek-v4.1-flash` (the API reported `deepseek-v4-1-flash-261017`) through the parity API's Anthropic-compatible endpoint, `https://app.ppapi.ai`.
- **Infrastructure:** Harbor 0.27.0 with Docker on GitHub-hosted Ubuntu runners. Both sides of a run ran at the same time, in the same [workflow](https://github.com/mingyin1/adapters/tree/parity-ci/parity), with four agents per job.

Order:

1. Pilot on 10 tasks, both sides: original 6/10, Harbor 7/10.
2. Run 1, both sides.
3. Runs 2 and 3, both sides.

**Errors.** Some agent runs hit the 600 s limit, 12 of 90 on the original side and 18 of 90 on Harbor (Fisher's exact test p = 0.32). They are graded on the answer left, and most left none. There were no other errors. After the parity runs, `score.py` changed only in how it handles grader failures and unusual answer files (see Adapter Features); re-grading the answers recorded in all 90 Harbor trials with the current `score.py` gives the same 90 rewards.

**Reproduce.** Harbor side, from the repository root (the tasks carry the network allowlist; Harbor adds the host of `ANTHROPIC_BASE_URL`):

```bash
cd src/tavernbench && uv run tavernbench --split parity --output-dir ../../datasets/tavernbench-parity && cd ../..
export ANTHROPIC_API_KEY=<parity API key> ANTHROPIC_BASE_URL=https://app.ppapi.ai
harbor run -p datasets/tavernbench-parity -a claude-code -m anthropic/deepseek-v4.1-flash \
  --ak version=2.1.330 --ak disable_web_search=true -n 4
```

Original side, in the fork, from `tavernbench/` (the eval tasks generated as above, without `--split parity`):

```bash
docker build -f harbor_parity/Dockerfile.agent --build-arg CLAUDE_CODE_VERSION=2.1.330 \
  -t tavernbench-agent:2.1.330 harbor_parity
docker build -t tavernbench-egress:harbor-0.27.0 "$("$(uv tool dir)/harbor/bin/python" -c \
  'from harbor.environments.docker import EGRESS_CONTROL_SIDECAR_CONTEXT_PATH as p; print(p)')"
python -m tavernbench.run_agent --set data/eval --harbor-tasks /path/to/datasets/tavernbench \
  --image tavernbench-agent:2.1.330 --egress-image tavernbench-egress:harbor-0.27.0 \
  --model deepseek-v4.1-flash --jobs 4 --keep-logs \
  --ids "$(paste -sd, /path/to/parity_ids.txt)" --out answers/run1/answers.jsonl
```

Then apply Harbor's error policy and score, as the fork's `harbor_parity/README.md` describes. The workflow that ran both sides is on the [`parity-ci`](https://github.com/mingyin1/adapters/tree/parity-ci) branch of the fork (`parity/README.md`).

Links: [original benchmark](https://github.com/MCG-NJU/AutoTavern) · [fork used for parity](https://github.com/mingyin1/AutoTavern/tree/harbor-parity) · [adapter PR](https://github.com/harbor-index/adapters/pull/34) · [dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/363) · [Hugging Face parity PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/355); the shared dataset is over Hugging Face's file limit, so the files are in [Kevin355/tavernbench-parity-experiments](https://huggingface.co/datasets/Kevin355/tavernbench-parity-experiments) for now.

Other checks:

- **Grading controls with Harbor** ([summary](https://github.com/mingyin1/adapters/blob/parity-results/controls/summary.md)): with Harbor 0.27.0 and Docker on GitHub-hosted Ubuntu runners, on the tasks as of commit 2583fad, the oracle gives reward 1 on all 368 `eval` and all 960 `full` tasks. Harbor's `nop` agent gives 0 on all 368 `eval` tasks. A well-formed wrong answer for every task gives 0 on all 368 `eval` and all 960 `full` tasks: for the `value_*` rules the label's lowest-valued option, otherwise another task's reference answer from the same scenario that the scorer marks wrong. No exceptions. With each `eval` label cut before its closing brace, the oracle's answer gets no reward on any of the 368 tasks: every trial ends in `RewardFileNotFoundError` and none enters the mean. `test.sh` has not changed since; the later change to `score.py` was checked with the verifier outside Docker (below).
- **Network canary:** Harbor's oracle, running a probe in the agent phase of a task, reached only `app.ppapi.ai` with `--allow-agent-host app.ppapi.ai` and no host without it. GitHub, Hugging Face, PyPI, Google and others were refused, `/tests` did not exist in the agent's container, and the trial graded in a separate verifier with reward 1.
- **`harbor lint`:** no findings with the default rules on all tasks of every split (before the change: 368 `shared-verifier` findings on `eval`).
- **Verifier flow outside Docker:** for all 368 `eval` tasks and all 960 `full` tasks, the reference answer from `solution/solve.sh` gives reward 1 through `tests/test.sh`, also inside a Markdown code fence. A missing answer file, a file without a JSON object and a well-formed wrong answer (as in the Harbor controls) each give reward 0. The answer `{"answer":["\ud800"]}`, whose escape decodes to a lone surrogate, gives 0, and the reference answer with the same escape in an extra field gives 1; with `score.py` as of 2583fad, both got no reward on every `eval` task. With each `eval` label cut before its closing brace, the reference answer gets no reward.
- **Oracle on the original side:** the unchanged upstream scorer (`python -m tavernbench.score`) gives accuracy 1.000 on the oracle answers of all 368 `eval` tasks and all 960 `full` tasks.
- **Task format:** the task models of Harbor 0.26.0 and 0.27.0 load all generated tasks of both splits; their names are unique.
- **Scoring port:** on all 5,135 model answers released upstream (`tavernbench/results/`, 17 systems), `tests/score.py` gives the same result and the same graded score as `tavernbench.score` does for the same reply. With the original per-call checks described under Notes & Caveats added, the released answers give a Play accuracy of 91.4% for TavernAgent and 63.2% for the best LLM; the paper's abstract reports 91% and at most 63%.

## Notes & Caveats

- **Prompt.** The system line and the prompt are the benchmark's text. The only addition is the closing `## Output` section that names the answer file. The parity runs give the original side the same text.
- **Per-call checks are not applied.** The original scorer zeroes a reply when the API call ended early (`finish_reason` of `length`, `timeout` and similar) or spent more than 4,096 output tokens, reasoning included. These checks belong to a single model call and have no counterpart for a file written by an agent. A file has a size cap in their place: an answer file over 64 KiB scores 0 without being parsed (the longest reference answer is 62 bytes), which keeps the verifier's time and memory bounded. The per-call checks matter for the published numbers: in the released answer files they turn 102 otherwise correct answers of one system into failures, and 39 of another. Harbor scores of tool-using agents are therefore not comparable with the paper's table of direct model calls.
- **Agents can use tools.** The benchmark was designed as one model call with a small output budget. In Harbor an agent may write and run code before answering. The task image has Python and no game simulator.
- **Public labels.** The labels and the released model answers are public in the upstream repository, and a task's prompt is enough to find its label there. That is why the agent may reach only its model's API during the agent phase (see Adapter Features). Do not widen the allowlist to code hosts or the general web, and keep web tools off where an agent has its own (for Claude Code, `--ak disable_web_search=true`), since a provider-side web search would not pass through the sandbox.
- **Answer matching inherited from upstream.** The scorer keeps the original's quirks, which matter more for an agent that computes its answer in code than for a single model reply. `value_json` looks the answer's JSON text up among the label's keys, so a position must be a JSON integer: `2.0` is wrong where `2` is right (0 of 48 `eval` tasks accept it). `exact` compares with `==`, so `3.0` matches `3` and `true` matches `1`. `set` iterates over the answer, so the string `"BDF"` counts as `["B", "D", "F"]`. Write positions and indices as JSON integers.
- **Tolerances.** Labels of simulation-based tasks carry a tolerance for sampling noise, so several options can be correct in a `value_*` task. The verifier applies the label's tolerance as the original scorer does.
- **Frozen at patch 36.6.3.** The upstream simulator has since moved to 37.0.2. The benchmark's tasks and labels were not recomputed, and this adapter uses them as released.
- **Not included.** The paper's tool-use protocol (`run_tools`, which lets a model try plays in the simulator from a saved state) and the saved states (`states.jsonl.gz`) are not part of this adapter.
- **`eval` and `full`.** The registered dataset is planned to be the 368-task `eval` split, which is what the paper's results use. The 960-task `full` split is available with `--split full`.
- **`parity`.** `--split parity` generates the 30-task subset of `eval` used for the parity experiments; see the parity section for how it was chosen. Please publish it under the `parity` tag.
- **Timeouts.** The agent timeout is 600 s. With `deepseek-v4.1-flash`, about one agent run in six reached it in the parity runs; slower models or agents may need a larger `--timeout-multiplier`.
- **Game content.** Card names, card texts and other game data in the prompts are the property of Blizzard Entertainment. The upstream project describes itself as independent, non-commercial research; see its NOTICE.

## Installation / Prerequisites

- Python 3.11 or newer and [`uv`](https://docs.astral.sh/uv/) for the adapter. It has no third-party dependencies.
- Harbor CLI, installed separately: `uv tool install harbor`.
- Docker, running, for Harbor trials.
- Network access to `raw.githubusercontent.com` the first time tasks are generated, or a local AutoTavern checkout passed with `--source-dir`.
- Model credentials for agent runs. The oracle needs none.

## Troubleshooting

- **`Could not download ...`** — clone `https://github.com/MCG-NJU/AutoTavern`, check out `fb61201a557ddd36a411cf44aac51ce4d9b606ce` and pass the checkout with `--source-dir`.
- **`does not match the pinned TavernBench release`** — the source files differ from the pinned commit. Use that commit; the task set is fixed to it.
- **`wrote 0 task(s), skipped N existing`** — the output directory already has these tasks. Add `--overwrite` to regenerate them.
- **Reward 0 for an answer that looks right** — open the trial's `verifier/score.json`. `status` says whether the file was missing, over 64 KiB or held no JSON object, and `answer` shows what was parsed (or `answer_not_recorded` says why it was left out). Types matter: a position must be a JSON integer, not a string or a float such as `2.0` (see Notes & Caveats). A trial with no reward and `RewardFileNotFoundError` means the grader failed; `verifier/test-stdout.txt` has its error.

## Citation

```bibtex
@misc{ma2026build,
  title  = {Build, Don't Play: Self-Improving {LLM} Research Agents Develop a Hearthstone
            Battlegrounds {AI} That Rivals Top Players},
  author = {Ma, Changlian and Wang, Limin},
  year   = {2026},
  eprint = {2610.33845},
  archivePrefix = {arXiv},
  primaryClass = {cs.AI},
  url    = {https://arxiv.org/abs/2610.33845v1}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Ming Yin](mailto:ming.yin@duke.edu).

**Issues and Contributions:**
- Submit issues and pull requests to the main repository
- Follow the project's coding style and commit guidelines
