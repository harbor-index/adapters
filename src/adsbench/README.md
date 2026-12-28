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

On 25–26 December 2026, both sides ran four symmetric passes across all 25
offline test tasks (`T01`–`T25`, 100 pairs / 200 trials) at [`916888a`](https://github.com/jayaraopratik/adapters/commit/916888ac3f41933ea5abc63c594ed68e0f5c863b)
with aligned `codex@0.166.0` (`codex exec`) launchers on both sides. Each
strict pass@1 score is the percentage of tasks passed. The table reports the
mean and sample standard error of the mean across four passes.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| codex@0.166.0 | gpt-5.4-2026-03-05 | strict pass@1 (%) | 4 | 25 (100%) | 70.00 ± 3.46 | 73.00 ± 3.42 |

The reference passed 17, 17, 16 and 20 tasks (68%, 68%, 64%, 80%). Harbor
passed 20, 18, 19 and 16 tasks (80%, 72%, 76%, 64%). Both sides span the exact
same range (**64%–80%**), satisfying the range-overlap criterion, with means
within 1 SEM. Across all 100 pairs, both sides passed 62 and failed 19, with 8
reference-only passes and 11 Harbor-only passes.

[Adapter PR](https://github.com/harbor-index/adapters/pull/127) · [Dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/418) · [Reference implementation & aligned launchers](parity/) · [Hugging Face evidence PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/403) · [Verified parity archive with raw submissions (ZIP)](https://github.com/jayaraopratik/adapters/releases/download/adsbench-gpt54-parity-20261226/adsbench-gpt54-parity.zip)

Harbor’s shared Hugging Face repository exceeded its file limit, so the
verified public archive (233 files, SHA-256
`8a69250265bd41c67d91720d3e1b9bd08cd516318907de5ed372ba54fe57962f`) is hosted
as a GitHub release asset and linked from HF #403. Under `adapters/adsbench/`,
`config.yaml` provides the Harbor v2 job configuration, `aligned/` holds the
pinned aligned launcher scripts, shared installer, Dockerfile and sanitized
configs (also tracked under [`parity/aligned/`](parity/aligned/)),
`commands.md` records the identical installer and launch commands,
`per_task.csv` contains all 100 pairs, `original_parity/trial1..4.json` and
`harbor_parity/trial1..4.json` record per-side `launch_proof_sha256` and
`request_fingerprints_sha256` (`instructions`, `environment`, `task`, `tools`,
`sampling`), `results_collection/` holds all eight run summaries, `oracle/`
holds both controls, and `submissions/` includes all 200 raw `answer.json`
submissions for independent regrading.

**Execution and ramp-up.** Both sides ran inside identical Docker environments
built from [`parity/aligned/build/Dockerfile`](parity/aligned/build/Dockerfile)
(the pinned Harbor Dockerfile up to `COPY inputs/`), using the exact same
SHA-256-verified `@openai/codex` `0.166.0` Linux ARM64 archive
(`9044e840397864fc6c539d13719b25fb26abb35d5353366cbabf7b4555406acd`, fetched via
[`parity/aligned/fetch.py`](parity/aligned/fetch.py)), identical container-side
installer ([`install.py`](parity/aligned/install.py)), identical `codex exec`
wrapper ([`common.py`](parity/aligned/common.py)) and
[`codex.toml`](parity/aligned/configs/codex.toml), non-root user `solver`
(UID 1000), `/workspace`, 1 CPU, 2 GiB RAM, 10 GiB disk, medium reasoning
effort and a 600-second budget. Verifiers 0.4.1 retained its task setup,
interception, trace and strict scoring while using
[`ads_codex_exec.py`](parity/aligned/ads_codex_exec.py) in place of ACP, and
Harbor 0.30.0 used the matching subclass
[`ads_harbor.py`](parity/aligned/ads_harbor.py) (`ads_harbor:AlignedCodex`) so
Step 5 checklist items 4–5 match identically.

The aligned launcher itself was first sanity-checked on an 8-task paired subset
(`T07`, `T08`, `T10`–`T15`) with `gpt-5.4-mini-2026-03-17` on 22 December 2026
(Original 5/8, Harbor 4/8; documented in the earlier Dec 23 archive). For the
final `gpt-5.4-2026-03-05` experiment, we ran a zero-cost offline parity gate
on `T14` confirming matching launch proofs with zero API calls, then ran Pass 1
across all 25 tasks on both sides (audited before scaling), followed by Passes
2–3 on both sides, and finally Pass 4 on both sides (noting for maintainers
that `gpt-5.4-2026-03-05` did not run a separate paid 5–10 task subset after
the 8-task aligned `gpt-5.4-mini` check and T14 offline gate). All 100 launch
proofs (`uid`, `gid`, `cwd`, `argv`, `env`, binary/config/input digests) and
Turn-1 request fingerprints (`instructions`, `environment`, `task`, `tools`,
`sampling`, saved per side in `original_parity/trial1..4.json` and
`harbor_parity/trial1..4.json`) matched within every pair before any request
was forwarded to OpenAI. One Pass 1 `T02` trial crossed UTC midnight
(`2026-12-25` → `2026-12-26`), causing Codex to inject a date-change context
message mid-run (both sides had already passed `T02`); that pair was cleanly
replaced right afterward (also 1/1 both sides).

**Grading.** Both grading implementations agreed on all 200 raw submissions.
Quoted-number-only strict failures were symmetric across sides (2 on Reference,
3 on Harbor); all remain scored as submitted. Earlier exploratory runs on
`gpt-5.4-mini-2026-03-17` (including the Dec 21 ACP vs `codex exec` runs and
Dec 22 aligned 8-task check) are excluded from the final parity record above.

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

**Aligned parity reproduction.** Prepare the pinned Codex `0.166.0` archive and
shared base image once, then run both sides with identical launchers (pass
`--dry-run` first to verify configs without calling the API):

```bash
repo="$PWD"
aligned="$repo/src/adsbench/parity/aligned"
upstream=$(cd "$UPSTREAM" && pwd)

# 1. Fetch verified @openai/codex 0.166.0 tarball and build the shared base image
(cd "$aligned" && mkdir -p artifacts && python3 fetch.py && docker build -t adsbench-align:3ywovmmp build)

# 2. Original (Reference) side via Verifiers 0.4.1 + aligned CLI harness
# ADS_PROOF accepts a directory (auto-created, writing proof-001.json, ...)
# or a file path (retaining proof.json, proof-2.json, ... across tasks).
# The archived study invoked one task per process with a per-pair ADS_PROOF file.
(
  cd "$(mktemp -d)" || exit 1
  export PYTHONPATH="$aligned:$repo/src/adsbench/parity:$upstream/environments/adsbench"
  export ADS_PROOF="$PWD/proofs/reference"
  uv run --python 3.12 --with verifiers==0.4.1 \
    vf-run adsbench_files @ "$aligned/configs/reference-aligned.toml" --dry-run
)

# 3. Harbor side via Harbor 0.30.0 + matching AlignedCodex subclass
PYTHONPATH="$aligned" ADS_PROOF="$PWD/tmp/proofs/harbor" \
  harbor run -c "$aligned/config.yaml" --dry-run
```

**Live aligned execution requires a local HTTP relay.** By design,
[`ads_harbor.py`](parity/aligned/ads_harbor.py) and
[`common.py`](parity/aligned/common.py) reject real `sk-` provider keys and
HTTPS URLs inside solver containers so provider credentials stay on the host
relay. To run live trials after starting a local HTTP relay that holds your
OpenAI API key and forwards `/v1/responses`:

```bash
# Reference side: point [client].base_url in reference-aligned.toml at http://127.0.0.1:49268/v1
# and export a scoped, non-sk- relay token as OPENAI_API_KEY before removing --dry-run.

# Harbor side: pass the container-reachable relay URL and a scoped, non-sk- relay token
PYTHONPATH="$aligned" ADS_PROOF="$PWD/tmp/proofs/harbor" \
  OPENAI_API_KEY="relay-ephemeral-token" \
  harbor run -c "$aligned/config.yaml" \
    --base-url "http://host.docker.internal:49269/v1"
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
