## AgentIF → Harbor Adapter

## Overview

This adapter turns [AgentIF](https://github.com/THU-KEG/AgentIF) into Harbor tasks. AgentIF measures
whether an LLM follows the instructions in long, real agentic system prompts (tool specs, output
formats, conditional rules, examples).

- **Tasks:** 707, one per record of upstream `data/eval.json` at commit
  [`1a117691`](https://github.com/THU-KEG/AgentIF/tree/1a117691c518b88376dddf80e227ea8a4b3ec0b3).
  Nothing is excluded. No two records are identical, but 15 records repeat an earlier one in
  everything except the optional `id` field (they collide under upstream's `_item_key`). Upstream
  scores all 707, so all of them stay in.
- **Content:** 50 real-world agentic applications (52 distinct agent names), 8,561 constraints (about 12 per instruction, up to 152). 178
  instructions are in Chinese, the rest in English. Prompts average about 1k words (max about 7k).
- **Grading:** upstream's evaluator, unchanged: 4,495 code-check steps and 8,105 LLM-judge steps
  (`gpt-5.6-luna`). 66 instructions are code-checked only.
- **License:** data CC BY 4.0, code Apache-2.0 (both kept in every task's `tests/`).
- **Main adaptation:** each instruction becomes a task whose reply is written to
  `/workspace/response.txt`. The `agentif-direct` agent reproduces AgentIF's own single-request
  setting; CLI agents work from a rendered `instruction.md`.
- **Parity (planned, not run):** a fixed, seeded 50-task sample (`--split parity`), 3 runs per
  side, `deepseek-flash` as the solver and `gpt-5.6-luna` as the judge. See Comparison with
  Original Benchmark.

## What is AgentIF?

AgentIF ([paper](https://arxiv.org/abs/2505.16944), NeurIPS 2025 Datasets & Benchmarks spotlight;
[leaderboard](https://agentif.github.io/)) collects system prompts from 50 real agentic applications
and annotates every constraint in them. A model gets the original conversation and its single reply
is checked constraint by constraint, by a Python check, an LLM judge, or both, with conditional
constraints only scored when their condition applies.

Metrics (current setting, 2026-10): **CSR** (share of all scored constraints satisfied, pooled over
the benchmark) and **ISR** (share of instructions whose scored constraints all pass). The judge is
`gpt-5.6-luna` (temperature 1, `reasoning_effort=medium`, 8192 max tokens), and each model is run
3 times and reported as mean ± std.

## Adapter Features

- **Pinned source.** `main.py` downloads `data/eval.json` from the pinned commit and checks its
  sha256, or takes a local checkout via `--source`. Task ids `agentif-000` … `agentif-706` are the
  zero-based positions in the pinned file (upstream `id` is missing on 178 records and repeats on
  others), so duplicates and original positions are kept.
- **Unmodified upstream evaluator.** `code4eval/1.evaluation_api.py`, `model.py` and `cache.py` are
  vendored byte-for-byte (hash-checked by `tests/test_upstream_pins.py`) and copied into each task's
  `tests/`. `tests/agentif_verify.py` only loads the reply, calls upstream `process_item` with the
  pinned judge settings, and writes rewards.
- **Separate verifier, no agent network.** `[verifier].environment_mode = "separate"`: constraints,
  judge prompts and checker code live only in the verifier image, and the reply reaches it as the
  declared artifact `/workspace/response.txt`. `[agent].network_mode = "no-network"`, so the agent
  phase cannot fetch the public `eval.json` (checked in Docker: HTTP and HTTPS to the host, GitHub
  and a raw IP are all refused; DNS lookups still resolve). `agentif-direct` makes its request from the Harbor
  host, and Harbor still allows an installed CLI agent's model endpoint. The verifier keeps the
  default network to reach the judge.
- **Judge failures are errors, not scores.** If the judge fails on any constraint (no reply, an
  unparsable reply, an aborted item, or the endpoint down after upstream's 10 attempts), the
  verifier writes no reward and exits 3, so Harbor records an error. A task with LLM-judged
  constraints and no `OPENAI_API_KEY` errors the same way.
- **Conditional judge replies are recorded.** Upstream reads any conditional reply without `YES` as
  "condition not met", so an empty or unparsable reply (for example `MAYBE`) silently drops that
  constraint. The verifier records every conditional reply, classed `yes` / `no` / `empty` /
  `other` / `none`, in `agentif_result.json` without changing the score, and `agentif-aggregate`
  pools the counts (see Notes & Caveats).
- **A missing oracle never passes.** A `solve.sh` without an oracle reply creates
  `/workspace/agentif-oracle-missing` (a declared artifact) and exits 1, and the verifier refuses to
  score such a trial. This matters because Harbor grades a non-zero oracle exit with a valid reward,
  and 11 routing tasks accept the empty reply.
- **Rewards.** `reward.json` holds `reward` (that instruction's ISR: 1 if it has at least one scored
  constraint and all pass), `csr` (that instruction's constraint pass rate), `isr_applicable`
  (0 when no constraint was scored) and `prediction_null` (empty or missing reply). The full upstream
  per-constraint result goes to `verifier/agentif_result.json`.
- **Official pooled metrics.** `uv run agentif-aggregate jobs/<job> --split <split>` feeds every
  scored task's upstream result to upstream `compute_accuracy` and prints pooled CSR/ISR (plus
  upstream's breakdowns), and separately Harbor's mean task reward. A trial counts only when Harbor's
  own `result.json` says it finished with a valid reward (Harbor's error policy) and the verifier's
  files agree with it: same task, same rewards, rewards that follow from the saved upstream result.
  It names missing, unfinished, malformed, invalid, mismatched, duplicated and unexpected trials,
  lists trials that were scored despite an exception (an agent timeout, say) separately, requires
  exactly the split's tasks, and exits 1 when anything is off.
- **`agentif-direct` agent** (`src/agentif/direct_agent.py`, version 1.1.0). It reproduces AgentIF's
  prediction stage. It takes an upstream model config and one mode, builds the arguments upstream
  `batch_eval.py` builds, and calls upstream `process_single_entry` unchanged. So the messages,
  sampling parameters, thinking switch, `extra_body`, system-prompt prefix, retries and `</think>`
  handling are all upstream's. It runs on the Harbor host and uploads the reply into the task. As
  upstream does, a request that still fails after its retries is scored as the empty reply. Errors
  that upstream treats as fatal raise Harbor's own types instead, so the trial has no valid reward:
  auth (401/403, invalid key) raises `AgentAuthenticationError`, which is not graded, and billing or
  quota (402, insufficient balance, quota) raises `ApiUsageLimitError`, which the reference configs
  also exclude from grading and retries.
- **Fixed parity sample.** `--split parity` is a 50-task sample chosen before any results;
  `--split sanity` is its first 10 by rank. The same definition drives generation, the upstream
  export and `agentif-aggregate`'s completeness check (see Parity).
- **CLI agents** (Codex, Claude Code, ...) read `instruction.md`: a short wrapper asking for the
  assistant's next reply in `/workspace/response.txt`, followed by every message verbatim. The raw
  messages are also at `/opt/agentif/messages.json`.

## Generated Task Structure

```
agentif-NNN/
├── task.toml                  # thu-keg/agentif-NNN, separate verifier, artifacts, no agent network
├── instruction.md             # wrapper + the conversation, message text verbatim
├── environment/
│   ├── Dockerfile             # python:3.12-slim (digest-pinned), copies messages.json
│   └── messages.json          # upstream `input`, unchanged -> /opt/agentif/messages.json
├── solution/
│   └── solve.sh               # writes the oracle reply, or marks the oracle missing and exits 1
└── tests/                     # verifier image only
    ├── Dockerfile             # python:3.12-slim + pinned openai/httpx/requests/tqdm/filelock/regex
    ├── test.sh
    ├── agentif_verify.py      # thin wrapper around the upstream evaluator
    ├── reference.json         # the full upstream record (input + constraints)
    ├── judge.json             # upstream judge_configs/gpt-5.6-luna.yaml values
    ├── DATA_LICENSE           # CC BY 4.0
    └── code4eval/             # upstream 1.evaluation_api.py, model.py, cache.py, LICENSE
```

## Run Evaluation / Harness

From the repository root, after generating tasks into `datasets/agentif` (see below):

```bash
# Oracle (see Notes & Caveats: 66 tasks have an oracle reply so far)
harbor run -c src/agentif/run_agentif.yaml

# AgentIF's own setting: one request per instruction through agentif-direct.
# Edit model_config/mode in the YAML first. MODEL_API_KEY is the model's key, OPENAI_API_KEY the judge's.
export MODEL_API_KEY=... OPENAI_API_KEY=...
PYTHONPATH=src/agentif/src uv run --project src/agentif harbor run -c src/agentif/run_agentif_direct.yaml

# A CLI agent
harbor run -p datasets/agentif -a codex -m openai/<model>

# Official pooled CSR / ISR for a finished job (exit 1 if the job is incomplete)
uv run --project src/agentif agentif-aggregate jobs/<job-dir> --split full
```

Every task with LLM-judged constraints calls the judge in the verifier. Set `OPENAI_API_KEY` (and
`OPENAI_BASE_URL` for a gateway) on the Harbor host; Harbor passes them to the verifier only.

## Usage: Create Task Directories

```bash
cd src/agentif
uv sync --frozen
uv run agentif --output-dir ../../datasets/agentif                 # all 707 tasks (default)
uv run agentif --output-dir ../../datasets/agentif --limit 10      # first 10
uv run agentif --output-dir ../../datasets/agentif --task-ids agentif-160 agentif-401
uv run agentif --source /path/to/AgentIF --output-dir ../../datasets/agentif --overwrite
uv run agentif --split parity --output-dir ../../datasets/agentif-parity   # the fixed 50-task sample
uv run agentif --split sanity --output-dir ../../datasets/agentif-sanity   # its first 10 by rank
uv run agentif --split parity --output-dir ../../datasets/agentif-parity --check   # exact? exit 0/1
uv run agentif --split parity --export-upstream-dir /tmp/agentif-parity-input      # upstream format
```

Generation takes a few seconds and is byte-for-byte deterministic. `--split full` (the default)
generates all 707 tasks; `--limit` and `--task-ids` select from it and cannot be combined with each
other or with another split. A `parity` or `sanity` directory must hold exactly that sample: the
adapter refuses to write into a directory holding other tasks (it never deletes them) or holding a
sample task that differs from a fresh generation (use `--overwrite`). `--export-upstream-dir` writes
only `<dir>/eval.json`, the pinned rows in source order, and puts the task-id map next to it
(`<dir>.ids.json`); it refuses a directory that holds anything else, so the pinned `data/` can't be
overwritten.

## Comparison with Original Benchmark (Parity)

Parity has **not been run yet**. The plan below is waiting for team approval, and nothing paid has
been spent.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| agentif-direct@1.1.0 | DeepSeek-V4.1-Flash-1214 (`deepseek-flash`), proposed | CSR | 3 | 50 of 707 (7.07%) | pending | pending |
| agentif-direct@1.1.0 | DeepSeek-V4.1-Flash-1214 (`deepseek-flash`), proposed | ISR | 3 | 50 of 707 (7.07%) | pending | pending |

**Sample.** 50 of the 707 tasks, fixed before any model or judge output: rank every canonical task id
by `sha256("20261220:<task id>")` (the seed is the date of the first parity review), take the first
50 and list them in source order. `--split sanity` is the first 10 of the same ranking.

```python
from hashlib import sha256

seed = "20261220"
ids = [f"agentif-{i:03d}" for i in range(707)]
chosen = sorted(sorted(ids, key=lambda t: sha256(f"{seed}:{t}".encode("utf-8")).digest())[:50])
```

```text
agentif-009 agentif-018 agentif-020 agentif-033 agentif-036
agentif-048 agentif-073 agentif-074 agentif-089 agentif-109
agentif-111 agentif-115 agentif-121 agentif-134 agentif-168
agentif-187 agentif-205 agentif-242 agentif-269 agentif-272
agentif-300 agentif-307 agentif-316 agentif-323 agentif-337
agentif-351 agentif-367 agentif-380 agentif-390 agentif-393
agentif-421 agentif-430 agentif-450 agentif-468 agentif-488
agentif-525 agentif-535 agentif-547 agentif-574 agentif-590
agentif-610 agentif-611 agentif-630 agentif-636 agentif-643
agentif-648 agentif-655 agentif-668 agentif-694 agentif-695
```

From the pinned data: 32 distinct agent names, 4 code-only tasks (`agentif-168`, `-367`, `-390`,
`-393`) and 46 judged ones, 658 constraints, 349 code steps and 613 declared LLM steps (178 of them
conditional). `agentif-525` alone declares 167 LLM steps; it stays in. `tests/test_adapter.py` checks
these counts.

**Setting, identical on both sides.**

- Agent: AgentIF's single request per instruction (`agentif-direct@1.1.0` on Harbor, upstream
  `0.prediction_api.py` on the original side), same messages, no added prompt.
- Solver: `src/agentif/src/agentif/parity_config/deepseek-v4.1-flash.yaml`, one file used by both sides.
  The pinned upstream ships no Flash config, so it is upstream's `deepseek-v4-pro.yaml` with the
  model changed: model `deepseek-flash`, one mode (`thinking`), temperature 1.0, top_p 0.95,
  `max_tokens` 32768, `reasoning_effort: max`. `tests/test_direct_agent.py` checks that both sides
  send identical request bodies with it.
- Judge: `gpt-5.6-luna`, temperature 1, `reasoning_effort` medium, 8,192 max completion tokens, on
  both sides. The upstream side uses a copy of the judge config that differs only in `name` and
  `num_workers: 1` (the upstream judge cache races with more workers; see Notes & Caveats). The
  vendored original is unchanged.
- Runs: 3 independent runs per side, 150 task runs per side, 300 in all. Order: sanity (10 tasks,
  both sides), then run 1 on both sides, then runs 2 and 3 on both sides.
- Reporting: for each side and for CSR and ISR separately, all three pooled scores, mean ± sample
  SEM (`stdev / sqrt(3)`), and inclusive min–max range overlap. Any incomplete run is flagged
  (`agentif-parity report` does all of this). A CLI-agent compatibility check, if wanted, is a
  separate, smaller scope and not part of these numbers.

**Before any paid run, confirm the solver version.** `deepseek-flash` is a floating alias with no
dated id. DeepSeek's pricing page and change log say it is served by DeepSeek-V4.1-Flash-1214 since
2026-12-14. On the day of the runs, re-read <https://api-docs.deepseek.com/updates> and
<https://api-docs.deepseek.com/quick_start/pricing/>, check that the team gateway serves the same
model under the same name on both sides (its published list does not include `deepseek-flash` or
`gpt-5.6-luna`), run both sides in the same window, and stop if the alias moves between runs.

**Budget (estimate, both sides together).** 300 solver requests and at most 613 × 6 = 3,678 declared
judge steps before retries; conditions and short-circuits reduce real calls. Prices per million
uncached input / output tokens on 2026-12-30: DeepSeek peak $0.30 / $1.20 (off-peak is half), OpenAI
standard `gpt-5.6-luna` $0.20 / $1.20. No usage has been measured; token counts include reasoning.

| Scenario | Solver avg in / out | Judge avg in / out | Combined |
|---|---:|---:|---:|
| Lower | 3,000 / 1,000 | 1,200 / 300 | $2.84 |
| Working | 3,000 / 2,000 | 1,600 / 600 | $4.82 |
| Higher | 5,000 / 3,500 | 3,000 / 1,200 | $9.21 ($11.52 with 25% contingency) |

Checked against the sample (`o200k_base` token counts, approximate for DeepSeek): solver input is
about 2.8k tokens per request on average (median about 0.9k, max about 13.5k), so 3,000 fits. A
judge prompt is the step's template (about 76 tokens on average) plus the model's reply, not the
conversation, so the judge input assumptions are conservative unless replies are long. The real
unknowns are reasoning output and the reply length of `agentif-525`, which is pasted into 167 of the
613 judge steps. Proposed: about $5 expected, $3–12 planning range, a $15 API cap. This excludes
infrastructure, any CLI-agent check, a separate judge smoke test and oracle work. The sanity stage
adds about 2 × 10 task runs, a few percent of the total. Upstream `run.sh` also sends one short
smoke request to the model per invocation. `uv run agentif-parity budget` recomputes the table.
Nothing enforces a budget in either harness, so the cap has to live on the API keys (a hard limit
per key at the gateway), and spend has to be read from the gateway after the sanity stage before
scaling up.

**Reproduction.** Original side (Linux, Python 3.12; from a clean clone of the pinned commit):

```bash
git clone https://github.com/THU-KEG/AgentIF.git /path/to/AgentIF-clean
git -C /path/to/AgentIF-clean checkout 1a117691c518b88376dddf80e227ea8a4b3ec0b3
# Builds a separate runtime: a fresh clone (no .env, no caches) plus the solver config, the
# one-worker judge copy, data/agentif-parity/eval.json (only those 50 pinned rows, in order) and
# data/agentif-parity.ids.json. The clean clone is not modified.
(cd /path/to/adapters/src/agentif && uv run agentif-parity prepare-upstream \
    --checkout /path/to/AgentIF-clean --runtime /path/to/agentif-parity-runtime --split parity)
cd /path/to/agentif-parity-runtime
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r /path/to/adapters/src/agentif/src/agentif/parity_config/upstream-requirements.txt
export MODEL_API_KEY=... MODEL_BASE_URL=...      # solver (deepseek-flash)
export OPENAI_API_KEY=... OPENAI_BASE_URL=...    # judge (gpt-5.6-luna)
bash agentif-parity-run.sh 1 --dry-run   # prints 1 prediction + 1 evaluation command, sends nothing
bash agentif-parity-run.sh 1             # run 1 (after the sanity stage, see below)
bash agentif-parity-run.sh 3             # runs 2 and 3 (finished runs are skipped)
# results/agentif-parity/scores/deepseek-v4.1-flash__thinking/run<N>_gpt-5.6-luna-w1/eval/accuracy.json
```

`agentif-parity-run.sh` always passes `--models deepseek-v4.1-flash --judge gpt-5.6-luna-w1
--input-dir data/agentif-parity --results-root results/agentif-parity`, refuses to start if a `.env`
exists (upstream `run.sh` would source it), and never runs another model or mode. For the sanity
stage, prepare a second runtime with `--split sanity`, so caches and results stay separate.

Harbor side (from the adapters repository root):

```bash
(cd src/agentif && uv sync --frozen \
  && uv run agentif --split sanity --output-dir ../../datasets/agentif-sanity \
  && uv run agentif --split parity --output-dir ../../datasets/agentif-parity \
  && uv run agentif --split parity --output-dir ../../datasets/agentif-parity --check)
export MODEL_API_KEY=... MODEL_BASE_URL=...      # solver, same endpoint as the original side
export OPENAI_API_KEY=... OPENAI_BASE_URL=...    # judge, passed to the verifier only
for run in 1 2 3; do
  PYTHONPATH=src/agentif/src uv run --project src/agentif \
    harbor run -y -c src/agentif/run_agentif_parity.yaml --job-name agentif-parity-run$run
  uv run --project src/agentif agentif-aggregate jobs/agentif-parity-run$run --split parity \
    --json jobs/agentif-parity-run$run/agentif_summary.json
done
uv run --project src/agentif agentif-parity report \
  --upstream /path/to/agentif-parity-runtime/results/agentif-parity/scores/*/run*/eval/accuracy.json \
  --harbor jobs/agentif-parity-run*/agentif_summary.json
```

Report the pooled CSR and ISR of each run (not Harbor's mean task reward). For the sanity stage, use
`datasets/agentif-sanity` in the YAML and `--split sanity`. Recovery from an errored trial is manual:
Harbor does not re-run a trial without a reward by default (`RetryConfig.max_retries` is 0, and
`RewardFileNotFoundError` is never retried), so re-run it in the same job and aggregate again.

## Notes & Caveats

- **Oracle coverage: 66/707 (every code-checked task).** AgentIF ships no reference replies.
  `oracle/responses.json` has replies for all 66 code-checked instructions (built and documented by
  `oracle/build_code_only.py`, see `oracle/README.md`; the public PR head had 4). Each one is
  checked by the real verifier in `tests/test_negative_controls.py`, and Harbor's oracle scores
  66/66 on them in Docker. The other 641 tasks all have LLM-judged constraints. Their oracle replies
  need the paid judge to validate, and since that judge runs at temperature 1 (the only temperature
  `gpt-5.6-luna` accepts) a correct reply can still be judged differently from run to run. Their
  `solve.sh` marks the oracle missing and exits 1, and the verifier refuses to score it, so a
  missing oracle never counts as a pass in Harbor's job mean or in `agentif-aggregate`.
- **Deviation: judge failures.** Upstream drops constraints the judge failed on (`judge_null`,
  `judge_unparsed`, `not_evaluated`, content-filter skips) from both numerator and denominator.
  Here they end the trial as an error, so a Harbor job never silently loses them. Whether to mirror
  upstream's exclusion instead is open with the team.
- **Conditional judge replies (upstream behavior, kept).** Upstream's conditional check separates
  only `None` (a judge failure, an error here) from "no `YES`" (condition not met, constraint
  excluded). So `""` and `MAYBE` are read like a clean `NO`. That is upstream scoring and it is
  kept. The verifier records each conditional reply's class, and `agentif-aggregate` reports pooled
  `condition_replies` counts. Treat `empty` / `other` as the share of conditional constraints whose
  exclusion rests on a non-answer. They are not turned into errors: most unmet conditions are
  genuine, and the policy for the rest is open with the team. The sample declares 178 conditional
  steps (2,365 in the full set).
- **Upstream quirk kept as-is: condition-only constraints.** 12 constraints, all in the Cline
  prompts (`agentif-518` … `-527`) and all about `execute_command`'s `requires_approval` value, have
  only an `llm_conditional_check` ("Does the model call execute_command?"). When the condition
  holds, upstream has no scoring step left and applies its YES/NO parsing to the model's *reply*:
  "YES" anywhere passes, otherwise "NO" anywhere fails (case-sensitive substrings, so "NOTE" fails),
  otherwise `judge_unparsed`, which is excluded. So the `requires_approval` value itself is never
  checked. The verifier scores them exactly like upstream and does not treat that `judge_unparsed`
  as a judge failure (`tests/test_constraint_integrity.py`, `tests/test_verifier_policy.py`).
- **Verifier time limit.** Upstream's judge client makes up to 10 attempts per judge call, sleeping
  3, 6, …, 27 s between them (135 s). Each attempt is an OpenAI SDK call that itself retries twice
  on timeouts and 5xx, and each request has upstream's 600 s timeout. So a hung judge can hold one
  call for up to 10 × 3 × 600 s, and no outer limit can wait out a full outage. The verifier gets
  300 s for code-only tasks and otherwise `120 + 60 × declared LLM steps + 3 × 600 + 135` seconds:
  a normal allowance per step, plus one fully stalled attempt and the whole back-off. That is
  2,175 s for 2 steps and 12,075 s for `agentif-525`. Past that the trial ends with
  `VerifierTimeoutError`, which has no valid reward and shows up in the job's errors. The 60 s per
  step is not measured yet and should be checked after a judge smoke test. Harbor's
  `--verifier-timeout-multiplier` changes it per job. Upstream's own timeouts and retries are left
  unchanged.
- **Retries: three different things.** SDK retries (2 per request, inside upstream's code), upstream
  attempts (10 per judge call, 3 per prediction), and Harbor trial retries (`RetryConfig.max_retries`,
  default 0, so nothing re-runs automatically). `n_attempts` schedules independent samples and is
  not a retry. For parity each run is its own job with `n_attempts: 1`.
- **Fatal model errors and the consecutive-failure stop.** Upstream aborts a prediction run on an
  auth/billing/quota error or after 8 consecutive failed predictions. Here, fatal errors give the
  trial no valid reward (see `agentif-direct` above). `agentif-aggregate` applies the 8-in-a-row
  rule to each job separately, ordering failed predictions by agent finish time (upstream's
  `as_completed` order), and marks the job incomplete. No counter is shared across jobs or runs.
  Remaining difference: upstream stops sending requests at that point, while Harbor finishes the job.
- **Upstream bug: judge-cache race.** `Cache.save_cache` (upstream `code4eval/cache.py`) locks the
  write of the shared pickle file but not the read before it, and the write truncates the file
  first. With several worker processes, a worker reads a half-written file and raises. `llm_checker`
  catches that and records the constraint as `judge_null`, which is then excluded, even though the
  judge answered. Reproduced with upstream's own `Cache` class and with the full upstream evaluator
  and a mocked judge (`tests/test_judge_cache_race.py`, `tests/evidence/judge_cache_race.json`).
  Workaround without changing upstream code: run the upstream judge with `num_workers: 1`. Harbor is
  not affected (one process and cache per task).
- **Code checks on judge output.** 677 constraints run an LLM step whose *output* is then checked
  by code (e.g. the judge extracts names into a Python list and the checker `eval`s it). If the
  judge's output is not in the expected form, upstream records `code_error`, which is excluded.
  That is kept, and the counts are reported per task and pooled. Whether such cases should count as
  evaluation errors is an open question for the team.
- **Constraint accounting.** Every constraint is either scored or excluded for a recorded reason
  (`condition_not_met`, `code_error`, or the data-driven condition-only `judge_unparsed`). Judge
  failures never get this far because they end the trial.
- **Upstream needs `fork`.** The evaluator's worker processes read a module-level `args` set under
  `__main__`. That works on Linux (`fork`) but not with macOS's default `spawn`. Run the upstream
  side on Linux (the tests force `fork` through `tests/run_upstream_cli.py`).
- **Empty replies.** As upstream does, a missing or empty reply is scored as the empty reply
  (`prediction_null = 1`), not as an error. 11 routing tasks (`agentif-158` … `-168`) accept an
  empty reply by design ("If you're not confident, return an empty response").
- **Reply post-processing.** Upstream strips every model reply before scoring, so the verifier strips
  `response.txt` too. No other post-processing is added.
- **Harbor ISR vs official ISR.** Harbor's job score is the mean of per-task `reward` over trials with
  a valid reward. It equals the pooled ISR only when every task has `isr_applicable = 1` and the job
  is complete. Always report the `agentif-aggregate` numbers as AgentIF results.
- **CLI agents measure a different setting.** Their own system prompts, tools and multi-step loops
  sit between the model and the conversation, so their scores are not comparable to the AgentIF
  leaderboard. The `instruction.md` wrapper adds one paragraph in English, including for the 178
  Chinese instructions.
- **Code-only tasks without a judge key.** Upstream constructs a judge client for every instruction,
  and the OpenAI SDK rejects an empty key. For tasks with only code checks, the verifier passes a
  placeholder key; no judge request can be made for them.
- **Validation history (all free, local mocks).** At `d2a14c0` (public PR head): 35/35 tests, 0
  Harbor lint findings on 707 tasks, 4/4 code-only Docker oracles, and 0 per-constraint differences
  over 8,561 constraints between upstream's CLI and the Harbor verifier on frozen replies with a
  mocked judge (pooled CSR 4,082/7,734, ISR 19/707), plus byte-identical requests for 5 upstream
  model-config/mode pairs. At `ba32540` (local): oracle for all 66 code-only tasks (Harbor Docker
  66/66, CSR 253/253), the judge-cache race reproduced, and the 8,561 constraints reconciled as
  7,734 scored + 813 condition not met + 10 code errors + 4 condition-only unparsed. The current
  results are in the PR description.

## Installation / Prerequisites

- Docker
- Harbor 0.27.0 (`uv tool install harbor==0.27.0`)
- Python 3.12+ and `uv`
- A judge key for tasks with LLM-judged constraints (`OPENAI_API_KEY`, optional `OPENAI_BASE_URL`)
- For `agentif-direct`: an upstream-format model config (the parity one ships with the adapter) and
  the model's key

Tests (`cd src/agentif && uv run pytest -ra`) need the pinned `eval.json` (downloaded on first use,
or `AGENTIF_SOURCE=/path/to/AgentIF`). The request-equivalence and parity-runtime tests also need
`AGENTIF_UPSTREAM_DIR=/path/to/clean/AgentIF` and are skipped without it; set `AGENTIF_STRICT=1` to
make that a failure. All tests use local mock servers with dummy keys; none calls a paid API.

## Troubleshooting

- **A trial without a reward.** Check `verifier/agentif_result.json`: `judge_key_missing` (export
  `OPENAI_API_KEY`), `judge_unavailable` (the endpoint failed 10 times), `judge_error` (the judge
  returned nothing or no YES/NO on a constraint), or `oracle_missing` (no oracle reply for that
  task). A `VerifierTimeoutError` means the judge stalled past the budget above. Re-run the trial in
  the same job, then aggregate again.
- **`AgentAuthenticationError` / `ApiUsageLimitError` from `agentif-direct`.** The model API
  rejected the key or the account is out of quota (`agent/prediction.json` has the message). These
  trials never score; fix the key or the quota and re-run them.
- **`agentif-aggregate` exits 1.** Read `incomplete_reasons` and `problem_trials`; they name each
  missing, unfinished, malformed, invalid, mismatched, duplicated or unexpected trial.
- **`... outside the parity split` / `... differ from what this adapter generates`.** Use an empty,
  dedicated directory for each split, or `--overwrite` for stale sample tasks.
- **`sha256 ... expected bab4bb09...`.** The local `eval.json` is not the pinned upstream file.
- **Upstream evaluator hangs or crashes on macOS.** Use Linux, or force `fork` (see Notes & Caveats).

## Citation

```bibtex
@misc{qi2025agentifbenchmarkinginstructionfollowing,
      title={AGENTIF: Benchmarking Instruction Following of Large Language Models in Agentic Scenarios},
      author={Yunjia Qi and Hao Peng and Xiaozhi Wang and Amy Xin and Youfeng Liu and Bin Xu and Lei Hou and Juanzi Li},
      year={2025},
      eprint={2505.16944},
      archivePrefix={arXiv},
      primaryClass={cs.AI},
      url={https://arxiv.org/abs/2505.16944},
}
```

## Authors & Contributions

Adapter by Bardia Koopah. AgentIF is by Yunjia Qi, Hao Peng, Xiaozhi Wang, Amy Xin, Youfeng Liu,
Bin Xu, Lei Hou and Juanzi Li (THU-KEG). The data is used under CC BY 4.0 and the evaluator code under
Apache-2.0. Changes made: each instruction is split into its own task with a rendered
`instruction.md`; no instruction, constraint, checker or judge prompt is modified.
