# AdsBench

## Overview

This adapter converts the 25 tasks in the [AdsBench v1.3.0 test split](https://github.com/parallel-ai-inc/google-ads-ai-agent-benchmark/tree/8f932be1c5824300170811299b5b64df7c0cdba3)
to offline Harbor tasks. Each task scores one JSON submission. The mean binary
reward over one attempt per task gives strict pass@1.

## What is AdsBench?

Parallel AI Research built AdsBench to test how agents interpret synthetic
Google Ads exports. The 20 core tasks cover bidding, budgets, shopping feeds,
experiments and account safeguards. Five more tasks test recent platform changes.
The split contains 48 CSV and JSON files and 155 scored fields.

## Adapter Features

- The generator pins the release and checks SHA-256 digests for the task bundle,
  answer bundle, grader and individual input files.
- Each task uses the upstream `workspace_files` prompt and stages its own files
  under `/workspace/inputs`. The solver runs without root privileges.
- Setup has network access so container-installed agents can install their tools.
  During solving, Harbor applies `no-network` and can allow the inference host for
  an installed agent. The separate verifier starts and runs offline.
- The image installs tmux 3.3a and asciinema 2.2.0 from the December 15, 2026
  Debian Bookworm snapshots and restores the normal package sources for setup.
- Harbor collects `/workspace/answer.json`, stops the solver and restores the file
  at the same path in a separate verifier container.
- The [official grader](https://github.com/parallel-ai-inc/google-ads-ai-agent-benchmark/blob/8f932be1c5824300170811299b5b64df7c0cdba3/environments/adsbench/adsbench/grader.py)
  receives the raw submission. Only `passed_strict` earns a reward of 1.
  The image build context contains only the Dockerfile and that task's inputs.

## Generated Task Structure

```text
adsbench-t01/
├── task.toml                 # parallel-ai/adsbench-t01
├── instruction.md
├── environment/
│   ├── Dockerfile
│   └── inputs/               # Original CSV and JSON files
├── solution/
│   ├── solve.sh
│   └── answer.json           # Published reference answer
└── tests/
    ├── test.sh               # Launches the isolated Python verifier
    ├── verify.py             # Calls grade_attempt and writes the reward
    ├── grader.py             # Unmodified upstream grader
    ├── LICENSE               # Upstream MIT license
    └── case.json             # This task's grading data
```

## Run Evaluation / Harness

After registry publication, the proposed command is
`harbor run -d parallel-ai/adsbench -a oracle`.

Start Docker and run these commands from the adapters repository root to
verify both controls on a fresh copy of the split.

```bash
mkdir -p datasets
root=$(mktemp -d "$PWD/datasets/check-XXXXXXXX")
(cd src/adsbench && uv run --locked adsbench --output-dir "$root/adsbench")
harbor run -p "$root/adsbench" -a oracle -n 5
harbor run -p "$root/adsbench" -a nop -n 5
```

The oracle copies the published answer to `/workspace/answer.json`. The nop
agent submits nothing. Expect 25 individual rewards of 1 for the oracle and
25 rewards of 0 for nop, with identical task digests and zero exceptions.

On December 19, 2026, Harbor 0.30.0 on macOS arm64 recorded 25 oracle rewards
of 1 and 25 nop rewards of 0 in Docker. All 25 task digests matched across
the two runs. Every oracle answer transferred successfully. Neither run had
exceptions, retries or cancellations.

## Usage: Create Task Directories

From the adapters repository root, generate all 25 tasks.

```bash
cd src/adsbench
uv sync --locked
uv run --locked adsbench --output-dir ../../datasets/adsbench
```

For offline conversion, use a local checkout of the pinned release. Give subsets
their own directories so unrelated tasks cannot enter the run.

```bash
uv run --locked adsbench --source-dir /path/to/google-ads-ai-agent-benchmark \
  --task-ids adsbench-t01 adsbench-t25 --output-dir ../../tmp/adsbench-subset
```

Without `--output-dir`, the CLI writes to `datasets/adsbench` relative to the
current working directory. Use the full IDs `adsbench-t01` through `adsbench-t25`
with `--task-ids`. Bare upstream IDs such as `T01` are rejected. The generator applies
`--limit N` in source order after filtering. It skips existing task directories
unless `--overwrite` is set, which replaces the selected tasks and their contents.

## Comparison with Original Benchmark (Parity)

Model parity is pending coordination with Harbor. The reference is the
[offline Bash harness](https://github.com/parallel-ai-inc/google-ads-ai-agent-benchmark/blob/8f932be1c5824300170811299b5b64df7c0cdba3/environments/adsbench/configs/workspace-files.toml)
with strict scoring and thinking-tag stripping disabled.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| Pending | Pending | pass@1 | 0 | 25 available | Pending | Pending |

These commands check configuration without launching model evaluations. Run the
first from the pinned upstream `environments/adsbench` directory with `vf-run`
installed and the second from the adapters repository root.

```bash
vf-run adsbench @ configs/workspace-files.toml --dry-run
harbor run -c src/adsbench/run_adsbench.yaml --dry-run
```

For parity, use the same agent, dated model, tools, sampling settings and one
attempt per task. Both sides must use the [upstream 600-second agent budget](https://github.com/parallel-ai-inc/google-ads-ai-agent-benchmark/blob/8f932be1c5824300170811299b5b64df7c0cdba3/environments/adsbench/adsbench/taskset.py#L459).
The upstream harness normally grades the final message. For a paired run,
append the same file instruction from [the template](src/adsbench/task-template/instruction.md)
to both prompts and pass the raw contents of `/workspace/answer.json` to the
same strict grader on both sides. Confirm this protocol before starting.
Check five paired tasks, then one full pass on each side before extending to
three independent passes per side. Report each score, the mean and sample SEM,
and whether the ranges overlap.

Before reporting a Harbor parity score, check every answer transfer from the
repository root. Set `JOB_DIR` to the completed job directory for each pilot
and full run.

```bash
python3 src/adsbench/tests/check_artifacts.py "$JOB_DIR"
```

The check requires one `status: "ok"` entry and a local answer file per trial.
A missing submission and a failed download can both leave the verifier with
no file. Investigate flagged trials before accepting a run. Keep genuine
non-submissions as zeros and repeat a run affected by transfer failures.
The nop control deliberately omits the answer, so it should fail this check.

## Notes & Caveats

The pinned revision is `8f932be1c5824300170811299b5b64df7c0cdba3`. The adapter
uses the test split only. It excludes the older v1.2 development tasks.

The generator preserves decimal values when writing the grading case and
oracle answer. The verifier accepts a regular UTF-8 file up to 64 KiB and
rejects symlinks and special files.
It passes the text unchanged to the grader, preserving duplicate keys and
numeric precision for strict parsing. The grader rejects missing or extra
fields, Markdown wrappers and incorrect values. The adapter reports only the
binary task reward. A missing answer or JSON nested beyond the grader's
recursion limit scores zero. Other grader exceptions leave the reward absent
so Harbor records the failure.

## Installation / Prerequisites

Use Python 3.12 and uv for generation. Install Harbor separately with
`uv tool install --python 3.12 harbor==0.30.0`. Execution requires Docker
with Compose. No live Google Ads account is needed.

Run the tests from `src/adsbench`. They download the pinned sources once or
read a local checkout from `ADSBENCH_SOURCE_DIR`.

```bash
uv run --locked python -m unittest discover -s tests -v
```

## Troubleshooting

- If a checksum fails, check the source revision and restore unmodified files.
- If Harbor finds no tasks, check the working directory and `datasets/adsbench`.
- If a submission scores zero, check that `/workspace/answer.json` contains
  exactly one JSON object with the requested field names and types.

## Citation

```bibtex
@misc{parallel2027adsbench,
  title = {AdsBench (v1.3.0): Google Ads AI Agent Benchmark 2027},
  author = {Parallel AI Research},
  year = {2026},
  month = {dec},
  howpublished = {\url{https://www.withparallel.ai/research/google-ads-ai-agent-benchmark-2027}},
  note = {MIT-licensed blind test split (T01-T25), frozen v1.2.0 dev split (B01-B25), strict Decimal grader, independent solvers, and Prime Intellect verifiers v1 environment at https://github.com/parallel-ai-inc/google-ads-ai-agent-benchmark}
}
```

## Authors & Contributions

Parallel AI Research released the benchmark and grader under the MIT license.
[Pratik Jayarao](https://github.com/jayaraopratik) contributed the Harbor adapter.
