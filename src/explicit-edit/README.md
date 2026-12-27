## Explicit Edit Benchmark → Harbor Adapter

## Overview

This adapter converts the [Explicit Edit Benchmark](https://github.com/alexshpunt/explicit-edit-benchmark)
into Harbor tasks. Each task asks a coding agent to make a fully specified edit to one or more files in
`/workspace` (replace, insert, delete, copy, or move text, in code, prose, and Unicode-heavy files). A verifier
then compares the whole workspace with the expected files byte for byte.

- **Size:** 226 tasks, all of them: every task produced by upstream's generator (`explicitEditTasks()` in
  `src/suites/explicit-edit/fixtures.ts`) at the pinned commit
  [`6d2769d`](https://github.com/alexshpunt/explicit-edit-benchmark/tree/6d2769d2fbb547627b6f232541ff82ddfe81680c).
  There are 21 task families and nothing is excluded.
- **Splits:** `full` (all 226 tasks, the default) and `parity` (a frozen 22-task subset used for the parity
  experiment; see [Parity](#comparison-with-original-benchmark-parity)).
- **Metric:** first-attempt exact match (reward 1 when the workspace matches the expected files byte for byte,
  otherwise 0).
- **Modifications:** none to prompts, fixtures, or the comparison logic. The prompt is upstream's `task.prompt`
  byte for byte, and `tests/verify.py` is a line-for-line port of upstream's `compareExplicitFiles`. Only the
  packaging changes (Docker environment, Harbor verifier). See [Notes & Caveats](#notes--caveats) for the scoring
  differences that follow from running inside Harbor.
- **License:** the upstream benchmark is MIT-licensed (Copyright (c) 2026 Aleksandr Shpuntenko). The generated
  tasks contain upstream prompts and fixtures, and `tests/verify.py` is a port of upstream code, under that
  license.

## What is Explicit Edit Benchmark?

Explicit Edit is an open benchmark by Aleksandr Shpuntenko that measures how accurately coding agents and
agent harnesses edit files. The tasks are deliberately small: none needs deep reasoning or domain knowledge.
The agent has to find the right text, change it, and leave every other byte as it was, so the score reflects
the model, its tools, and the harness around them. The 226 deterministic tasks cover replacements, insertions,
deletions, copies, moves, large files, several file types, and Unicode edge cases (CRLF line endings, a missing
final newline, zero-width characters, mixed scripts).

Upstream runs each task in a bubblewrap sandbox. A trial passes its first round when the agent exits 0,
does not time out, emits no harness error events, and leaves the workspace an exact match. Upstream's
leaderboard ([Benchmark Explorer](https://huggingface.co/spaces/alexshpunt/benchmark-explorer)) combines this
first-round result with a recovery round in which the agent gets verifier feedback:
`score = 0.75 × first exact + 0.25 × final exact`. It also reports an EOF-normalized diagnostic.

## Adapter Features

- **Generation from upstream's own generator.** By default the adapter clones upstream at the pinned commit,
  runs `npm ci`, and exports the task matrix with a small Node script (`export_tasks.mjs`). Nothing is
  reimplemented, so task IDs, prompts, and fixtures are upstream's.
- **Pinned source.** A local checkout passed with `--upstream-dir` must be the repository root at the pinned
  commit, with no modified tracked files and no untracked files under `src/` or among the root package
  manifests. Otherwise generation fails (`--allow-unpinned-upstream` turns this into a warning that records
  the revision used).
- **Byte-exact files.** Prompts and fixtures are written as raw UTF-8 bytes, so CRLF and
  missing-final-newline fixtures stay exact. `instruction.md` is `task.prompt` with no added newline.
- **Frozen parity split.** `--split parity` generates the 22 tasks listed in
  `src/explicit_edit/parity_tasks.json`. The file uses upstream's `--task-manifest` format, so both sides run
  the same tasks, and generation fails if any task's `fixtureSha256` has changed.
- **Verifier that separates agent errors from infrastructure errors.** `tests/verify.py` checks its own
  expected fixture against a sha256 manifest written at generation time. A missing, unreadable, or altered
  fixture exits 2 without writing a reward, so Harbor reports `RewardFileNotFoundError` instead of scoring the
  agent 0. Anything wrong with the workspace scores 0, as upstream does.
- **Atomic, reproducible generation.** Each task is built in a staging directory and moved into place, so an
  interrupted run never leaves a half-written task. Without `--overwrite`, an existing task directory is kept
  only if it is byte-identical to a fresh build.
- **Environment.** `ubuntu:24.04` pinned by digest, with `python3` and common command-line tools (`git`,
  `ripgrep`, `perl`, `diffutils`, `patch`, `file`, `xxd`, `jq`, `curl`). The expected files are never in the
  image; Harbor uploads `tests/` only after the agent finishes.
- **No custom agent.** Parity uses Harbor's built-in `codex` agent; `parity/` holds the shared Codex
  configuration and the scoring script (see [Parity](#comparison-with-original-benchmark-parity)).

## Generated Task Structure

```
datasets/explicit-edit/
├── {task_id}/                        # upstream task ID, e.g. literal-1-crlf-plain
│   ├── task.toml                     # name explicit-edit/explicit-edit__{task_id}, upstream metadata
│   ├── instruction.md                # upstream prompt, byte for byte
│   ├── environment/
│   │   ├── Dockerfile
│   │   └── workspace/                # input files, copied to /workspace
│   ├── solution/
│   │   ├── solve.sh                  # oracle: copies the expected files into /workspace
│   │   └── expected/
│   └── tests/
│       ├── test.sh                   # runs verify.py
│       ├── verify.py                 # port of upstream compareExplicitFiles
│       ├── expected/                 # expected workspace
│       └── expected_manifest.json    # sha256 of each expected file
```

Adapter code:

```
src/explicit-edit/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_explicit-edit.yaml            # oracle / general config
├── run_explicit-edit_parity.yaml     # Harbor side of the parity experiment
├── parity/
│   ├── provider.json                 # provider description shared by both sides (no key)
│   ├── codex-config.toml             # Codex config rendered by upstream's makeAdapter()
│   ├── render_upstream_codex.mjs     # re-renders codex-config.toml
│   └── score.py                      # scores both sides with upstream's first-exact rule
├── tests/                            # adapter unit tests (pytest)
└── src/explicit_edit/
    ├── adapter.py                    # ExplicitEditAdapter
    ├── main.py                       # CLI
    ├── export_tasks.mjs              # exports upstream tasks as JSON
    ├── parity_tasks.json             # frozen parity subset
    └── task-template/
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset is registered:

```bash
# Oracle (reference solution)
harbor run -d explicit-edit/explicit-edit -a oracle

# An agent and model
harbor run -d explicit-edit/explicit-edit -a <agent_name> -m "<model_name>"

# A single task
harbor run -t explicit-edit/explicit-edit__literal-1-crlf-plain -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

Generate the tasks first (see [Usage](#usage-create-task-directories)), then from the adapters repository root:

```bash
# Oracle over all generated tasks
harbor run -c src/explicit-edit/run_explicit-edit.yaml

# Any agent over a locally generated dataset
harbor run -p datasets/explicit-edit -a <agent_name> -m "<model_name>"

# Resume a job
harbor job resume -p jobs/<job_dir>
```

Results are written to `jobs/`.

### Running Individual Trial

```bash
harbor trial start -p datasets/explicit-edit/literal-1-crlf-plain -a oracle
harbor trial start -p datasets/explicit-edit/literal-1-crlf-plain -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

```bash
cd src/explicit-edit
uv sync
uv run explicit-edit --output-dir ../../datasets/explicit-edit
```

This clones upstream at the pinned commit into a temporary directory and installs its npm dependencies
(needs `git`, Node.js ≥ 24 and `npm`), then writes one directory per task.

Flags:
- `--output-dir` — where to write tasks (default `datasets/explicit-edit` at the repository root)
- `--limit N` — generate only the first N tasks
- `--overwrite` — replace existing task directories (without it, existing ones are kept only if they are
  byte-identical to a fresh build; otherwise generation fails)
- `--task-ids ID [ID ...]` — generate only these upstream task IDs
- `--split {full,parity}` — all 226 tasks (default) or the frozen 22-task parity subset
- `--upstream-dir DIR` — use an existing upstream checkout (with `node_modules` installed) instead of cloning;
  it must be at the pinned commit with no local changes
- `--allow-unpinned-upstream` — with `--upstream-dir`, warn instead of failing when the checkout is not the
  pinned source

```bash
# Parity subset
uv run explicit-edit --split parity --output-dir ../../datasets/explicit-edit-parity
```

## Comparison with Original Benchmark (Parity)

Parity was verified on the frozen 22-task subset (3 alternating rounds per side on the same Ubuntu 24.04.5 LTS
x86_64 VM, Harbor 0.31.0). Raw and gated first-exact scores were identical across all 6 runs (0 timeouts,
0 non-zero exits, 0 Codex error events, 0 `command not found`), and run-score ranges overlap
(original `95.45%–100.00%` vs Harbor `90.91%–100.00%`). Results are recorded in `parity_experiment.json`.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| codex@0.179.0 | deepseek-flash (DeepSeek-V4.1-Flash) | first exact (%) | 3 | 22 (9.7% of 226) | 98.48 ± 1.52 | 95.45 ± 2.62 |

- **Per-run scores:** Original `[100.0, 95.45, 100.0]` (`22/22`, `21/22`, `22/22`); Harbor `[90.91, 100.0, 95.45]`
  (`20/22`, `22/22`, `21/22`).
- **Per-task agreement:** 20/22 tasks passed 3/3 on both sides; `delete-subset-100-plain` was stochastic on both
  sides (2/3 original, 1/3 Harbor) and `unicode-fix-1-zero-width-unicode` passed 3/3 original and 2/3 Harbor.
- **Links:** [Original benchmark](https://github.com/alexshpunt/explicit-edit-benchmark) ·
  [Adapter PR #43](https://github.com/harbor-index/adapters/pull/43) ·
  [Dataset PR #407](https://github.com/harbor-framework/harbor-datasets/pull/407) ·
  [HuggingFace Parity PR #404](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/404)
  ([pinned mirror](https://huggingface.co/datasets/SeraphimHuang/explicit-edit-parity-experiments/tree/803ee34e776b93b26d38a363212e5490f266b470/adapters/explicit-edit)).

**Setup.**
- Agent: Codex CLI 0.179.0 on both sides (upstream harness `codex-cli-default`, Harbor agent `codex`),
  reasoning effort `low`, web search disabled, the same `config.toml` (`parity/codex-config.toml`, rendered by
  upstream's own `makeAdapter()` from `parity/provider.json` pointing to DeepSeek's official Responses API
  `https://api.deepseek.com` with model `deepseek-flash`).
- Tasks: the frozen 22-task subset in `src/explicit_edit/parity_tasks.json`, one task from each of the 21
  families plus one edge case (`literal-1-no-final-newline-unicode`); 11 plain and 11 Unicode tasks, mostly
  scale 100, two at scale 1000 and a few small ones covering CRLF, a missing final newline, zero-width
  characters, and multi-file edits. Each entry carries upstream's `fixtureSha256`.
- Runs: 120 s per attempt, no recoveries, no retries, concurrency 4, both sides on the same Ubuntu 24.04.5 LTS
  x86_64 machine. Order: a 6-task sanity run on both sides, then Round 1 on both sides, then Rounds 2–3
  alternating. One Harbor Round 3 trial (`multi-file-10-unicode`) hit `AgentSetupTimeoutError` during container
  Node/Codex setup and was resumed with `harbor jobs resume --filter-error-type AgentSetupTimeoutError`.
- Metric: the parity metric is upstream's first-round rule applied to both sides (gated; see
  [Notes & Caveats](#notes--caveats)). The workspace-only score (raw) is reported alongside it.

**Reproduce the original side** (Linux with bubblewrap, Node.js ≥ 24), in a checkout of upstream at `6d2769d`:

```bash
npm ci
npm install -g @openai/codex@0.179.0
export DEEPSEEK_API_KEY=<key>
ADAPTER=<adapters repo>/src/explicit-edit
python3 -c 'import json, os; open("/tmp/ds_env.json", "w").write(json.dumps({"DEEPSEEK_API_KEY": os.environ["DEEPSEEK_API_KEY"]}))'
chmod 600 /tmp/ds_env.json
npm run bench:prepare -- --harness codex-cli-default --model deepseek-flash --thinking low \
  --provider-file "$ADAPTER/parity/provider.json" --env-file /tmp/ds_env.json --output parity.config.json
rm -f /tmp/ds_env.json
# Verify with --smoke first (or set ready=true / EXPLICIT_EDIT_SMOKE_PASSED=1)
EXPLICIT_EDIT_SMOKE_PASSED=1 npm run bench:run -- --config parity.config.json \
  --task-manifest "$ADAPTER/src/explicit_edit/parity_tasks.json" \
  --oracle-recoveries 0 --timeout-seconds 120 --concurrency 4 \
  --results results --run-id original-run1
```

**Reproduce the Harbor side**, from the adapters repository root:

```bash
(cd src/explicit-edit && uv run explicit-edit --split parity --output-dir ../../datasets/explicit-edit-parity)
export DEEPSEEK_API_KEY=<key>
harbor run -c src/explicit-edit/run_explicit-edit_parity.yaml
```

**Score both sides** with upstream's rule:

```bash
python3 src/explicit-edit/parity/score.py \
  --manifest src/explicit-edit/src/explicit_edit/parity_tasks.json \
  --harbor jobs/<run1> jobs/<run2> jobs/<run3> \
  --original <upstream>/results/original-run1 <upstream>/results/original-run2 <upstream>/results/original-run3 \
  --json parity-report.json
```

`score.py` prints raw and gated mean ± sample SEM per side, whether the run ranges overlap, and lists
infrastructure failures that must be rerun, tasks that finished within 10 s of the time limit, and Harbor's
timing overhead compared with Codex's own session. It exits 1 while any run is incomplete.

## Notes & Caveats

- **First exact only.** Harbor's reward is upstream's first-round exact match. Upstream's leaderboard score
  (`0.75 × first exact + 0.25 × final exact`) also uses a recovery round with verifier feedback, which
  Harbor's single-attempt trials do not have, so Harbor scores are not comparable with leaderboard scores.
- **Gated vs raw score.** Upstream passes a first round only when the agent exits 0, does not time out,
  emits no top-level Codex `error`/`turn.failed` event, and leaves an exact workspace
  (`scripts/run-harness-batch.mjs`). Harbor's verifier sees only the workspace, and Harbor still grades
  trials that time out or exit non-zero, so the Harbor reward is the raw score. For parity, `parity/score.py`
  applies upstream's full rule to both sides (gated):
  - timeouts, non-zero exits (including the subclasses Harbor derives from Codex output, such as
    `ApiRateLimitError` or `ContextWindowExceededError`) and Codex error events count as failures, as they do
    upstream;
  - infrastructure failures (configuration, environment, or verifier errors on the Harbor side; a harness
    exception outside the workspace comparison on the original side) are not scored; the affected trial is
    rerun.
- **EOF diagnostic.** `comparison.json` includes `filesMatchIgnoringEof`: the file set is correct and every
  differing file matches after trailing `\r\n`/`\n` are stripped. Upstream's EOF-normalized pass also depends
  on the agent's exit status, which the verifier cannot see, so this value is informational and is not part
  of the reward.
- **Verifier isolation.** The verifier runs in the agent's container (Harbor's shared mode). The agent runs
  as root and could in principle tamper with `python3`. Harbor's separate mode was not used because it
  sanitizes the workspace before verification and drops symlinks and FIFOs, which upstream counts as
  failures, so a wrong workspace could pass.
- **Tool environment.** Upstream's sandbox read-only binds the host's `/usr`, so the agent sees the tools
  installed on the machine running the benchmark. The Harbor image installs a fixed set of common tools
  (listed under Adapter Features). An agent that reaches for a tool missing from the image may behave
  differently; parity sanity runs check Codex logs for `command not found`.
- **Timing.** Both sides use 120 s per attempt, but upstream times only the Codex process, while Harbor's
  agent timeout also covers its own launch steps. Measured Harbor overhead across all 3 parity runs was
  3.0–3.6 s mean (7.6 s max), with 0 trials near the 120 s limit, so the timeout stays at 120 s.
  `run_explicit-edit_parity.yaml` sets `override_setup_timeout_sec: 900` so concurrent container Node/Codex
  installs do not hit Harbor's 360 s setup timeout; this does not change the 120 s execution timeout.
- **Codex launch.** The Codex version, `config.toml`, sandbox and approval mode, and reasoning effort match
  upstream. Harbor additionally passes `--enable unified_exec` (already the default in Codex 0.179.0) and
  omits `--ignore-rules` (Harbor uses a fresh `CODEX_HOME` with no rules files). Harbor installs Codex with
  Node.js 22; the upstream side uses the host's Node.js (≥ 24). The parity config sets `CI=true`,
  `LANG=C.UTF-8`, and `TERM=dumb` as upstream's sandbox does. The provider key is read from `DEEPSEEK_API_KEY`
  because Harbor clears `OPENAI_API_KEY` on the Codex command line.
- **Users.** Upstream runs the agent as the host user inside bubblewrap; Harbor runs it in the container.
- **Expected files.** The expected workspace exists only under `tests/` and `solution/`, never in the image.

## Installation / Prerequisites

- Docker, running
- [Harbor](https://github.com/harbor-framework/harbor) CLI (`uv tool install harbor`)
- [uv](https://docs.astral.sh/uv/)
- For task generation: `git`, Node.js ≥ 24 (upstream's requirement) and `npm`
- For the parity experiment: an API key exported as `DEEPSEEK_API_KEY`; for the original side, Linux with
  bubblewrap and Node.js ≥ 24

```bash
cd src/explicit-edit
uv sync
uv run pytest        # adapter unit tests
```

## Troubleshooting

- **`Local upstream checkout ... is not the pinned source`** — the `--upstream-dir` checkout is at another
  commit, has local changes, or is a subdirectory. Check out `6d2769d` cleanly, or omit `--upstream-dir` to
  clone it.
- **`existing task dir(s) differ from what this adapter generates`** — the output directory holds tasks from
  another version of the adapter. Rerun with `--overwrite`.
- **`Parity manifest entry is unknown, duplicated, or changed`** — the upstream fixtures no longer match the
  frozen parity subset; generate from the pinned commit.
- **`RewardFileNotFoundError` on a trial** — the verifier found its own expected fixture missing or altered
  (see the trial's verifier output). Regenerate the task; this is never scored as an agent failure.
- **Docker build is slow the first time** — the image installs a few apt packages; later builds use the cache.

## Citation

```bibtex
@misc{shpuntenko2026explicitedit,
  title        = {Explicit Edit Benchmark},
  author       = {Shpuntenko, Aleksandr},
  year         = {2026},
  howpublished = {\url{https://github.com/alexshpunt/explicit-edit-benchmark}}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Ziye Huang](mailto:ziyehuang69@gmail.com) ([@SeraphimHuang](https://github.com/SeraphimHuang)).

**Issues and Contributions:**
- Submit issues and pull requests to [harbor-index/adapters](https://github.com/harbor-index/adapters)
- Benchmark issues belong upstream at
  [alexshpunt/explicit-edit-benchmark](https://github.com/alexshpunt/explicit-edit-benchmark)

## Acknowledgement

API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/)
(https://www.2077ai.com/).
