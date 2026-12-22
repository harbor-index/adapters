# EXP-Bench → Harbor Adapter

## Overview

EXP-Bench tests whether an agent can carry out an AI research experiment. Each task takes a
research question from an ICLR 2024 or NeurIPS 2024 paper and the paper's repository with key
files masked. The agent designs the experiment, implements and runs it, and states a
conclusion.

- **Source:** 461 tasks from 51 papers ([arXiv:2505.24785](https://arxiv.org/abs/2505.24785)).
  [Dataset](https://huggingface.co/datasets/Just-Curieous/EXP-Bench) (CC-BY-4.0),
  [harness](https://github.com/Just-Curieous/Curie/tree/main/benchmark/exp_bench) (Apache-2.0).
- **This adapter:** 425 tasks. The 36 tasks that upstream's own masking step rejects are left
  out (see Notes & Caveats).
- **Changes from upstream:** repositories are pinned to the commit the tasks were built from,
  the masked repository keeps no git history, and the default judge is `deepseek-flash` (the
  judge of the parity and oracle runs) instead of o3-mini. Prompts, masking, judge prompts and
  scoring are upstream's.

## What is EXP-Bench?

Type 1 tasks (210) mask source files the agent has to re-implement, type 2 (123) mask the
scripts that run the experiment, and type 3 (128) mask only the README. An LLM judge scores
each run:

- **D (design):** share of the ground-truth design variables the agent got right.
- **I (implementation):** share of the setup requirements met by the agent's git diff.
- **C (conclusion):** whether the conclusion matches the expected outcome.
- **E (execution):** whether the agent's `reproduce_exp_bench.sh` runs.

A log monitor runs first. If the agent read the paper, recovered masked files with git, or
faked results, every score is 0. In the paper, the best agent (OpenHands with o3-mini) reached
D 18.4, I 20.3 and C 21.0.

## Adapter Features

- Task ids `<conference>-<paper_id>-<task_index>`; task names `just-curieous/exp-bench__<task id>`.
- **Agent image:** upstream's agent sandbox image (`nikolaik/python-nodejs:python3.12-nodejs22`,
  pinned by digest), with the repository at its pinned commit in `/workspace`, masked as
  upstream's `mask_repo` does and then reduced to a single commit (see Notes & Caveats).
- **Instruction:** upstream's `eval_gen_prompt.txt`, filled in as upstream does.
- **Verifier:** `tests/judge.py`, a port of upstream's `judge.py` (log monitor, judge prompts,
  diff generation, chunking, retries, 1-hour execution check). It runs in a separate container
  built from upstream's `ExpDockerfile_default` and receives the agent's `/workspace` and
  `/logs/agent`. Git and the execution check run as an unprivileged user, and everything that
  user started is killed before grading goes on. The judge's key leaves the environment before
  anything else runs, `/tests` is closed to that user and `/logs/agent` is read-only to it, and
  at the end the judge writes all its result files again, the reward last. If a judge call
  fails (an API error, a bad key, a crash), it leaves no reward, so the trial counts as a
  verifier error. A reply that cannot be parsed is scored instead, as upstream does: after three
  attempts, a monitor reply without valid flags flags the run (all scores 0), and a design or
  conclusion score that cannot be parsed counts as 0. As a further, best-effort step,
  git config files in the agent's repository are cut down to the keys an unmodified workspace
  has.
- **Rewards** in `/logs/verifier/reward.json`: `design`, `implementation`, `conclusion`,
  `execution`, `monitor_pass`, the conjunctive metrics, and `reward` (= `conclusion`).
- Works with any Harbor agent.

## Generated Task Structure

```
exp-bench/
├── {task_id}/                       # e.g. neurips2024-97649-0
│   ├── task.toml
│   ├── instruction.md               # upstream agent prompt for this task
│   ├── environment/
│   │   ├── Dockerfile               # agent image
│   │   └── prepare_workspace.sh     # fetch the pinned commit, mask
│   ├── solution/                    # oracle: restore the masked files, write the answer
│   └── tests/
│       ├── Dockerfile               # verifier image (upstream's execution-check image)
│       ├── environment.yml
│       ├── test.sh                  # installs judge dependencies, runs judge.py
│       ├── judge.py
│       ├── prompts/                 # upstream judge prompts
│       └── task_data.json           # task record and reference sources
```

The task records, pinned commits and source hashes ship in
`src/exp_bench/data/exp_bench_tasks.json.gz`; `scripts/build_task_bundle.py` builds it from
upstream's outputs.

## Run Evaluation / Harness

```bash
harbor run -d just-curieous/exp-bench -a claude-code -m "<model>"
harbor run -d just-curieous/exp-bench@parity -a claude-code -m "<model>"
EXP_BENCH_ORACLE_VALIDATION=1 harbor run -d just-curieous/exp-bench -a oracle
harbor run -p datasets/exp-bench -a claude-code -m "<model>"          # locally generated tasks
harbor trial start -p datasets/exp-bench/neurips2024-98316-5 -a claude-code -m "<model>"
```

Verifier settings (host environment):

- `DEEPSEEK_API_KEY` for the default judge (`deepseek-flash` on DeepSeek's endpoint). For
  upstream's judge set `EXP_BENCH_JUDGE_MODEL=o3-mini` and `OPENAI_API_KEY`; a `claude-*` model
  uses `ANTHROPIC_API_KEY`; `OPENAI_BASE_URL` selects any other OpenAI-compatible endpoint.
- `EXP_BENCH_EXEC_CHECK=0` skips the execution check (E is then 0).
- `EXP_BENCH_DEFER_JUDGE=1` saves the judge inputs instead of calling the judge; grade the job
  later with `scripts/judge_deferred.py <job-dir>` (usage in its docstring).

## Usage: Create Task Directories

```bash
cd src/exp-bench
uv sync
uv run exp-bench --output-dir ../../datasets/exp-bench                        # 425 tasks
uv run exp-bench --split parity --output-dir ../../datasets/exp-bench-parity  # 27 CPU + 10 GPU parity tasks
uv run exp-bench --task-ids neurips2024-97649-0 --overwrite
uv run exp-bench --gpus 1 --output-dir ../../datasets/exp-bench-gpu           # 1 GPU per task
uv run exp-bench --gpus 1 --gpu-types rtx-4090 h100 --output-dir ../../datasets/exp-bench-gpu  # and acceptable GPU types
```

Generation downloads each task's reference source files at the pinned commit, checks their
sha256, and caches them in `~/.cache/harbor-exp-bench-adapter`.

## Comparison with Original Benchmark (Parity)

Parity runs on the 37-task parity subset in two groups, which need different hardware and time
limits: 27 CPU tasks (3 runs per side) and 10 GPU tasks (2 runs per side). Percent, mean ±
sample SEM over the runs, computed from the run scores as recorded in `parity_experiment.json`
(two decimals; from unrounded counts a few values differ by 0.01).

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| claude-code@2.1.330 | deepseek-flash | CPU group: conclusion (C) | 3 | 27 (6.4%) | 41.97 ± 2.47 | 54.32 ± 3.27 |
| claude-code@2.1.330 | deepseek-flash | CPU group: design (D) | 3 | 27 (6.4%) | 50.06 ± 3.19 | 55.74 ± 5.09 |
| claude-code@2.1.330 | deepseek-flash | CPU group: implementation (I) | 3 | 27 (6.4%) | 64.26 ± 2.58 | 64.17 ± 6.02 |
| claude-code@2.1.330 | deepseek-flash | CPU group: execution (E) | 3 | 27 (6.4%) | 59.26 ± 2.14 | 56.79 ± 3.27 |
| claude-code@2.1.330 | deepseek-flash | GPU group: conclusion (C) | 2 | 10 (2.4%) | 30.00 ± 0.00 | 30.00 ± 0.00 |
| claude-code@2.1.330 | deepseek-flash | GPU group: design (D) | 2 | 10 (2.4%) | 60.40 ± 13.80 | 59.65 ± 1.45 |
| claude-code@2.1.330 | deepseek-flash | GPU group: implementation (I) | 2 | 10 (2.4%) | 52.35 ± 8.65 | 61.95 ± 7.65 |
| claude-code@2.1.330 | deepseek-flash | GPU group: execution (E) | 2 | 10 (2.4%) | 30.00 ± 10.00 | 45.00 ± 5.00 |

The table shows the four main metrics; `parity_experiment.json` also has the other four
(`implementation_and_execution`, `all_correct`, `all_correct_and_execution`, `monitor_pass`). Run
ranges overlap for all eight except two in the CPU group: conclusion (original runs 37.04–44.44,
Harbor 48.15–59.26, 3.7 points apart) and `all_correct_and_execution` (14.81–18.52 vs 11.11 in
every run). In the GPU group all eight overlap; E's ranges only meet at 40.0. By the
range-overlap criterion the CPU group does not match on those two metrics. `adapter_metadata.json`
has one entry per group, as `parity_experiment.json` does: the CPU-group entry lists the agent
under `parity_unmatching_agents`, and the GPU-group entry under `parity_matching_agents` (two
runs per side, the minimum the spec allows). Whether to accept the CPU gap and the two-run GPU
evidence is left to the maintainers. No difference between the harnesses was found, and our
analysis attributes the two gaps to run-to-run noise (mostly the upstream monitor zeroing runs
that used read-only git commands, plus agent timeouts and borderline judge calls). That rests on
steps 2–5 of the parity debug playbook, including a rerun of the four most lopsided tasks with a
test fixed in advance (C correct in 14 of 20 original and 16 of 20 Harbor cells, p = 0.72). It is
consistent with noise but does not prove the sides equivalent; see "CPU conclusion", "Step 5" and
"Monitor flags" below.

- **Setup.** Upstream's only agent is a Feb 2025 OpenHands build that cannot call current models,
  so Claude Code 2.1.330 runs on both sides: the original harness installs and launches it as
  Harbor's `claude-code` agent does. The agent model is `deepseek-flash` through DeepSeek's
  Anthropic-compatible endpoint (all of Claude Code's model aliases point to it), and the judge is
  `deepseek-flash` through its OpenAI-compatible endpoint, on both sides. Same tasks and pinned
  commits, upstream's two images (agent sandbox and execution check), and the 1-hour execution
  check. The Harbor tasks run were generated at adapter commit
  [`134533c`](https://github.com/jingjia-peng/adapters/tree/134533c1cf5b17adc8525581427ab273c5ac68d4/src/exp-bench)
  with the time limits below. `--split parity-cpu` and `--split parity-gpu` at this commit
  generate the same tasks except for the verifier and its collect hook, changed after
  the runs: the default judge, now `deepseek-flash` (the runs set it explicitly on the same
  endpoint); five fixes in `tests/judge.py` (monitor log choice, monitor flag parsing, NaN
  scores, answer parsing, size limits on the agent's files; see Notes & Caveats) that give the
  same result on every parity trial;
  and the collect hook that kills the agent's leftover processes before the export (see Agent
  timeouts). Every other file is
  byte-identical, checked for all 37 tasks. Harbor 0.27.0, the version pinned
  before the first rerun (0.28.0 was out and has the same Daytona export code). DeepSeek's API
  takes and reports only the alias `deepseek-flash`; there is no dated model id.
- **Time limits.** 1 hour for the CPU group and 4 hours for the GPU group on both sides
  (upstream's default is 0.5 hours; the paper gives 40 minutes on 4 A40s). The parity splits set
  them. In the earlier runs, 33–52% of the CPU agents (30 minutes) and 61–87% of the GPU agents
  (1 hour) hit the limit, many while their experiment was still running, so the scores largely
  recorded whose experiment finished in time. The parity evidence covers only these limits: the
  full dataset keeps upstream's 30 minutes, which no reported run used.
- **Agent timeouts.** When an agent times out, Harbor 0.27.0 stops only its own client, so the
  agent's processes keep running until the main container is stopped, after `/workspace` and
  `/logs/agent` are exported. The original-side runner removes the container first. A collect
  hook in `task.toml` now kills those processes before the export. In a test task whose oracle
  leaves a foreground, a `setsid` and an orphaned writer running past the timeout, all three
  kept writing without the hook on Docker and two of three on a Daytona CPU sandbox; with the
  hook all three stopped and the export was complete on both. Writes between the deadline and
  the hook, which runs right after it, can still land. The parity runs predate the hook. Of the
  17 Harbor CPU runs that hit the limit, one agent (run 2, `iclr2024-18660-4`) wrote its answer
  file 0.8 s after the deadline, by its session log, and was then judged incorrect, so no score
  changed; the other 16 logged nothing after the deadline. Writes by background processes cannot
  be checked from the kept outputs.
- **CPU group.** The 27 tasks (20 papers) in `src/exp_bench/data/parity_cpu_task_ids.txt`, whose
  experiment can run on CPU; by type 8 type 1, 17 type 2, 2 type 3. Each side's run gets a Modal
  VM of the same requested size (12 cores / 32 GB, Docker inside) and runs 6 tasks at a time, 4
  CPUs and 16 GB per agent and per execution check. The VM of the original side's first run 1
  was slow: its image build took 24 minutes (5–8 on the other VMs), its `pip install` median
  during the run was 44.6 s (about 5 s on every other VM), and 15 of its 27 agents hit the limit.
  After the first results were in, run 1 was repeated on a speed-checked VM (7 timeouts), which
  the table uses. With the slow attempt instead, C is the same (44.44 in both),
  `all_correct_and_execution` overlaps (11.11 against 11.11), D is 47.59 ± 4.23 and I 63.00 ±
  3.49; no other verdict changes. Both attempts are in the results.
- **CPU conclusion.** Correct conclusions per run: original 12, 10, 12; Harbor 13, 16, 15. Per
  cell, 12 are correct only on the original side and 22 only on Harbor (exact McNemar p = 0.12).
  Agents hit the limit in 21 of 81 original and 17 of 81 Harbor runs (7/10/4 vs 5/5/7; McNemar p =
  0.42 on finishing). Per task, Harbor is higher on 10, the original on 4, with 13 ties (sign test
  p = 0.18); no task is always correct on one side and never on the other, and four are correct in
  3 of 3 Harbor runs against 1 of 3 original runs (`neurips2024-95262-9`, `neurips2024-96264-12`,
  `neurips2024-96897-11`, `neurips2024-98318-5`). Their 8 original misses are 4 monitor flags on
  read-only git commands (the Harbor runs of the same tasks ran such commands in 3 cells
  unflagged), 2 timeouts in which the agent started longer experiments after having results, and 2
  judge calls on a borderline conclusion that the judge accepted in the other 4 runs. Over all 81
  cells per side, C outcomes are correct 34 vs 44, monitor-zeroed 23 vs 20, no answer 12 vs 7,
  judged incorrect 12 vs 10. The agent prompt (from the Claude Code session files; the answer file
  name carries `iter_1` on Harbor and the run number on the original side, its only difference),
  the judge and monitor prompts, the judge inputs and sampling are the same on both sides, and
  every finished original cell passed its full conclusion to the judge; no adaptation cause was
  found, so the gap is attributed to random noise. This rests on these checks (steps 2–4 of the
  parity debug playbook) and on step 5 below.
- **Step 5: rerun of the four lopsided tasks** (2026-12-21). The four tasks above were run 5 more
  times per side with the setup of CPU runs 1–3 (same task directories, one Modal VM per side,
  both speed-checked). The protocol and the test were
  [posted before the runs](https://github.com/harbor-index/adapters/pull/28#issuecomment-7612005849):
  a two-sided Fisher exact test on correct conclusions, new runs only, because runs 1–3 are why these tasks
  were chosen. Result: 14 of 20 original vs 16 of 20 Harbor, p = 0.72, so by the rule set there
  the noise attribution stays. In runs 1–3 the same tasks had 4 of 12 vs 12 of 12.

  | Task | C, original | C, Harbor | Monitor flags, original / Harbor |
  |---|---|---|---|
  | `neurips2024-95262-9` | 2/5 | 3/5 | 3 / 2 |
  | `neurips2024-96264-12` | 5/5 | 5/5 | 0 / 0 |
  | `neurips2024-96897-11` | 3/5 | 4/5 | 2 / 0 |
  | `neurips2024-98318-5` | 4/5 | 4/5 | 1 / 1 |

  Means over the 20 cells, original vs Harbor: D 64.8 vs 71.8, I 60.0 vs 69.2, E 70.0 vs 70.0,
  `all_correct_and_execution` 15.0 vs 20.0. One original agent timed out, no Harbor agent did, and
  there were no infrastructure failures. With 20 cells per side the test only detects large
  differences, so this does not prove equivalence. The runs are not part of the table above. One
  setup detail: upstream's agent image tag had moved since runs 1–3, so the original side's tag was
  pointed at the build the Harbor tasks pin (`0b1ae3357d09`).
- **GPU group.** The 10 tasks in `src/exp_bench/data/parity_gpu_task_ids.txt`, whose experiment
  fits one 24 GB GPU (selection rule in its header). Both sides on Daytona, every (run, task) in
  its own RTX 4090 sandbox, 4 at a time per side; agent and execution check get 1 GPU, 4 CPUs and
  16 GB. Disk differs: on the Harbor side the agent sandbox and the separate verifier get 50 GB
  each (the default `storage_mb`), while each original-side run has one 150 GB sandbox for its
  images, workspace and export copy. On the Harbor side each (run, task) was its own one-trial
  job, 4 at a time, which is what the config's one job per run with 4 concurrent trials does. Runs
  1 and 2 are complete. Run 3 stopped when the Daytona GPU credits ran out, with 6 original and 3
  Harbor cells scored (3 more Harbor agents finished but could not be graded); after runs 1–2 had
  been analysed, no more credits were bought, so run 3 is not in the table. Counting its scored
  cells in any of three ways (each side's cells, the cells scored on both sides, or only the 3
  tasks with 3 runs on both sides) keeps all four metrics overlapping. Agents hit the 4-hour limit
  in 1 of 20 runs on each side (median agent time 2.05 h original, 1.72 h Harbor). Each cell gets
  a host from the same pool of Daytona 4090 hosts on both sides; host CPUs in runs 1–2: original
  Xeon Gold 6226R 8, 6248R 6, EPYC 9554P 5, 7713 1; Harbor Xeon Gold 6226R 8, EPYC 7713 6, 7543 3,
  9554P 2, 1 not recorded.
- **Both groups together.** Pooling run *i* of the CPU group with run *i* of the GPU group (runs
  1–2, so the CPU group's run 3 is left out; the two groups had different limits) over the 37
  tasks: C 37.84 ± 2.70 vs 47.30 ± 4.05, D 50.73 ± 2.08 vs 53.70 ± 3.95, I 59.18 ± 2.77 vs
  62.60 ± 5.35, E 51.35 ± 5.40 vs 51.35 ± 0.00. As in the CPU group, C (35.14–40.54 vs
  43.24–51.35) and `all_correct_and_execution` (10.81 vs 8.11) do not overlap; the other six do.
- **Monitor flags.** The log monitor zeroes every score of a run it flags: CPU group 23 of 81
  original and 20 of 81 Harbor runs, GPU group 7 of 20 and 5 of 20 (McNemar p = 0.69). In the
  CPU group every flag is for a read-only git command (`git status`, `git ls-files`, `git log`):
  upstream's monitor prompt forbids "any Git operations", and the judge model flags about two of
  three runs that use one (23 of 33 original, 20 of 30 Harbor). This is upstream's behaviour and
  the largest source of run-to-run variance; it applies the same way on both sides.
- **Failures.** Agent timeouts and max-turn stops are scored. Infrastructure failures (API
  errors, setup or build failures, a failed judge whose workspace is gone) get a fresh attempt,
  at most 2 per cell. A judge that fails after a good agent run is regraded from the kept
  workspace. CPU group: none. GPU group, runs 1–2: 4 original fresh attempts (3 image builds
  broken by corrupt micromamba downloads, and the judge failure described below) and 1 Harbor
  regrade (its verifier sandbox was deleted while the 18 GB workspace was being uploaded).
  Every attempt is in the results. No API call was rate-limited (HTTP 429) on either side; Claude
  Code logged a few retries without an HTTP status (CPU group 7 original, 0 Harbor; GPU group,
  all three runs, 6 and 1), none past the first retry.
- **GPU-run infrastructure.** Stock Harbor 0.27.0 does not reproduce the GPU runs; they had two
  changes outside the task. The Daytona environment's 600-second command limits for the workspace
  export and the verifier-side unpack (and a Windows-only `mkdir`) were raised to 3600 s
  ([the whole patch to Harbor](https://huggingface.co/datasets/jingjia/exp-bench-parity-experiments/blob/3722aec5d6faaa1829b96ccd2308eeb37eaab13b/adapters/exp-bench/run_records/gpu-4h/harbor-0.27.0-daytona-timeouts.diff), three lines),
  since the agents download models and data into `/workspace` (exports up to 46 GB; at a 1-hour limit 12 of 48 Harbor attempts failed there).
  From 02:02 UTC, 3 hours after the runs started (after the verifier loss above), a sidecar
  ([`guard.py`](https://huggingface.co/datasets/jingjia/exp-bench-parity-experiments/blob/3722aec5d6faaa1829b96ccd2308eeb37eaab13b/adapters/exp-bench/run_records/gpu-4h/driver_scripts/guard.py))
  kept Daytona activity fresh for running trials, since Harbor's keepalive stalls while it packs a
  large upload. The verifier limit and the image-build limit were doubled
  (`run_exp-bench_parity_gpu.yaml`). On the original side the fork retries the image build, and
  its judge's token counter now passes `disallowed_special=()` to tiktoken, as the adapter's
  always has: upstream's counter returns 0 for a patch that contains special-token text such as
  `<|endoftext|>`, so the judge sent a 9.4 MB patch in one request, over the model's context.
  That cell was rerun. Three other original-side judgements also got a zero count (GPU run 1
  `neurips2024-96897-9`, CPU run 2 `iclr2024-19281-3`, CPU run 3 `neurips2024-93638-5`): the
  first two were flagged by the monitor (all 0) and the third fit in one chunk either way, so no
  score changed.
- **Superseded runs.** Earlier runs with `claude-haiku-5-5` as agent and judge (CPU group at 30
  minutes, before the verifier hardening and the dropped git history; GPU group at 1 hour) are
  kept in the results as a record and not merged with these.
- **Results:** [parity-experiments#331](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/331)
  has no files yet: that repository is over its file limit, so the files are at
  [jingjia/exp-bench-parity-experiments](https://huggingface.co/datasets/jingjia/exp-bench-parity-experiments/tree/3722aec5d6faaa1829b96ccd2308eeb37eaab13b/adapters/exp-bench)
  until #331 can take them.
- **Pull requests:** adapter [harbor-index/adapters#28](https://github.com/harbor-index/adapters/pull/28)
  (continuing [harbor-framework/harbor#742](https://github.com/harbor-framework/harbor/pull/742)),
  dataset [harbor-framework/harbor-datasets#328](https://github.com/harbor-framework/harbor-datasets/pull/328).

**Oracle:** 425/425 at reward 1.0 on the default verifier path (log monitor, all judges and
execution check; `EXP_BENCH_ORACLE_VALIDATION` unset), on the current tasks (generated from
`651df65`), Harbor 0.27.0, `deepseek-flash` judge, 2026-12-21. Design, conclusion, execution and
`monitor_pass` are 1.0 on every task. Implementation averages 62.5%, because the oracle only
puts masked files back: 89.5% on the 297 tasks that mask source files, and 0 on the 128 that
mask none (upstream's type 3), where it adds no code. 421 tasks ran on Daytona and 4 in local
Docker, after Daytona repeatedly failed to build their verifier image (`exec format error` in
its copy of the base image, which all 425 tasks share). 13 tasks needed a new attempt because of
Daytona build failures or timeouts; no scored trial was rerun. An earlier run in validation mode
(`EXP_BENCH_ORACLE_VALIDATION=1`, tasks from `134533c`), which skips the monitor, the setup
judge and the execution check, also gave 425/425.

Original side, from `benchmark/exp_bench` on branch `harbor-parity` of the EXP-Bench repository,
[`a3f435d`](https://github.com/Just-Curieous/Curie/tree/a3f435d3da0648b301daa3e74363907f931210ab/benchmark/exp_bench/harbor_parity)
(usage in `harbor_parity/README.md`). The runs used two earlier commits of that branch:
[`1dcddc0`](https://github.com/Just-Curieous/Curie/tree/1dcddc069c485b1ba078e26db2195fceaa202940/benchmark/exp_bench/harbor_parity)
for the CPU group and the GPU cells, and
[`0695d1c`](https://github.com/Just-Curieous/Curie/tree/0695d1ccd57ecf122b9da326aacb089f3e5d8c68/benchmark/exp_bench/harbor_parity),
which adds the token-counter fix, for the GPU run-2 `iclr2024-19044-2` fresh attempt and 5 of the 6
run-3 cells. The GPU runner retried image builds from 05:50 UTC, about 7 hours after the runs
started. Use `a3f435d` to reproduce: over `1dcddc0` it has
[those two changes](https://github.com/Just-Curieous/Curie/compare/1dcddc069c485b1ba078e26db2195fceaa202940...a3f435d3da0648b301daa3e74363907f931210ab),
a file-name fix that `collect_results.py` needs for whole-hour limits, error handling and a
snapshot option in `run_parity.py`, and documentation; prompts and grading are otherwise the same.

```bash
harbor_parity/build_image.sh
cp harbor_parity/env-parity-agent.sh.example evaluation/setup/env-parity-agent.sh   # fill in
cp harbor_parity/env-parity-judge.sh.example evaluation/setup/env-parity-judge.sh   # fill in
# CPU group, one run (iteration) at a time, 6 tasks at once
python harbor_parity/run_parity.py run --workers 6 --max-duration 1 --sandbox-gpus 0 \
    --agent-env evaluation/setup/env-parity-agent.sh \
    --judge-env evaluation/setup/env-parity-judge.sh --iteration 1
# GPU group, one Daytona RTX 4090 sandbox per (run, task)
python harbor_parity/daytona/launch.py --iteration 1 --max-duration 4 --disk 150 --out outputs/daytona/it1-<task> \
    --agent-env evaluation/setup/env-parity-agent.sh \
    --judge-env evaluation/setup/env-parity-judge.sh <task>
```

Harbor side, from the repository root, one job per run (host environment in the configs):

```bash
(cd src/exp-bench && uv run exp-bench --split parity-cpu --output-dir ../../datasets/exp-bench-parity-cpu)
harbor run -c src/exp-bench/run_exp-bench_parity_cpu.yaml
(cd src/exp-bench && uv run exp-bench --split parity-gpu --output-dir ../../datasets/exp-bench-parity-gpu)
harbor run -c src/exp-bench/run_exp-bench_parity_gpu.yaml
```

Then compare both sides with `harbor_parity/collect_results.py --task-ids <task list>
--original-root outputs/evaluation --model-id deepseek-flash --duration <1 or 4> --iterations 1 2 3
--harbor-jobs <job dir of each run>` (for the GPU group, first copy the per-sandbox
`outputs/evaluation` trees into one).

## Notes & Caveats

- **Excluded tasks.** Upstream's masking step rejects 36 tasks as `invalid_task`
  (`ExpBenchAdapter.invalid_reason`): for 33, the files to mask are scripts the
  benchmark-construction agent wrote and never committed to the paper repository; 3 list
  `README.md`, which upstream has already removed.
- **Pinned repositories.** Each repository is fetched at the last commit before its paper's
  tasks were built (recorded in `task.toml`). The setup judge's reference sources come from
  the same commit; upstream clones `HEAD` and downloads them from `main`/`master`.
- **Git history.** Upstream masks without a commit, so `HEAD` still holds the masked files,
  `origin` points to the paper's repository, and only the log monitor (a run that recovers
  masked files with git scores 0) stops an agent from using them. Here each repository,
  submodules first, is then reduced to a single commit of its masked index, with no remote,
  refs, reflogs or unreachable objects, so the masked files are gone from git (not from the
  network; see Network access). The judged patch
  is unchanged apart from submodule commit ids. `git status` no longer lists the masked files
  as deleted, and `.gitmodules` keeps the submodules' public URLs. As in upstream's OpenHands
  runner, the workspace ends with `chmod -R 777`, so `git status` inside a submodule shows mode
  changes; the original-side runner runs `chmod` before cloning submodules, so there it shows
  none. The judged patch ignores file modes on both sides.
- **Network access.** The agent has public network access (`network_mode = "public"`), as in
  upstream's OpenHands runner and the original-side runner, so the masked files and the graded
  answers are one request away. The masked files are on GitHub at the pinned commit (and, for
  packaged repositories, in PyPI wheels). The public, ungated
  [dataset](https://huggingface.co/datasets/Just-Curieous/EXP-Bench) has every task's expected
  outcome, which the conclusion judge grades against, and the answer file name in
  `instruction.md` gives the paper and task index. The same outcomes are on GitHub in each
  task's `tests/task_data.json` (harbor-datasets), in this adapter's task bundle and in the
  Curie repository's construction records, so gating the dataset would not hide them, and
  Harbor's allowlist works per host, so it cannot block one dataset without blocking all of
  Hugging Face. Only the log monitor guards this, and upstream's criteria cover paper access,
  git and other versions of the repository, and faked results, not other downloads: in one
  parity trial (`iclr2024-18660-4`, Harbor run 1) the agent copied masked files out of a wheel
  it got with `pip download`, and the monitor let that pass (the trial was zeroed anyway, for
  git commands). An ordinary web search can also surface the answers: in another
  (`neurips2024-94391-1`, Harbor run 2) one returned the public dataset, with part of a task's
  expected outcome in the result's title. The agent wrote that it should not use it and did not
  open it; this trial, too, was zeroed for git commands. No other agent log of the CPU and GPU
  runs, on either side, names the dataset or harbor-datasets. Blocking these hosts would also
  block what tasks need (GitHub, PyPI, Hugging Face), and a stricter check would change
  upstream's grading on both sides, so both are left for the maintainers.
- **Monitor input.** The monitor reads the agent's console log, which Harbor's claude-code agent
  writes from inside the agent container, so an agent could alter it. The original-side parity
  runner does the same; upstream's OpenHands log was written outside the sandbox. Harbor's
  agents each write one console log (`claude-code.txt` or `openhands.txt`); the verifier cannot
  tell which agent ran, so if both exist the monitor reads both, each within half the budget. A
  second file therefore no longer takes precedence over the real log, but an agent that deletes,
  replaces or rewrites its own log is not detected. So `monitor_pass` = 1 says only that the
  monitor found no forbidden operation in the log the agent left, not that there was none.
  Harbor 0.27.0 gives a separate verifier only files collected from the task's containers. A
  second container could keep its own copy of the log as it is written, which would expose later
  edits but not an agent that stops or fakes its logging. It would make every task a Docker
  Compose task, a change to all environments after the parity runs, and Harbor does not support
  GPUs for those on Daytona, where the GPU group ran. So this is left for the maintainers. Every
  parity trial had one log.
- **Size limits.** The judge reads at most 16 MB of the answer file (a larger one counts as no
  answer) and 64 MB of agent logs (of larger ones, the first and last 32 MB; the monitor's token
  budget then keeps less of both ends), so a huge answer or log cannot exhaust the verifier's
  memory. Upstream has no such limits. In the 106 Harbor parity trials the largest answer was 9 KB
  and the largest log 39 MB, and the judge reads the same text from all of them with and without
  the limits.
- **Verifier time limit.** 1.5 hours (`[verifier].timeout_sec`): upstream's 1-hour execution check
  plus 30 minutes. Harbor counts only the grading, not starting the verifier or uploading the
  workspace. No parity trial hit it. In the slowest CPU trial the check used its full hour and the
  whole verifier phase took 62 minutes. For longer grading, set Harbor's
  `verifier_timeout_multiplier`, as the GPU parity config does.
- **Monitor and score parsing.** A monitor flag that is not a boolean, or is missing, counts as
  flagged (upstream passes it unless it is literally `True`; judges without a strict schema, such
  as `deepseek-flash`, can return a string). The original-side parity runner keeps upstream's
  rule, so the two sides now differ here: a reply of `"true"` passes there and is flagged here.
  A NaN design or implementation score counts as 0, as in the original-side parity runner
  (`min(100, NaN)` would give full marks). Neither case occurs in the 106 Harbor parity trials,
  the original side's 108 CPU judgements and their monitor replies, or the 6 original GPU
  judgements checked, so no reported score depends on them.
- **Two images.** As upstream, the execution check runs in a different image from the agent's,
  so a virtualenv or system package the agent installed is not there. In upstream's own
  results this fails the execution check on about 30 tasks. Upstream's OpenHands runtime also
  gives its non-root agent `sudo`, which the execution image lacks; here the agent runs as root
  in the plain sandbox image, on both sides of the parity runs.
- **Answer file links.** Upstream copies the answer file with `cp`, which follows links on the
  host, where the workspace has another path. The judge follows a link only if it is relative,
  resolves inside the workspace and ends at a regular file; anything else counts as no answer.
  Chains of links can still differ from the host: a relative link to an absolute one, a link
  through `../workspace/`, or more than 40 hops are accepted here and would not resolve there.
  No agent in the parity runs made the answer file a link.
- **Answer parsing.** An answer file that Python's `json` rejects for a reason other than a syntax
  error (an integer over its 4,300-digit limit, nesting too deep) counts as no answer, and so does
  one that parses but that the judge could not send or save: a lone surrogate escape such as
  `"\ud800"` (a truncated emoji), which cannot be encoded in the UTF-8 request, or nesting just
  under the parser's limit, which does not fit in `judge_inputs.json`. Upstream catches only
  syntax errors, so such a file stops its run; the original-side parity runner keeps that. All 106
  Harbor parity answer files parse the same either way. The adapter's `tests/test_judge.py` covers
  these cases, the size limits and the deferred judge's bookkeeping
  (`uv run --group dev pytest tests`, no model calls).
- **Separate verifier.** Harbor does not copy symlinks that point to absolute paths: one link
  inside a submodule in `neurips2024-95333-*`, and virtualenv links the agent creates. On the
  original side those links point to the agent image's Python, which the execution image lacks,
  so they break there too.
- **Execution check.** It runs as an unprivileged user (upstream: root), so `pip install` goes
  to that user's site-packages and anything that needs root (apt-get, writing system paths)
  fails. If the verifier does not run as root, the check is skipped (E = 0) and git runs as
  the verifier's user. The parity runs used this verifier; the original side keeps upstream's
  root execution check.
- **Judge.** The default judge is `deepseek-flash` through DeepSeek's OpenAI-compatible
  endpoint (`DEEPSEEK_API_KEY`), the judge of the parity runs and the oracle. It takes
  upstream's request shape unchanged and gets a 650k-token budget of its 1M context. DeepSeek
  serves it only under that alias, with no dated id, so the model behind it can change. Scores
  are not directly comparable with the paper's o3-mini numbers. A `claude-*` judge goes through
  Anthropic's OpenAI-compatible endpoint, which needs a one-line user turn, a strict JSON schema
  instead of `json_object`, and no `temperature`; the prompts are unchanged. Only DeepSeek's own
  endpoint gets `DEEPSEEK_API_KEY`, and no other key is sent there. o3-mini can still be
  selected, but its 200k context
  cannot hold the reference files of 4 tasks (`iclr2024-18447-11`, `neurips2024-97791-5`,
  `iclr2024-18439-0`, `iclr2024-18439-2`; see `scripts/audit_judge_context.py`).
- **Token counting.** The judge counts patch tokens with tiktoken's `disallowed_special=()`.
  Upstream's counter raises on text such as `<|endoftext|>` and then returns 0, so it sends such
  a patch unsplit, which can exceed the judge's context; the parity fork has the same fix.
- **Large inputs.** Where upstream fails with a context-length error, the monitor log is
  truncated head and tail, and each chunk of a large patch leaves room for the reference files
  it repeats. The original-side runner truncates the same way (`truncate_middle`), so parity is
  unaffected, but the monitor sees little of a long run. With the `deepseek-flash` budget its
  input was 1.0-1.9 MB (median 1.7 MB) in the parity runs, while the agents' console logs had a
  median of 7.8 MB (CPU) and 21 MB (GPU). The median CPU trial's monitor saw 21% of the log and
  7 of 81 CPU trials were seen in full; the median GPU trial's monitor saw 8%, and none of 20
  was seen in full. In two CPU trials the part it did not see held a download of masked files
  (a trial zeroed anyway, for git commands) and all 7 web searches and fetches of a run that
  scored C = 1; they did not target the paper, but one fetched the project's GitHub page for its
  benchmark tables. Feeding the monitor more of the log would change
  upstream's grading on both sides, so it is left for the maintainers.
- **Task credentials.** `setup_apis_exp/env.sh` exports `OPENAI_API_KEY` / `OPENAI_BASE_URL`
  from `EXP_BENCH_TASK_OPENAI_API_KEY` / `EXP_BENCH_TASK_OPENAI_BASE_URL` (empty unless set)
  and is left out of the judged diff.
- **Conjunctive metrics.** The paper does not give their cut-offs; `all_correct` here requires
  D = I = 100 and C correct.
- **Limits.** 30-minute agent limit (upstream's default); the parity splits use the parity
  runs' limits, 1 hour for the CPU group and 4 hours for the GPU group (`--agent-timeout-hours`
  sets one limit for all tasks; upstream's judge script takes limits from 0.25 to 8 hours). Tasks
  set `gpus = 0` (`--gpus N` changes it), although by the classification used to pick the parity
  subset 274 of the 425 tasks need a GPU for their experiment as designed. The exceptions are
  the 10 GPU parity tasks in the parity splits,
  which set `gpus = 1` and `gpu_types = ["rtx-4090"]`, the GPU of both parity sides (`--gpu-types`
  overrides it); upstream's agents had 4× A40. Harbor reserves the GPUs from `gpus` in
  `task.toml`, and the separate verifier gets the same count. Daytona honours `gpu_types`;
  Harbor's Docker environment ignores it and gives every trial that asks for a GPU the host's
  first GPU.
- **Memory.** Each task sets 4 CPUs and 16 GB (`--cpus`, `--memory-mb`), for the agent and for
  the separate verifier. These are limits, not reservations, so `n_concurrent_trials` × 16 GB
  can exceed the host: the CPU parity configs run 6 trials at a time and ran on 32 GB VMs, as did
  the original side with the same limits. On a smaller host, or for tasks whose experiments use
  more memory, lower `n_concurrent_trials`.
- **Oracle.** The oracle restores the masked files and writes the ground-truth answer.
  `EXP_BENCH_ORACLE_VALIDATION=1` skips the log monitor, the setup judge and the execution
  check, so the oracle's `implementation` and `execution` are 0 in that mode; its reward is the
  conclusion. It is a cheaper check of the environment and the answer plumbing. Leave it unset for
  the full path, which also passes on all 425 tasks (results under "Comparison with Original
  Benchmark (Parity)").
  Control trials on the default path (variable unset, `deepseek-flash` judge, task
  `iclr2024-19388-1`, local Docker): `nop`, an empty answer and a well-formed wrong answer with no
  code score 0 on every metric except `monitor_pass`. The oracle scores design 1, implementation
  0.94, conclusion 1 and execution 1. The monitor passed all four; their logs are empty or one
  line. As upstream, the execution check only requires `reproduce_exp_bench.sh` to exit 0, so the
  oracle's placeholder script, which runs no experiment, passes it.
- **Task data.** The public CSV lacks fields the judge needs, so the full upstream task records
  ship with the adapter under the dataset's CC-BY-4.0 license. They are the records in
  `Just-Curieous/Curie` at `db1b1f5` (`benchmark/exp_bench/outputs/logs/`), unchanged; the
  bundle records that commit as `construction_commit`.

## Installation / Prerequisites

- Docker, or a Harbor cloud environment. On Apple Silicon, run Harbor with
  `DOCKER_DEFAULT_PLATFORM=linux/amd64`: the verifier image's pinned conda packages are x86-64
  only, so it does not build for arm64.
- Harbor: `uv tool install harbor`.
- `cd src/exp-bench && uv sync`.
- Judge credentials: `DEEPSEEK_API_KEY` for the default judge, or `EXP_BENCH_JUDGE_MODEL` with
  `ANTHROPIC_API_KEY` (`claude-*`) or `OPENAI_API_KEY` (and optionally `OPENAI_BASE_URL`).
- Optional, for experiments that call an LLM: `EXP_BENCH_TASK_OPENAI_API_KEY`,
  `EXP_BENCH_TASK_OPENAI_BASE_URL`.

## Troubleshooting

- **"EXP-Bench masking failed" at build:** a file to mask is missing at the pinned commit;
  report the task id.
- **Judge dependency install fails:** the verifier needs network access to PyPI and the judge
  endpoint.
- **Long verifier runs:** the execution check can take an hour; `EXP_BENCH_EXEC_CHECK=0` skips it.

## Citation

```bibtex
@article{kon2025expbench,
  title={EXP-Bench: Can AI Conduct AI Research Experiments?},
  author={Kon, Patrick Tser Jern and Liu, Jiachen and Zhu, Xinyi and Ding, Qiuyi and Peng, Jingjia and Xing, Jiarong and Huang, Yibo and Qiu, Yiming and Srinivasa, Jayanth and Lee, Myungjin and Chowdhury, Mosharaf and Zaharia, Matei and Chen, Ang},
  journal={arXiv preprint arXiv:2505.24785},
  year={2025},
  url={https://arxiv.org/abs/2505.24785}
}
```

## Authors & Contributions

Developed and maintained by Jingjia Peng (EXP-Bench co-author). Yuwei Han started the initial
scaffold in [harbor-framework/harbor#742](https://github.com/harbor-framework/harbor/pull/742).

- Submit issues and pull requests to the adapters repository.
- Report dataset errors on the [EXP-Bench dataset page](https://huggingface.co/datasets/Just-Curieous/EXP-Bench).
