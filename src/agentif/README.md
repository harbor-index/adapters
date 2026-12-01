## AgentIF → Harbor Adapter

## Overview

This adapter turns [AgentIF](https://github.com/THU-KEG/AgentIF) into Harbor tasks. AgentIF measures
whether an LLM follows the instructions in long, real agentic system prompts (tool specs, output
formats, conditional rules, examples).

- **Tasks:** 707, one per record of upstream `data/eval.json` at commit
  [`1a117691`](https://github.com/THU-KEG/AgentIF/tree/1a117691c518b88376dddf80e227ea8a4b3ec0b3).
  Nothing is excluded. The 15 records that are exact duplicates upstream stay in, because upstream
  scores them too.
- **Content:** 50 real-world agentic applications (52 distinct agent names), 8,561 constraints (about 12 per instruction, up to 152). 178
  instructions are in Chinese, the rest in English. Prompts average about 1k words (max about 7k).
- **Grading:** upstream's evaluator, unchanged: 4,495 code-check steps and 8,105 LLM-judge steps
  (`gpt-5.6-luna`). 66 instructions are code-checked only.
- **License:** data CC BY 4.0, code Apache-2.0 (both kept in every task's `tests/`).
- **Main adaptation:** each instruction becomes a task whose reply is written to
  `/workspace/response.txt`. The `agentif-direct` agent reproduces AgentIF's own single-request
  setting; CLI agents work from a rendered `instruction.md`.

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
  sha256, or takes a local checkout via `--source`. Task ids `agentif-000` … `agentif-706` follow
  the pinned file order (upstream `id` is missing on 178 records and not unique).
- **Unmodified upstream evaluator.** `code4eval/1.evaluation_api.py`, `model.py` and `cache.py` are
  vendored byte-for-byte (hash-checked by `tests/test_upstream_pins.py`) and copied into each task's
  `tests/`. `tests/agentif_verify.py` only loads the reply, calls upstream `process_item` with the
  pinned judge settings, and writes rewards.
- **Separate verifier.** `[verifier].environment_mode = "separate"`: constraints, judge prompts and
  checker code live only in the verifier image. The agent's reply reaches it as the declared artifact
  `/workspace/response.txt`.
- **Judge failures are errors, not scores.** If the judge fails on any constraint (no reply, an
  unparsable reply, an aborted item, or the endpoint down after upstream's 10 retries), the verifier
  writes no reward and exits 3, so Harbor records an error. A task with LLM-judged constraints
  and no `OPENAI_API_KEY` errors the same way.
- **Rewards.** `reward.json` holds `reward` (that instruction's ISR: 1 if it has at least one scored
  constraint and all pass), `csr` (that instruction's constraint pass rate), `isr_applicable`
  (0 when no constraint was scored) and `prediction_null` (empty or missing reply). The full upstream
  per-constraint result goes to `verifier/agentif_result.json`.
- **Official pooled metrics.** `uv run agentif-aggregate jobs/<job>` feeds every task's upstream
  result to upstream `compute_accuracy` and prints the official pooled CSR/ISR (plus upstream's
  breakdowns), and separately Harbor's mean task reward. A job with any errored or missing trial
  is reported as incomplete.
- **`agentif-direct` agent** (`src/agentif/direct_agent.py`). It reproduces AgentIF's prediction
  stage. It takes an upstream model config (`configs/<model>.yaml`) and a mode, builds the arguments
  upstream `batch_eval.py` builds, and calls upstream `process_single_entry` unchanged. So the
  messages, sampling parameters, thinking switch, `extra_body`, system-prompt prefix, retries and
  `</think>` handling are all upstream's. It runs on the Harbor host and uploads the reply into the
  task. As upstream does, a request that still fails after retries is scored as the empty reply,
  except auth/billing/quota errors, which raise (upstream aborts the run on those).
- **CLI agents** (Codex, Claude Code, ...) read `instruction.md`: a short wrapper asking for the
  assistant's next reply in `/workspace/response.txt`, followed by every message verbatim. The raw
  messages are also at `/opt/agentif/messages.json`.

## Generated Task Structure

```
agentif-NNN/
├── task.toml                  # name thu-keg/agentif-NNN, separate verifier, artifact, judge env
├── instruction.md             # wrapper + the conversation, message text verbatim
├── environment/
│   ├── Dockerfile             # python:3.12-slim (digest-pinned), copies messages.json
│   └── messages.json          # upstream `input`, unchanged -> /opt/agentif/messages.json
├── solution/
│   └── solve.sh               # writes the oracle reply, or exits 1 if none exists yet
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
# Oracle (see Notes & Caveats: only 4 tasks have an oracle reply so far)
harbor run -c src/agentif/run_agentif.yaml

# AgentIF's own setting: one request per instruction through agentif-direct.
# Edit model_config/mode in the YAML first. MODEL_API_KEY is the model's key, OPENAI_API_KEY the judge's.
export MODEL_API_KEY=... OPENAI_API_KEY=...
PYTHONPATH=src/agentif/src uv run --project src/agentif harbor run -c src/agentif/run_agentif_direct.yaml

# A CLI agent
harbor run -p datasets/agentif -a codex -m openai/<model>

# Official pooled CSR / ISR for a finished job
uv run --project src/agentif agentif-aggregate jobs/<job-dir>
```

Every task with LLM-judged constraints calls the judge in the verifier. Set `OPENAI_API_KEY` (and
`OPENAI_BASE_URL` for a gateway) on the Harbor host; Harbor passes them to the verifier only.

## Usage: Create Task Directories

```bash
cd src/agentif
uv sync
uv run agentif --output-dir ../../datasets/agentif                 # all 707 tasks
uv run agentif --output-dir ../../datasets/agentif --limit 10      # first 10
uv run agentif --output-dir ../../datasets/agentif --task-ids agentif-160 agentif-401
uv run agentif --source /path/to/AgentIF --output-dir ../../datasets/agentif --overwrite
uv run agentif --split parity --output-dir ../../datasets/agentif-parity   # fixed 20-task subset
uv run agentif --split parity --export-eval-json /path/to/AgentIF/data/parity/eval.json  # same 20, upstream format
```

Generation takes a few seconds and is byte-for-byte deterministic. `--split full` (the default)
always generates all 707 tasks; the parity subset is an extra view, not a replacement.

## Comparison with Original Benchmark (Parity)

Parity has **not been run yet**. The plan below is waiting for team approval, and nothing paid has been spent.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| agentif-direct@1.0.0 | TBD (dated id) | CSR | 3 | 707 (100%) | pending | pending |
| agentif-direct@1.0.0 | TBD (dated id) | ISR | 3 | 707 (100%) | pending | pending |

Proposed plan:

1. **Verifier parity on frozen replies (done, free).** All 707 instructions, scored with the
   upstream CLI and with the Harbor verifier against the same mocked judge: 0 mismatches over 8,561
   constraints, and identical pooled CSR (4082/7734) and ISR (19/707). Agent requests were also
   compared byte-for-byte with upstream's prediction stage for 5 upstream configs and modes.
   Evidence and tests: `tests/test_verifier_equivalence.py`, `tests/test_direct_agent.py`,
   `tests/evidence/`.
2. **Model parity (needs approval).** Same upstream model config and mode on both sides, full 707
   instructions, judge `gpt-5.6-luna` with upstream settings, 3 runs per side, run in alternation
   (1 + 1 first, then the rest). Report pooled CSR and ISR as mean ± sample SEM, with matching by
   range overlap.
   - Original side: upstream `bash run.sh --models <config>` at `1a117691`, but with the judge
     config's `num_workers: 1`. With more workers, upstream's worker processes race on one pickle
     cache file and silently record successful judge calls as `judge_null` (see Notes & Caveats).
   - Harbor side: `run_agentif_direct.yaml` with the same config and mode, then `agentif-aggregate`.

**Sanity subset (`--split parity`, 20 tasks).** Used for the 5-10 task sanity stage before full runs,
or as the parity set if the team prefers a subset. Fixed quotas per stratum, picked by
sha256(`agentif-parity:<task id>`) order, with distinct agent applications preferred. Selection
uses only the pinned data. AgentIF has no English multi-turn or non-English code-only instructions,
so those strata don't exist.

| Stratum | Tasks |
|---|---|
| has condition-only constraints (152 constraints) | `agentif-524` |
| en, LLM-judged, single-turn (8) | `agentif-128`, `-138`, `-242`, `-250`, `-256`, `-355`, `-465`, `-476` |
| zh, LLM-judged, multi-turn (5) | `agentif-009`, `-642`, `-664`, `-695`, `-702` |
| zh, LLM-judged, single-turn (3) | `agentif-014`, `-022`, `-046` |
| en, code-only (3) | `agentif-158`, `-283`, `-285` |

**Reproduction.** `<config>` is an upstream API model config (`configs/<config>.yaml`) and `<mode>`
one of its modes; both sides use the same pair.

Original side (Linux; Python 3.12):

```bash
git clone https://github.com/THU-KEG/AgentIF.git && cd AgentIF
git checkout 1a117691c518b88376dddf80e227ea8a4b3ec0b3
pip install -r requirements.txt
# Same judge settings, one worker (avoids the judge-cache race). Only `name` and `num_workers` change.
sed -e 's/^name: gpt-5.6-luna /name: gpt-5.6-luna-w1 /' -e 's/^num_workers: 8 /num_workers: 1 /' \
    judge_configs/gpt-5.6-luna.yaml > judge_configs/gpt-5.6-luna-w1.yaml
export OPENAI_API_KEY=...   # judge
export MODEL_API_KEY=...    # model under test (api_key_env in the config)
# Sanity stage: the same 20 tasks the adapter generates with --split parity
(cd /path/to/adapters/src/agentif && uv run agentif --split parity --export-eval-json "$OLDPWD/data/parity/eval.json")
bash run.sh --models <config> --judge gpt-5.6-luna-w1 --repeats 1 --input-dir data/parity --results-root results_parity
# Full runs (re-running with a higher --repeats continues from finished runs)
bash run.sh --models <config> --judge gpt-5.6-luna-w1 --repeats 1
bash run.sh --models <config> --judge gpt-5.6-luna-w1 --repeats 3
cat results/summary.md      # per-run CSR / ISR in results/scores/<config>__<mode>/run<N>_gpt-5.6-luna-w1/eval/accuracy.json
```

Harbor side (from the adapters repository root):

```bash
(cd src/agentif && uv sync \
  && uv run agentif --split parity --output-dir ../../datasets/agentif-parity \
  && uv run agentif --output-dir ../../datasets/agentif)
# In src/agentif/run_agentif_direct.yaml set model_config: /path/to/AgentIF/configs/<config>.yaml,
# mode: <mode>, and the dataset path (datasets/agentif-parity for the sanity stage).
export OPENAI_API_KEY=... MODEL_API_KEY=...
PYTHONPATH=src/agentif/src uv run --project src/agentif \
  harbor run -y -c src/agentif/run_agentif_direct.yaml --job-name agentif-direct-run1
uv run --project src/agentif agentif-aggregate jobs/agentif-direct-run1 \
  --json jobs/agentif-direct-run1/agentif_summary.json            # add --expected 20 for the subset
```

Report the `official_pooled` CSR and ISR of each run (not Harbor's mean task reward), and re-run
any errored trial in the same job before aggregating.

## Notes & Caveats

- **Oracle coverage: 66/707 (every code-checked task).** AgentIF ships no reference replies.
  `oracle/responses.json` has replies for all 66 code-checked instructions (built and documented by
  `oracle/build_code_only.py`, see `oracle/README.md`). Harbor's oracle scores 66/66 on them (Harbor
  0.27.0, Docker, no judge key; pooled CSR 253/253, ISR 66/66; `tests/evidence/harbor_oracle_codeonly.json`).
  Every other task's `solve.sh` exits 1, so a missing oracle never passes. The remaining 641 tasks
  all have LLM-judged constraints; their oracle replies need the paid judge to validate. Because that judge runs at temperature 1 (the
  only temperature `gpt-5.6-luna` accepts), a correct reply can still be judged differently from
  run to run, so a deterministic 100% oracle is not possible without replacing the judge. Oracle
  evidence for those tasks will be reported as pass rates over repeated judge runs, kept separate
  from model results.
- **Deviation: judge failures.** Upstream drops constraints the judge failed on (`judge_null`,
  `judge_unparsed`, `not_evaluated`) from both numerator and denominator. Here they end the trial
  as an error, so a Harbor job never silently loses them. Re-run errored trials, then aggregate.
- **Upstream quirk kept as-is: condition-only constraints.** 12 constraints, all in the Cline
  prompts (`agentif-518` … `-527`) and all about `execute_command`'s `requires_approval` value, have
  only an `llm_conditional_check` ("Does the model call execute_command?"). When the condition
  holds, upstream has no scoring step left and applies its YES/NO parsing to the model's *reply*:
  "YES" anywhere passes, otherwise "NO" anywhere fails (case-sensitive substrings, so "NOTE" fails),
  otherwise `judge_unparsed`, which is excluded. So the `requires_approval` value itself is never
  checked; these constraints give false passes, false fails, or no score depending on incidental
  text. The verifier scores them exactly like upstream and does not treat that `judge_unparsed`
  as a judge failure. `tests/test_constraint_integrity.py` demonstrates each case.
- **Upstream bug: judge-cache race.** `Cache.save_cache` (upstream `code4eval/cache.py`) locks the
  write of the shared pickle file but not the read before it, and the write truncates the file
  first. With several worker processes, a worker reads a half-written file and raises ("pickle data
  was truncated" / "Ran out of input"). `llm_checker` catches that and records the constraint as
  `judge_null`, which is then excluded, even though the judge answered. Reproduced with upstream's
  own `Cache` class (8 writers: truncated-pickle errors, 1 writer: none) and with the full upstream
  evaluator and a mocked judge (`num_workers: 8` drops constraints, every drop matching a cache error
  in the log; `num_workers: 1` drops none): `tests/test_judge_cache_race.py`,
  `tests/evidence/judge_cache_race.json`. Workaround without changing upstream code: run the
  upstream judge with `num_workers: 1`. Harbor is not affected (one process and cache per task).
- **Code checks on judge output.** 677 constraints run an LLM step whose *output* is then checked
  by code (e.g. the judge extracts names into a Python list and the checker `eval`s it, as in
  `agentif-570` … `-579` constraint 3). If the judge's output is not in the expected form, the
  checker raises and upstream records `code_error`, which is excluded from scoring. That is
  upstream behavior and is kept; `code_error` counts are reported per task (`agentif_result.json`)
  and pooled (`agentif-aggregate`). Whether such cases should instead count as evaluation errors is
  an open question for the team.
- **Constraint accounting.** Every constraint is either scored or excluded for a recorded reason
  (`condition_not_met`, `code_error`, or the data-driven condition-only `judge_unparsed`); judge
  failures never get this far because they end the trial. On the frozen-reply run with the mocked
  judge, 8,561 = 7,734 scored + 813 condition not met + 10 code errors + 4 condition-only unparsed
  (`tests/evidence/verifier_equivalence_yesno.json`). Real counts depend on the replies and the judge.
- **Upstream needs `fork`.** The evaluator's worker processes read a module-level `args` set under
  `__main__`. That works on Linux (`fork`) but not with macOS's default `spawn`. Run the upstream
  side on Linux (the tests force `fork` through `tests/run_upstream_cli.py`).
- **Empty replies.** As upstream does, a missing or empty reply is scored as the empty reply
  (`prediction_null = 1`), not as an error. 11 routing tasks (`agentif-158` … `-168`) accept an
  empty reply by design ("If you're not confident, return an empty response").
- **Reply post-processing.** Upstream strips every model reply before scoring, so the verifier strips
  `response.txt` too. No other post-processing is added.
- **Harbor ISR vs official ISR.** Harbor's job score is the mean of per-task `reward` over scored
  trials. It equals the official pooled ISR only when every task has `isr_applicable = 1` and no
  trial errored. Always report the `agentif-aggregate` numbers as AgentIF results.
- **CLI agents measure a different setting.** Their own system prompts, tools and multi-step loops
  sit between the model and the conversation, so their scores are not comparable to the AgentIF
  leaderboard. The `instruction.md` wrapper adds one paragraph in English, including for the 178
  Chinese instructions.
- **Code-only tasks without a judge key.** Upstream constructs a judge client for every instruction,
  and the OpenAI SDK rejects an empty key. For tasks with only code checks, the verifier passes a
  placeholder key; no judge request can be made for them.

## Installation / Prerequisites

- Docker
- Harbor 0.27.0 (`uv tool install harbor==0.27.0`)
- Python 3.12+ and `uv`
- A judge key for tasks with LLM-judged constraints (`OPENAI_API_KEY`, optional `OPENAI_BASE_URL`)
- For `agentif-direct`: a checkout of THU-KEG/AgentIF at `1a117691` (for `configs/`) and the model's key

Tests (`cd src/agentif && uv run pytest`) need the pinned `eval.json` (downloaded on first use, or
`AGENTIF_SOURCE=/path/to/AgentIF`). The agent request test also needs
`AGENTIF_UPSTREAM_DIR=/path/to/AgentIF`. All tests use local mock servers; none call a paid API.

## Troubleshooting

- **`RewardFileNotFoundError` on a trial.** Check `verifier/agentif_result.json`: `judge_key_missing`
  (export `OPENAI_API_KEY`), `judge_unavailable` (the endpoint failed 10 times), or `judge_error`
  (the judge returned nothing or no YES/NO on a constraint). Re-run the trial.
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
