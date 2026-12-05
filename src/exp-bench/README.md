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
  the masked repository keeps no git history, and the default judge is `claude-haiku-5-5`
  instead of o3-mini. Prompts, masking, judge prompts and scoring are upstream's.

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
  at the end the judge writes all its result files again, the reward last. If the judge fails,
  it leaves no reward, so the trial counts as a verifier error. As a further, best-effort step,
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

- `ANTHROPIC_API_KEY` for the default judge. For upstream's judge set
  `EXP_BENCH_JUDGE_MODEL=o3-mini` and `OPENAI_API_KEY`; `OPENAI_BASE_URL` selects any other
  OpenAI-compatible endpoint.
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

Percent, mean ± sample SEM over 3 runs per side. The run ranges overlap on all four metrics.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| claude-code@2.1.330 | claude-haiku-5-5 | conclusion (C) | 3 | 27 (6.4%) | 27.16 ± 3.27 | 29.63 ± 3.70 |
| claude-code@2.1.330 | claude-haiku-5-5 | design (D) | 3 | 27 (6.4%) | 36.41 ± 4.79 | 43.70 ± 2.06 |
| claude-code@2.1.330 | claude-haiku-5-5 | implementation (I) | 3 | 27 (6.4%) | 59.21 ± 0.87 | 54.23 ± 1.87 |
| claude-code@2.1.330 | claude-haiku-5-5 | execution (E) | 3 | 27 (6.4%) | 54.32 ± 3.27 | 62.96 ± 5.66 |

- **Setup.** Upstream's only agent is a Feb 2025 OpenHands build that cannot call current
  models, so Claude Code runs on both sides: the original harness installs and launches it as
  Harbor's `claude-code` agent does. Both sides use the same tasks and pinned commits,
  `claude-haiku-5-5` as agent and judge, a 30-minute agent limit, the 1-hour execution check,
  and upstream's two images.
- **Tasks.** The 27 tasks (20 papers) in `src/exp_bench/data/parity_cpu_task_ids.txt`, whose
  experiment can finish on CPU within 30 minutes. By type: 8 type 1, 17 type 2, 2 type 3. They
  are the CPU group of the 37-task parity subset in `parity_task_ids.txt` (selection rules in
  the headers); its GPU group, 10 tasks in `parity_gpu_task_ids.txt`, has not been run yet. It
  runs GPU experiments, so both sides give it a 1-hour agent limit, chosen before any GPU
  parity run.
- **Code version.** These runs used the adapter as of `172c3b9`, before the verifier hardening
  (see Adapter Features) and before the git history was dropped, so the masked files were still
  in git on both sides, as upstream. Neither change alters the judged patch of an unmodified
  repository, apart from submodule commit ids; for the execution check see Notes & Caveats. A
  rerun of both groups on the current code is planned, with the commands below.
- **Failures.** Agent timeouts and max-turn stops are scored; infrastructure failures (API
  errors, setup failures) are rerun. Per-side reruns are listed in `parity_experiment.json`.
- **Timeouts.** 42 of 81 original and 27 of 81 Harbor runs hit the 30-minute limit. The
  original side hit the API rate limit more often (Claude Code retried after HTTP 429 748 times
  in 40 runs, against 39 times in 9 Harbor runs), but runs with no such retry show the same gap
  (21 of 41 vs 23 of 72 timed out), so the cause is not known. C, which scores a missing answer
  as 0, overlaps fully.
- **I gap.** The log monitor zeroes D, I and C of the runs it flags, mostly for read-only git
  commands: 13 of 81 original and 18 of 81 Harbor runs (Fisher p = 0.42). Over unflagged
  runs, I is 70.5 vs 69.7.
