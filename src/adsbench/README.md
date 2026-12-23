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
  under `/workspace/inputs`. The non-root solver starts in `/workspace` with
  only `inputs/` present. Its home and agent settings live in `/home/solver`.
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

After publication, the proposed registry command for a model evaluation is
`harbor run -d parallel-ai/adsbench -a "$AGENT" -m "$MODEL"`.
Set `AGENT` to the chosen Harbor agent, set `MODEL` to a provider and model ID,
and configure the provider credentials.
For a local evaluation, generate the split below and replace
`-d parallel-ai/adsbench` with `-p datasets/adsbench`.

**Check the adapter without a model.** Start Docker and run these controls
from the repository root in a fresh directory. The oracle writes the published
answer. The nop agent submits nothing. Both exercise the same verifier.

```bash
mkdir -p datasets
root=$(mktemp -d "$PWD/datasets/check-XXXXXXXX")
(cd src/adsbench && uv run --locked adsbench --output-dir "$root/source/adsbench")
uv run --python 3.12 src/adsbench/tests/roundtrip.py "$root/source/adsbench" "$root/adsbench"
harbor run -p "$root/adsbench" -a oracle -n 5 --jobs-dir "$root/jobs" --job-name oracle
harbor run -p "$root/adsbench" -a nop -n 5 --jobs-dir "$root/jobs" --job-name nop
python3 src/adsbench/tests/check_artifacts.py "$root/jobs/oracle" --compare-with "$root/jobs/nop"
```

The [archive check](tests/roundtrip.py) uses Harbor 0.30.0 to package and
extract each task locally. It checks task hashes, compares the resolved agent
and verifier resources, and flags conflicting Docker build inputs with the
same path, size and permissions after timestamp normalization.
Harbor uploads the tests to a fresh verifier at runtime, keeping the answers
out of the image. Nothing is published.

Expect 25 distinct tasks with matching digests, 25 oracle rewards of 1 and
25 nop rewards of 0. On December 20, 2026, both Docker controls produced
these results on macOS arm64 with Harbor 0.30.0. All oracle answers transferred
successfully. Neither run had exceptions, retries or cancellations. The oracle
passed 155 of 155 fields and nop passed zero. Both runs produced a single
strict reward per task.

## Usage: Create Task Directories

From the adapters repository root, generate all 25 tasks.

```bash
cd src/adsbench
uv sync --locked
uv run --locked adsbench --output-dir ../../datasets/adsbench
```

For offline conversion, use a local checkout of the pinned release.

```bash
uv run --locked adsbench --source-dir /path/to/google-ads-ai-agent-benchmark \
  --task-ids adsbench-t01 adsbench-t25 --output-dir ../../tmp/adsbench-subset
```

The default output is `datasets/adsbench` relative to the current directory.
The full-split command explicitly targets the repository root. Use distinct full task IDs
such as `adsbench-t01`. The generator filters in source order before applying
`--limit`.

Rerunning the command skips identical tasks. If a task differs, generation stops
before installing any changes. Use a fresh directory to keep edits, or pass
`--overwrite` to replace only the selected tasks. If installation fails, the
generator restores the previous tasks. A full conversion also rejects unexpected
task directories. Always use a separate destination for a subset.

From the repository root, `harbor run -c src/adsbench/run_adsbench.yaml`
runs the oracle on everything in `datasets/adsbench`. Run the full conversion
first so it can catch stale files.

## Comparison with Original Benchmark (Parity)

