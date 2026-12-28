# de-bench Upgrade adapter

## Overview

Adapts the 62 upgrade-v2 tasks from Astronomer's de-bench at commit
`5dcfc2b81b13dcf58cff49e192e97f1ae05f8dbc`. Three full-corpus local Docker parity rounds are complete and satisfy the
run-range overlap criterion. **Experiment artifacts are published via GitHub LFS; registry publication and
reviewer acceptance remain pending.**

The final locked full-runtime Harbor oracle passes **62/62 tasks with zero
exceptions**. All oracle check outcomes match the original scoring body run in
Docker. See [validation evidence](validation/README.md) for baseline checks,
reproduction commands and the remaining parity gates.

## What is de-bench?

[de-bench](https://github.com/astronomer/de-bench) measures coding agents on data
engineering projects. The upgrade-v2 world supplies independent Airflow migration
projects, reference solutions, and 214 named static checks across 62 ready tasks.
All 62 tasks in this revision have `live_env: false`, no replay/history, no
external verifier, and no solution deletion manifests. Some checks named
`import_ok` inspect Python ASTs; they do not import Airflow or start a service.

## Adapter Features

- Uses the pinned upstream task parser, workspace/oracle archives, and unmodified
  scoring code. A dirty checkout or different commit is rejected.
- Preserves all declared checks, `delivered`, `do_not_modify`, tri-state outcomes,
  and the original binary `pass` aggregation. Legacy `scoring.weights` fields
  are not the metric used by de-bench's current `score_workspace` entry point.
- Captures a binary patch against the original private workspace, then rebuilds
  a clean scoring tree. Committed edits to baseline files remain visible.
  Upstream stages changes in the agent's repository, so a new ignored file
  committed with `git add -f` stays tracked. The verifier uses a fresh Git index
  to avoid trusting submitted metadata. It omits that file if the submitted
  `.gitignore` still excludes it, which can change the patch seen by the scorer.
- Extracts runtime output exclusions from upstream source and recovers stashed
  changes in a temporary copy before capture. Recovery imports only validated Git objects
  and commit IDs into a fresh repository; submitted Git configuration, hooks,
  alternates and inherited Git settings are never used. The verifier skips
  external symlinks during capture and stash recovery, then checks the reconstructed tree before
  scoring. Virtualenv interpreter links do not abort grading.
- Keeps scorer and reference answers outside the Docker build context. They are
  supplied to a fresh verifier container. Harbor transfers the submitted
  `/work` artifact, including Git data for stash recovery, into that container.
  Reference overlays support `.deleted` globs without allowing paths outside the workspace.
- Produces stable names, source hashes, complete inventory, and explicit selection.
  Unsupported runtime features fail closed rather than dropping their checks.
- `upstream-runtime` (default) installs a locked adaptation of the upstream runtime;
  `scoring-smoke` is a small Python 3.12 image for oracle/scorer validation only.

## Generated Task Structure

```text
<output>/
  inventory.json
  selection.json
  <task-id>/
    task.toml
    instruction.md
    provenance.json
    environment/{Dockerfile,bootstrap.py,add-excludes.json,workspace/}
    environment/runtime-requirements.txt  # full runtime only
    solution/{solve.sh,apply.py,overlay/}
    tests/{test.sh,verify.py,config.json,checks.yaml,workspace.tar,oracle/,upstream/}
```

`tests/upstream/` includes the upstream Apache-2.0 license and exact scorer source.
Generated task/data artifacts belong outside the adapter source repository.

## Run Evaluation / Harness

Registry execution is unavailable until publication. From the adapters repository
root, after generating the dataset below:

```bash
harbor run -p datasets/de-bench-upgrade -a oracle
# Equivalent reference configuration:
harbor run -c src/de-bench-upgrade/run_de-bench-upgrade.yaml
```

Agent parity uses the locked full runtime on both sides. Do not treat
scoring-smoke results as evidence about agent performance in that environment.

## Usage: Create Task Directories

```bash
git clone https://github.com/astronomer/de-bench.git /tmp/de-bench-upstream
git -C /tmp/de-bench-upstream checkout 5dcfc2b81b13dcf58cff49e192e97f1ae05f8dbc
cd src/de-bench-upgrade
uv sync --locked

# Inventory only: stdout JSON, no task generation.
uv run de-bench-upgrade --upstream-root /tmp/de-bench-upstream \
  --output-dir ../../datasets/de-bench-upgrade --list-compatible

# All 62 tasks, using the fuller runtime image.
uv run de-bench-upgrade --upstream-root /tmp/de-bench-upstream \
  --output-dir ../../datasets/de-bench-upgrade

# Five predefined tasks covering DAG, imports, provider, Cosmos, DAG Factory.
uv run de-bench-upgrade --upstream-root /tmp/de-bench-upstream \
  --output-dir /tmp/de-bench-smoke --split smoke --environment-profile scoring-smoke
```

For full-runtime builds on networks with inaccessible PyPI endpoints, add
`--package-index-url https://mirrors.aliyun.com/pypi/simple/` (used in local runtime
validation). The selected index is recorded in provenance.

Also supports `--limit N`, `--task-ids ID [ID ...]`, and `--overwrite`.
Explicit unknown/unsupported IDs are errors. Overwrite only replaces selected
adapter-owned task directories; unrelated directories are rejected. Use a fresh
output directory when changing subsets: generation rejects unselected old tasks
rather than allowing Harbor to run a larger dataset than the selection manifest.
The `smoke` split is a deterministic engineering sample, not a statistical parity
sample. The current parity plan uses all 62 tasks via `--split full`.

## Comparison with Original Benchmark (Parity)

**Three full-corpus paired runs are complete**, using Codex 0.163.0,
`gpt-6-astra`, medium reasoning and ChatGPT subscription access on both sides.
Original passes: **42, 41, 40 / 62**. Harbor passes: **41, 41, 41 / 62**.
All 186 paired prompt/context audits and 186 cross-scoring comparisons pass.
The eight outcome disagreements concern different independently generated
submissions; the same submissions receive identical check verdicts from both scorers.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| codex@0.163.0 | gpt-6-astra (medium) | pass@1, fraction | 3 per side | 62 (100%) | 0.66129032 ± 0.00931210 | 0.66129032 ± 0.00000000 |

See [machine-readable results](parity_experiment.json),
[per-task results and artifact hashes](validation/parity-results.json), and
[execution/recovery plan](parity-plan.md). Five paired sanity tasks are separate
(original 2/5, Harbor 3/5) and excluded from the three formal scores.

The [adapter PR](https://github.com/harbor-index/adapters/pull/82) contains
both the adapter and [original-runner transport adaptation](scripts/parity_original_container.py).
There is no separate published upstream-runner fork. The [dataset registration PR](https://github.com/harbor-framework/harbor-datasets/pull/348) is submitted.
The [complete sanitized evidence archive](https://github.com/Billy1900/de-bench-upgrade-parity/blob/7f4397c36e0f84eba6460e32fd297fb6f56a27da/de-bench-upgrade-parity-complete.tar.gz) is published via GitHub LFS.
[HF discussion #347](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/347) links the alternate location because the official
repository exceeds its file-count limit; the raw local experiment directory
is not part of this source commit. The revised Astra configuration was selected by
the contributor; reviewer approval of the revised plan is not claimed.

From the repository root, use the recorded Harbor environment and commands in
[parity-plan.md](parity-plan.md): `run_local_parity.py prepare`, `oracle`, `sanity`,
then `run_full_local_parity.py`. The latter runs offline cross-scoring for sanity
and each full round. On `--resume` it checks task coverage and both saved replay
verdicts against the recorded checks. Partial attempts stop for review.
The original and Harbor sides share the locked image, 2 CPU / 4 GiB limits, task timeouts and workspace context.

Reproduce local scoring comparisons (no model calls and no Modal):

```bash
uv run python scripts/validate_real.py \
  --upstream-root /tmp/de-bench-upstream --dataset /tmp/de-bench-smoke \
  --output /tmp/de-bench-scoring-comparison.json
DE_BENCH_ROOT=/tmp/de-bench-upstream uv run python -m unittest discover -s tests -v
```

The original `_score_trial` body was also executed locally in offline Docker:
62 reference solutions passed, 62 delivered baselines failed, and all 62 oracle
check maps matched Harbor. This excludes the Modal platform and runtime image.

The comparison script uses the exact upstream `_solution_patch` function and
`score_workspace` directly, then independently runs the generated verifier. It
compares every check for untouched, delivered-baseline, oracle, and reverted-oracle
states. The last state is an explicit reversion to baseline plus delivery marker,
not an independent mutation-fuzzing campaign. Agent changes are committed before
verifying to exercise commit-independent capture. See `validation/` for evidence.

For the upstream Modal harness, after installing/configuring de-bench, run:

```bash
de-bench prove --world upgrade-v2 --tasks \
  task-upgrade-v2-a1b2c3 task-upgrade-v2-23f2a0 task-upgrade-v2-2c5f8a \
  task-upgrade-v2-cosme01 task-upgrade-v2-dgfh01
```

That Modal command has **not** been run. The completed agent experiment follows
paired sanity → one full paired round → rounds two and three, using local Docker
on both sides. It does not establish equivalence with the Modal platform.

The published 372 model runs predate verifier isolation. The subsequent
Oracle and regression runs use the separate verifier. See
[review validation](validation/review-82.json) for their scope.

## Notes & Caveats

Artifact SHA-256: `21a9dcfc68768c8fe61fd2f3000999c95682d40f1c52e40b962c9a9956c3191d` (36,563,390 bytes).
The package includes a redaction manifest; accepting alternate artifact storage
is a maintainer decision, not implied by structural validation.


- `scoring-smoke` omits Airflow, providers, Node and agent tools. It is sufficient
  for this pinned scorer's static checks, but unsuitable for agent parity.
- `upstream-runtime` retains Airflow 3.0.3 and uses a checked 331-package Python
  lock at `src/de_bench_upgrade/runtime/requirements.lock`. The original pip
  auxiliary install failed with `ResolutionTooDeep: 200000`; installing extras
  alone also left inconsistent protobuf/OpenTelemetry consumers. The adapter
  jointly resolved all original runtime roots with uv 0.13.9, retaining the
  Airflow pin, keeping dbt-core on 1.x, and including the already-installed
  Snowpark/Prometheus consumers in resolution. `requirements.in` documents the
  inputs; the final image installs the frozen result and requires `pip check`
  plus Airflow DB initialization to succeed.
- This is an explicit runtime adaptation, not proof of identity with the cached
  Modal image. Snowpark and OpenTelemetry components changed within their
  compatible requirement ranges. The experiment applies the same package lock on both sides; `/opt/runtime-packages.txt` records the installed set.
- The generated instruction concatenates the original world system prompt and
  ticket using upstream Codex's exact separator and whitespace. A regression test
  compares all 62 instructions with the pinned upstream `build_argv` function.
  Agent startup flags and effective context must still match during execution.
  The local parity controller bypasses the upstream model resolver's legacy
  fallback and explicitly selects the same OpenAI model on both sides.
- No live Airflow service is started, matching the current upstream system prompt.
  `boot_airflow` defaults true in the parser but does not start a service in the
  current trial implementation. All 62 tasks disable `live_env`.
- The runtime uses an official Python Debian image rather than a Modal image and
  installs verifier dependencies in a separate Python environment. The experiment compares the local original runner with Harbor, not Modal.
- Upstream pins Codex 0.146.1; this experiment symmetrically uses 0.163.0.
  Harbor is pinned to `88861296dea0a2271f063ccf2fb219b94c2fe284`.
- One original attempt received different model-supplied base instructions. Both
  sides of that pair were archived and rerun with the same pinned instruction
  file. Earlier byte-matched pairs were retained; the custom-file loader removes
  one terminal newline. See the revision ledger in `parity-plan.md`. The floating
  model alias does not establish immutable backend weights.
- Estimated token cost for the 372 formal runs is **$312.64**, using
  [GPT-6 Astra Standard API rates](https://developers.openai.com/api/docs/models/gpt-6-astra):
  8,656,926 uncached input tokens at $10/M, 166,621,696 cached input tokens
  at $1/M, and 1,188,930 output tokens at $50/M. Reasoning tokens are included
  in output and are not charged twice. This API-equivalent estimate excludes
  sanity runs, superseded attempts and infrastructure; execution used a ChatGPT
  subscription. See `validation/token-cost-estimate.json` for the calculation.
- Local runtime lacks the upstream `af` CLI on both sides. This limitation
  requires reviewer consideration.
- No task checks, thresholds, prompts, or reference fixes were rewritten. No tasks
  are excluded from the pinned corpus. Updating the upstream pin requires a new
  inventory and validation, rather than silently accepting a newer tree.

## Installation / Prerequisites

Python 3.12+, uv, Git, Docker daemon access, and Harbor CLI. Initial installation
and container builds need internet access. Validation used Harbor 0.27.0. The lock
file records the package index used during installation; use a reachable mirror
if your environment cannot access that index.

## Troubleshooting

An upstream revision/dirty-check error means the input differs from the audited
source. Restore a clean checkout at the recorded commit. An infrastructure error
must be diagnosed separately from reward 0; inspect Harbor trial logs and
`verifier/result.json`. `test.sh` removes stale rewards before running, so a crashed
verifier cannot reuse an old success. Unsupported check/runtime features are
rejected by the generator and must be implemented before adding such tasks.

## Citation

Astronomer, [de-bench](https://github.com/astronomer/de-bench), upgrade-v2 world,
commit `5dcfc2b81b13dcf58cff49e192e97f1ae05f8dbc`, Apache-2.0.

```bibtex
@misc{astronomer_de_bench,
  author = {{Astronomer}},
  title = {de-bench},
  howpublished = {\url{https://github.com/astronomer/de-bench}},
  note = {upgrade-v2, revision 5dcfc2b81b13dcf58cff49e192e97f1ae05f8dbc}
}
```

## Authors & Contributions

Original benchmark and reference solutions: Astronomer / de-bench contributors.
Adapter contributor: Billy1900. This adapter reuses the original scorer with
attribution and includes its license in generated verification artifacts.