- **Results:** [parity-experiments#331](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/331),
  mirrored at [jingjia/exp-bench-parity-experiments](https://huggingface.co/datasets/jingjia/exp-bench-parity-experiments/tree/eed8b028ea51e291860d0e512d94913d0a955dae/adapters/exp-bench)
  while that repository is over its file limit.

**Oracle:** 425/425 at reward 1.0 (Harbor 0.27.0), also before the git history was dropped.

Original side, from `benchmark/exp_bench` on branch `harbor-parity` of the EXP-Bench repository,
at the commit the reported runs used,
[`14b0ecc`](https://github.com/Just-Curieous/Curie/tree/14b0eccc5eca7d886a891d186363094da5020a4f/benchmark/exp_bench/harbor_parity):

```bash
harbor_parity/build_image.sh
cp harbor_parity/env-parity-agent.sh.example evaluation/setup/env-parity-agent.sh   # fill in
cp harbor_parity/env-parity-judge.sh.example evaluation/setup/env-parity-judge.sh   # fill in
IDS=/path/to/adapters/src/exp-bench/src/exp_bench/data/parity_cpu_task_ids.txt
python harbor_parity/run_parity.py generate --task-ids $IDS --sandbox-gpus 0 \
    --agent-env evaluation/setup/env-parity-agent.sh --iteration 1 2 3
python harbor_parity/run_parity.py judge --task-ids $IDS --sandbox-gpus 0 \
    --agent-env evaluation/setup/env-parity-agent.sh \
    --judge-env evaluation/setup/env-parity-judge.sh --iteration 1 2 3
```

The rerun uses the branch's newer `run` mode, which matches a Harbor job (6 tasks at once, each
generated then judged) and drops the git history as the adapter does; usage is in the branch's
`harbor_parity/README.md`. Its GPU group runs in Daytona RTX 4090 sandboxes, one per run and one
task at a time, with a 1-hour agent limit, using `harbor_parity/daytona/launch.py`.

Harbor side, from the repository root, one job per run. The reported runs used the same
settings with `n_concurrent_trials: 7`; the rerun uses 6, as the original side. The GPU group
runs on Daytona, one RTX 4090 sandbox per trial and one trial at a time, as the original side;
the parity splits give its tasks the 1-hour limit:

```bash
(cd src/exp-bench && uv run exp-bench --split parity-cpu --output-dir ../../datasets/exp-bench-parity-cpu)
harbor run -c src/exp-bench/run_exp-bench_parity_cpu.yaml
(cd src/exp-bench && uv run exp-bench --split parity-gpu --output-dir ../../datasets/exp-bench-parity-gpu)
harbor run -c src/exp-bench/run_exp-bench_parity_gpu.yaml
```

Then compare both sides with `harbor_parity/collect_results.py --task-ids $IDS
--original-root outputs/evaluation --model-id claude-haiku-5-5 --iterations 1 2 3
--harbor-jobs <job dir of each run>`.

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
  refs, reflogs or unreachable objects, so the masked files are gone from git. The judged patch
  is unchanged apart from submodule commit ids. `git status` no longer lists the masked files
  as deleted, and `.gitmodules` keeps the submodules' public URLs.
- **Monitor input.** The monitor reads the agent's console log, which Harbor's claude-code
  agent writes from inside the agent container, so an agent could alter it. The original-side
  parity runner does the same; upstream's OpenHands log was written outside the sandbox.
- **Two images.** As upstream, the execution check runs in a different image from the agent's,
  so a virtualenv or system package the agent installed is not there. In upstream's own
  results this fails the execution check on about 30 tasks. Upstream's OpenHands runtime also
  gives its non-root agent `sudo`, which the execution image lacks; here the agent runs as root
  in the plain sandbox image, on both sides of the parity runs.
- **Separate verifier.** Harbor does not copy symlinks that point to absolute paths: one link
  inside a submodule in `neurips2024-95333-*`, and virtualenv links the agent creates (6 of 81
  Harbor parity runs). On the original side those links point to the agent image's Python,
  which the execution image lacks, so they break there too.
- **Execution check.** It runs as an unprivileged user (upstream: root), so `pip install` goes
  to that user's site-packages and anything that needs root (apt-get, writing system paths)
  fails. If the verifier does not run as root, the check is skipped (E = 0) and git runs as
  the verifier's user. In the parity runs, two Harbor runs of
  `neurips2024-95262-9` (runs 1 and 3) wrote into the system site-packages or `/opt` and passed
  as root. Without root they fail, which makes Harbor E 60.49 ± 6.17 [48.15, 66.67, 66.67]; that
  still overlaps the original side.
- **Judge.** The default judge is `claude-haiku-5-5` through Anthropic's OpenAI-compatible
  endpoint, which needs a one-line user turn, a strict JSON schema instead of `json_object`,
  and no `temperature`; the prompts are unchanged. Scores with it are not directly comparable
  with the paper's o3-mini numbers. o3-mini can still be selected, but its 200k context cannot
  hold the reference files of 4 tasks (`iclr2024-18447-11`, `neurips2024-97791-5`,
  `iclr2024-18439-0`, `iclr2024-18439-2`; see `scripts/audit_judge_context.py`).
- **Large inputs.** Where upstream fails with a context-length error, the monitor log is
  truncated head and tail, and each chunk of a large patch leaves room for the reference files
  it repeats.
- **Task credentials.** `setup_apis_exp/env.sh` exports `OPENAI_API_KEY` / `OPENAI_BASE_URL`
  from `EXP_BENCH_TASK_OPENAI_API_KEY` / `EXP_BENCH_TASK_OPENAI_BASE_URL` (empty unless set)
  and is left out of the judged diff.
- **Conjunctive metrics.** The paper does not give their cut-offs; `all_correct` here requires
  D = I = 100 and C correct.
- **Limits.** 30-minute agent limit (upstream's default), 1 hour for the 10 GPU parity tasks in
  the parity splits (`--agent-timeout-hours` sets one limit for all tasks; upstream's judge
  script takes limits from 0.25 to 8 hours). Tasks set `gpus = 0` (`--gpus N`
  changes it), except the 10 GPU parity tasks in the parity splits, which set `gpus = 1` and
  `gpu_types = ["rtx-4090"]`, the GPU of both parity sides (`--gpu-types` overrides it);
  upstream's agents had 4× A40. Harbor reserves the GPUs from `gpus` in `task.toml`, and the
  separate verifier gets the same count. Daytona honours `gpu_types`; Harbor's Docker
  environment ignores it and gives every trial that asks for a GPU the host's first GPU.
- **Oracle.** The oracle restores the masked files and writes the ground-truth answer.
  `EXP_BENCH_ORACLE_VALIDATION=1` skips the log monitor, the setup judge and the execution
  check, so the oracle's `implementation` and `execution` are 0; its reward is the conclusion.
- **Task data.** The public CSV lacks fields the judge needs, so the full upstream task records
  ship with the adapter under the dataset's CC-BY-4.0 license.

## Installation / Prerequisites

- Docker, or a Harbor cloud environment.
- Harbor: `uv tool install harbor`.
- `cd src/exp-bench && uv sync`.
- Judge credentials: `ANTHROPIC_API_KEY`, or `EXP_BENCH_JUDGE_MODEL` with `OPENAI_API_KEY`
  (and optionally `OPENAI_BASE_URL`).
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