**Awaiting maintainer review of the two launchers.** On 21 December 2026,
both sides ran all 25 offline test tasks once per pass at [`916888a`](https://github.com/jayaraopratik/adapters/commit/916888ac3f41933ea5abc63c594ed68e0f5c863b).
Each strict pass@1 score is the percentage of tasks passed. The table reports
the mean and sample standard error across three passes.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| codex@0.166.0 | gpt-5.4-mini-2026-03-17 | strict pass@1 (%) | 3 | 25 (100%) | 58.67 ± 1.33 | 50.67 ± 2.67 |

The reference passed 14, 15 and 15 tasks (56%, 60%, 60%). Harbor passed
14, 12 and 12 (56%, 48%, 48%). The ranges meet at 56%. The reference mean
was eight percentage points higher. Both sides passed 35 pairs
and failed 28. Only the reference passed in nine pairs. Only Harbor passed
in three.

[Adapter PR](https://github.com/harbor-index/adapters/pull/127) · [Reference implementation](https://github.com/jayaraopratik/adapters/tree/916888ac3f41933ea5abc63c594ed68e0f5c863b/src/adsbench/parity) · [Hugging Face evidence PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/403) · [Results and commands (ZIP)](https://github.com/user-attachments/files/36774539/adsbench-916888a-parity.zip?download=1)

Harbor’s shared Hugging Face repository exceeded its file limit. The evidence PR
links to the verified GitHub archive. Under `adapters/adsbench/`, `commands.md`
records both installers and launch commands, `per_task.csv` contains all 75 pairs,
and `diagnostic/` holds the eight-task check.

The dataset PR is pending. The [parity record](parity_experiment.json)
includes only the three complete passes. A five-task pilot preceded the
first pass. Both sides completed that pass before the next two began.

**Execution.** The [upstream taskset](https://github.com/parallel-ai-inc/google-ads-ai-agent-benchmark/tree/8f932be1c5824300170811299b5b64df7c0cdba3/environments/adsbench)
ran through Verifiers 0.4.1 with Codex ACP 2.5.0 as the image's default user.
Harbor 0.30.0 used `codex exec` as `solver`. Both used Docker, `/workspace`,
one CPU, about 2 GB of RAM, medium reasoning and a 600-second limit.
Installation, launch flags, permissions and storage settings differed.
The [Step 5 checklist](https://github.com/harbor-index/adapters/blob/af734972504189309b7be7546f698612a91917b6/docs/adapters.mdx#L399-L408)
calls for identical installation and execution commands.

The local relay expressed the skills path through `CODEX_HOME` and added
the reference offline notice to Harbor. Across 1,056 requests from the scored
trials, the recorded instructions, task prompts, tool definitions and sampling
settings matched within each pair. The agents generated their own histories.
Only interrupted attempts without final submissions were replaced. All completed
scores are included.

**Grading.** Both graders agreed on all 150 original submissions. In five of
the nine reference-only passes, Harbor wrote the right numbers as JSON strings.
This affected T14 in passes 1 and 2, then T10, T13 and T15 in pass 3.
The official strict grader rejected those strings. All five remain failures.

**Separate diagnostic.** The eight-task check on 22 December
used the same installer, executable, `codex exec` command, working directory
and `solver` permissions on both sides. A CLI harness replaced ACP in Verifiers.
The reference passed 5/8 and Harbor passed 4/8. Both graders agreed on all
16 submissions. Quoted numbers alone cost the reference T07 and T15 and Harbor
T10. This check shows both sides can make that error with the same launcher.
It cannot establish the cause of the full-pass difference.

**Offline reproduction checks.** The reference uses the [upstream workspace configuration](https://github.com/parallel-ai-inc/google-ads-ai-agent-benchmark/blob/8f932be1c5824300170811299b5b64df7c0cdba3/environments/adsbench/configs/workspace-files.toml)
with strict scoring and thinking-tag stripping disabled.

From the repository root, set `UPSTREAM` to a clean checkout of the [pinned
benchmark](https://github.com/parallel-ai-inc/google-ads-ai-agent-benchmark/tree/8f932be1c5824300170811299b5b64df7c0cdba3).
Generate `datasets/adsbench` first. Run the reference in a separate Python
environment because both projects use the package name `adsbench`.

```bash
repo="$PWD"
parity="$repo/src/adsbench/parity"
upstream=$(cd "$UPSTREAM" && pwd)
(
  set -e
  test "$(git -C "$upstream" rev-parse HEAD)" = 8f932be1c5824300170811299b5b64df7c0cdba3
  cd "$(mktemp -d)"
  export PYTHONPATH="$parity:$upstream/environments/adsbench"
  uv run --python 3.12 --with verifiers==0.4.1 vf-run adsbench_files @ "$parity/workspace-files.toml" --dry-run
  uv run --python 3.12 --with verifiers==0.4.1 python "$parity/check_reference.py" "$repo/datasets/adsbench"
)
harbor run -c src/adsbench/run_adsbench.yaml --dry-run
```

The [reference taskset](parity/adsbench_files.py) uses the upstream loader,
prompt, workspace setup, metrics and strict grader. The [offline check](parity/check_reference.py)
compares all 25 prompts, 48 inputs and grader files. It checks strict verdicts
and four diagnostics on 132 responses, including cases where the final
message and file disagree. Bash and the Harbor oracle are used here only to
check configuration without calling a model.

**CLI configuration check.** These dry runs check version selection without
starting model inference. The paired experiment used task-specific selections,
the relay and the settings documented above.

```bash
MODEL=gpt-5.4-mini-2026-03-17
version=0.166.0
(
  cd "$(mktemp -d)" || exit 1
  export PYTHONPATH="$parity:$upstream/environments/adsbench"
  uv run --python 3.12 --with verifiers==0.4.1 vf-run adsbench_files @ "$parity/workspace-files.toml" \
    --env.agent.harness.id codex --env.agent.harness.version "$version" -m "$MODEL" --dry-run
)
harbor run -p datasets/adsbench -a codex --agent-kwarg "version=$version" -m "openai/$MODEL" --dry-run
```

**Audit each Harbor pass.** From the repository root, set `JOB_DIR` to a
completed single-sample job. The default is the full split. For a pilot, append
`--task-ids` and the exact IDs. Use `--compare-with` to check the same IDs and
task digests against another job.

```bash
python3 src/adsbench/tests/check_artifacts.py "$JOB_DIR"
```

The checker matches each result to its lock and reward file. It flags retries,
cancellations, unexplained errors and missing transfers. A solver timeout can
still have a valid reward. Inspect the trial log for every missing answer.
Only use `--confirmed-missing` with IDs independently confirmed to have made
no submission. These keep their zero. Record transfer failures separately
and rerun affected comparisons. The nop control intentionally fails the default
transfer check.

## Notes & Caveats

**Network and resource requirements.** Switching from public setup to
`no-network` during solving requires a backend with dynamic network policies.
Harbor 0.30.0 rejects this switch at trial startup on static backends such as
Runloop, SkyPilot, Blaxel and Mosaic, and on Docker hosts without egress
sidecar support. The separate verifier stays offline. Both environments
request one CPU, 2 GiB of memory, 10 GiB of storage and zero GPUs. The verifier
repeats these values because Harbor replaces the environment table when
resolving a separate verifier.

**Package availability.** The snapshot pins the terminal tools. The image
restores rolling Bookworm mirrors before agent setup, so additional packages
installed by the agent can vary. On cloud workers without a shared build
cache, concurrent requests to `snapshot.debian.org` may return HTTP 429 or 503.
Use a shared layer cache or lower build concurrency if the three apt retries
are exhausted.

The original harness grades the final message and requests three rollouts.
Harbor grades a file in a separate verifier. For the paired comparison,
both sides append the same request to save the JSON response to
`/workspace/answer.json` and score only that file. The reference keeps the
final message in the trace and collects the file before scoring. A failed
collection raises an error. The [comparison config](parity/workspace-files.toml)
sets one rollout per pass to measure strict pass@1.

The pinned revision is `8f932be1c5824300170811299b5b64df7c0cdba3`. The adapter
uses the test split only. It excludes the older v1.2 development tasks.

The generator preserves decimal values when writing the grading case and
oracle answer. The verifier accepts a regular UTF-8 file up to 64 KiB and
rejects symlinks and special files.
It passes the text unchanged to the grader, preserving duplicate keys and
numeric precision for strict parsing. The grader rejects missing or extra
fields, Markdown wrappers and incorrect values. A missing answer or JSON
nested beyond the grader's recursion limit scores zero. Other grader
exceptions leave the reward absent so Harbor records the failure.

`/logs/verifier/reward.txt` contains the binary strict score. The adjacent
`breakdown.json` records `reward`, `passed_recoverable`, `strict_json_clean`,
`fields_passed` and `fields_total` as numbers. Harbor 0.30.0 reads
`reward.json` ahead of `reward.txt` and aggregates every key in that file.
Keeping diagnostics separate preserves strict pass@1 as the sole metric.

## Installation / Prerequisites

Use Python 3.12 and uv for generation. Install Harbor separately with
`uv tool install --python 3.12 harbor==0.30.0`. Execution requires Docker
with Compose. No live Google Ads account is needed.

Run the tests from `src/adsbench`. They download the pinned sources once or
read a local checkout from `ADSBENCH_SOURCE_DIR`.

```bash
uv run --locked pytest
uv run --locked pytest --import-mode=importlib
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
