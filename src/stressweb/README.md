# StressWeb

## Overview

This adapter generates 12 Note website tasks for Harbor from two published queries and six website variants. Each trial starts a fresh Note API, React website and Chromium context. No external model service is needed to run a reference solution.

## What is StressWeb?

StressWeb measures whether a web agent can finish the same task when the interface or its interaction rules change. Its full release contains 149 queries across 10 sites and seven conditions. The Note subset retains the original query text and per-query evaluators. [Paper](https://arxiv.org/abs/2604.16385)

## Adapter Features

The agent uses the `browser` command to inspect the upstream Playwright DOM observation, view screenshots and perform the original actions. A separate browser service owns the upstream Node API, React application, browser context and trajectory. Its website and backend listen on loopback. The browser service connects only to an internal Compose network shared with the agent. The agent also connects to the default network for model access. The only network interface offered to the agent by this service accepts browser actions and observations. Grading runs in a fresh verifier environment and reads the browser service's artifact directly.

For paired runs, [StressWebNoteAgent](scripts/parity/harbor_note.py) runs the pinned NoteWebsiteAgent policy on the host. It reads screenshots and page observations through `browser snapshot` and executes actions through `browser act`. The [native driver](scripts/parity/original.py) loads the same policy and calls Playwright directly.

Each reference solution interacts with visible controls and checks the rendered outcome. Note Q1 creates and saves a bold document. Note Q4 creates a folder in Personal Workspace. The original evaluator produces a checkpoint vector, a checkpoint fraction and a binary `overall_success`. The verifier writes the binary task reward to `/logs/verifier/reward.txt` and includes the same `reward` alongside `checkpoint_pass_rate` in `/logs/verifier/reward.json`. It saves the detailed upstream result in `/logs/verifier/checkpoints.json`. For checkpoint comparisons across queries, sum passed checkpoints and divide by total checkpoints.

## Generated Task Structure

Each task contains the agent instruction, task configuration, a Compose environment with an agent and browser service, a browser-only reference solution and the unchanged query evaluator. The agent image contains the browser command. The browser image contains the published website, original controller and runtime recorder. The evaluator is packaged under `tests/` and the reference under `solution/`.

## Run Evaluation / Harness

After registry publication, run the full Note subset with the following command.

```bash
harbor run -d stressweb/stressweb -a oracle -e docker
```

For a local checkout, start at the repository root. Generate the tasks and run the oracle with Docker Compose. The default output is `datasets/stressweb` relative to the working directory. Run `nop` separately for a no-action control.

```bash
uv run --project src/stressweb stressweb
harbor run -c src/stressweb/run_stressweb.yaml
harbor run -p datasets/stressweb -a nop -e docker
```

On Harbor 0.26.0 with Daytona, [this revision](https://github.com/HaoyueBai98/adapters/tree/4923ecb9c9ad4e8c48c53749fd2f17fe33c01773/src/stressweb) passed all 12 reference tasks in each of three runs (36/36 trials and 144/144 checkpoints). The no-action control scored 0/12 tasks and 0/48 checkpoints across all variants. [First run screenshot](evidence/oracle.png) · [All three runs and controls](evidence/oracle.json)

To reproduce a single native case with Chromium and Node installed, use a new directory for each run.

```bash
python src/stressweb/scripts/native_trial.py datasets/stressweb/note-q1-clean ./native-oracle
python src/stressweb/scripts/native_trial.py datasets/stressweb/note-q1-clean ./native-nop --nop
```

## Usage: Create Task Directories

For development, run these commands from `src/stressweb/`. The remaining examples use that directory and a custom output path.

```bash
uv sync --frozen
uv run pytest
uv run stressweb --output-dir ./tasks --cache-dir ./inputs
uv run stressweb --output-dir ./one --cache-dir ./inputs --task-ids note-q1-clean
```

The generator supports a positive `--limit`, `--task-ids`, `--overwrite` and `--split parity`. The default `note` split and the `parity` split select the same 12 Note task IDs. Their scope is recorded in `src/stressweb/manifest.json`. The generator verifies all source assets against `sources.json` and reuses verified cached files.

## Comparison with Original Benchmark (Parity)

The table reports three runs per side at [revision 38b9b5b](https://github.com/HaoyueBai98/adapters/tree/38b9b5bf13275b7297e39aed11e360fa518d1019/src/stressweb), before the driver changes below. Each run covered all 12 adapted Note tasks across six variants. Each side scored 48 checkpoints per run. Both drivers requested the same provider alias, `deepseek-v4.1-flash`.

Harbor 0.26.0 on Daytona used `stressweb-note@be52dbf` with the upstream NoteWebsiteAgent policy. Both sides used the same prompt template, screenshot history and Playwright actions with a 1920×1080 viewport, a 100-action limit and up to 16,384 response tokens per call. Both browsers collect DOM observations. The pinned policy sends page metadata, actions and images to the model and omits the DOM text. Sampling used provider defaults. Scores are fractions with sample SEM over three runs.

The score ranges overlap on both metrics. Harbor succeeded on 28 of 36 trials and the original on 22 of 36. The largest differences occurred on `failed` and `semanticS`, with three more Harbor successes apiece. Each variant has only two queries, so the results cannot isolate the effect of the environment from variation in the agent and website. A paired six-task Q1 sanity run preceded the full runs and is excluded from both means.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---:|---:|---|---|
| stressweb-note@be52dbf | `deepseek-v4.1-flash` | overall_success | 3 | 12 (100%) | 0.611111 ± 0.073493 | 0.777778 ± 0.100154 |
| stressweb-note@be52dbf | `deepseek-v4.1-flash` | checkpoint_pass_rate | 3 | 12 (100%) | 0.854167 ± 0.024056 | 0.909722 ± 0.038665 |

Each variant contributes two tasks per run. Counts below pool the three full runs.

| Variant | Original tasks | Harbor tasks | Original checkpoints | Harbor checkpoints |
|---|---:|---:|---:|---:|
| clean | 6/6 | 5/6 | 24/24 | 22/24 |
| chaos | 5/6 | 5/6 | 23/24 | 23/24 |
| failed | 2/6 | 5/6 | 17/24 | 22/24 |
| perturbed | 6/6 | 5/6 | 24/24 | 23/24 |
| semanticE | 3/6 | 5/6 | 20/24 | 21/24 |
| semanticS | 0/6 | 3/6 | 15/24 | 20/24 |

[Upstream](https://github.com/inclusionAI/AWorld-RL/tree/be52dbf33051c9b86e8e4d3c4e2394548906c75b/StressWeb) · [Historical drivers](https://github.com/HaoyueBai98/adapters/tree/38b9b5bf13275b7297e39aed11e360fa518d1019/src/stressweb/scripts/parity) · [Adapter PR](https://github.com/harbor-index/adapters/pull/30) · [Run scores](parity_experiment.json) · [Per-task checkpoints](evidence/parity.json)

[Dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/400) · [Hugging Face experiment PR](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/23) · [Archived results](https://github.com/HaoyueBai98/harbor-datasets/tree/c6aa0d2914993254be78087968fddbd7c854d385/adapters/stressweb)

The [trial audit](https://github.com/HaoyueBai98/harbor-datasets/tree/71a48753bccdd959459d1d8eed4387ae8de33b37/adapters/stressweb/audit) adds action outcomes, steps and timing for 72 scored trials, 12 sanity trials and three interrupted attempts. The [Hugging Face files](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/eea43b63734d15a041433b11cc82bb73c5dc7d6f/adapters/stressweb) include the audit, both versions of the oracle results and SHA-256 checksums. The provider listed `deepseek-v4.1-flash`. A separate probe returned `deepseek-v4-1-flash-261214`. The earlier drivers did not retain per-call model IDs or usage, so the served snapshot for those scores is unknown. The estimated $6.46 is the change in API usage over the formal window, including retries and the separate CLI run.

**Historical timeouts and sensitivity.** The upstream policy could continue after a time warning. The original launcher added a 9,600 s process limit in runs 2 and 3. Harbor enforced the following outer limits on the 2,400 s task budget. The last two attempts used a local HTTP timeout override. All attempts allowed 100 actions.

| Phase | Harbor option | Watchdog (s) | HTTP timeout (s) |
|---|---|---:|---:|
| Sanity and run 1 | `--agent-timeout-multiplier 2` | 4,800 | 120 |
| Run 1 replacement, runs 2 and 3 | `--agent-timeout-multiplier 4` | 9,600 | 120 |
| Run 3 retry 1 | `--agent-timeout-multiplier 6` | 14,400 | 360 |
| Run 3 retry 2 | `--agent-timeout-multiplier 12` | 28,800 | 360 |

Only Harbor repeated Q1 semanticE in run 1 (watchdog at 99 actions) and Q4 semanticS in run 3 (HTTP timeout at 64, then watchdog at 96). Both replacements passed. This may favor Harbor. Using the partial scores at 99 and 96 actions in place of the replacements would give Harbor 26/36 successes (0.722222 ± 0.111111) and 128/144 checkpoints (0.888889 ± 0.048611). The uninterrupted outcomes are unknown. [Sensitivity calculation](https://github.com/HaoyueBai98/harbor-datasets/tree/71a48753bccdd959459d1d8eed4387ae8de33b37/adapters/stressweb/audit/sensitivity.json)

**Running a new pair.** Generate `./parity-tasks` once and reuse it across runs. From `src/stressweb/`, set `STRESSWEB_UPSTREAM` to the pinned checkout’s `StressWeb` directory. Set `STRESSWEB_MODEL_BASE_URL` and `STRESSWEB_MODEL_API_KEY` on the host for both drivers. Use a dated model accepted by the provider. If only the alias is routable, set `STRESSWEB_MODEL=deepseek-v4.1-flash` on both sides and keep the dated response check. Direct access to the example snapshot has not been established.

```bash
uv run stressweb --split parity --output-dir ./parity-tasks --cache-dir ./inputs
export STRESSWEB_EXPECTED_MODEL=deepseek-v4-1-flash-261214
export STRESSWEB_MODEL="$STRESSWEB_EXPECTED_MODEL"
export STRESSWEB_HTTP_TIMEOUT_SEC=360
export STRESSWEB_TRIAL_TIMEOUT_SEC=28800
export PYTHONPATH="$PWD/scripts/parity${PYTHONPATH:+:$PYTHONPATH}"
task=note-q1-clean
python scripts/parity/original.py "./parity-tasks/$task" "./original-r1/$task"
harbor run -c scripts/parity/harbor.yaml -e daytona -p "./parity-tasks/$task" \
  -a harbor_note:StressWebNoteAgent -m "$STRESSWEB_MODEL" -k 1 -r 0 \
  --override-cpus 1 --override-memory-mb 2048 --override-storage-mb 6144 \
  --agent-timeout-multiplier 13 --environment-build-timeout-multiplier 3
```

Repeat with fresh directories for each task in `src/stressweb/manifest.json`. Run the six Q1 sanity cases on both sides before the three paired passes. Use one HTTP limit (default 120 s) and policy deadline (default 2,400 s) across every pair. Above, the 31,200 s outer Harbor limit gives the shared policy timer room to expire first. The native timer covers initial navigation and observation. Harbor provisions the site first and includes snapshot transfer in the timer.

The drivers use the same hash-checked upstream policy with two literal JSON examples escaped and Linux keyboard hints. Harbor now captures the policy screenshot and DOM together immediately after recording each step, refreshing after a parse failure. It stops on `DONE` or `FAIL` even with extra parameters. Transport latency and upstream interface timers can still affect later actions. Each browser uses the clean site's local Font Awesome assets and restricts requests to Note and its API. The original host used Liberation Sans. We excluded an earlier pilot with different icons before restarting from sanity.

Keep `trial.json` and `model_calls.jsonl` from the native `original/` and Harbor `agent/` directories. They record the deadlines, step count, timestamps, requested and returned model IDs, response IDs and available token counts. A missing or mismatched returned model under the pin invalidates the attempt. Only score completed trials with complete call records, successful evaluation and no Harbor `exception_info`, even if a partial reward exists. Policy exceptions and timeouts invalidate the attempt on either side. Retain every interrupted attempt and its reason.

**Supplementary CLI check.** [Codex CLI 0.118.0](evidence/cli.json) completed six Q1 trials on Harbor with `gpt-5.4-mini`, low reasoning effort and web search disabled. It passed 2/6 tasks and 16/24 checkpoints. We allowed 48 responses per trial and up to 2,048 output tokens per response. This check used a separate image with Codex and a scoped inference relay. It covers Harbor only and is excluded from all paired scores.

## Notes & Caveats

Both drivers apply the same [compatibility fixes](scripts/parity/pinned.py) to the pinned upstream policy. They escape literal JSON braces in two prompt examples, use Linux keyboard hints on every host and await model calls so the trial deadline applies during inference. The historical comparison predates the current timeout controls. The parity section above reports the original limits and sensitivity analysis.

This initial adapter deliberately limits its scope to two Note workflows with implemented browser-only reference solutions: the first document-creation query (Q1) and first in-workspace folder-creation query (Q4). Each is paired with all six published Note website variants: `clean`, `chaos`, `failed`, `perturbed`, `semanticE` and `semanticS`. Each task uses its own variant's backend fixture, frontend entry point and npm lockfiles. This yields 12 of the full release's 1,043 query-condition instances. The exclusions below account for all remaining instances. We chose the scope before the model runs.

| Excluded scope | Instances | Reason |
|---|---:|---|
| Note Q2 and Q5–Q15, all seven conditions | 84 | These additional workflows are outside this initial two-workflow scope. Their reference solutions and Harbor execution have not been implemented and validated. |
| Note Q3, all seven conditions | 7 | Q3 requires creating a workspace, which is unsupported by the published popup (`perturbed`) variant. The entire paired Q3 group is omitted to retain the same queries across adapted variants. |
| Note Q1 and Q4 under `dom` | 2 | This condition depends on a runtime perturbation selection missing from the released batch runner; the other six conditions use published website variants. |
| All queries and conditions for `calendar`, `ecom`, `email`, `file`, `food`, `management`, `network`, `reservation` and `transportation` | 938 | Each of these nine sites is outside the initial Note-only scope. Their environments, reference solutions and evaluator integration have not been adapted or validated here. |

The site names and query counts follow the [pinned upstream scenario list](https://github.com/inclusionAI/AWorld-RL/blob/be52dbf33051c9b86e8e4d3c4e2394548906c75b/StressWeb/README.md#supported-test-scenarios). Any parity conclusion applies only to the adapted Note subset. Its 12 instances contain two distinct queries. Repeated runs characterize stochastic variation within these workflows. The six website variants use the original controller's default filter and perturbation lists.

The browser has a 1920×1080 viewport. Its recorder saves browser-produced raw HTML, screenshots and executed actions. After the agent stops, a browser-side collection hook waits for any in-flight action, seals the capture and blocks further actions. The verifier rejects incomplete or unsealed evidence. Both runners use the same upstream evaluator. Zero actions and an immediate `FAIL` leave only the initial page and receive zero checkpoints on both queries. Q1 reports `No HTML file found` in these cases. Unexpected evaluator errors invalidate a run on either side. The binary reward requires every checkpoint. The Note application and browser keep their upstream stochastic behavior. Separate trials can exercise different disruptions.

## Installation / Prerequisites

Task generation uses Python 3.11+ and uv. Initial asset acquisition requires access to the pinned GitHub source and Hugging Face dataset. Container runs require Harbor with separate-verifier and Compose service artifact support. The browser image includes Node 20.20.2, Python 3.11, Playwright 1.65.2, Chromium and Pillow 13.0.0. The frontend uses the upstream lockfile with npm's legacy peer dependency resolver. Install Playwright and Pillow at these versions in the Python environment running the parity drivers.

## Troubleshooting

A local native run needs Node, Playwright, Pillow and Chromium with its system libraries. Install the specified Python packages and run `python -m playwright install --with-deps chromium` on a supported host. Inspect `browser.log`, `oracle.log` and the per-query `checkpoints.json` for individual native trials. A missing browser artifact causes a verifier error.

## Citation

```bibtex
@misc{bai2026stressweb,
  title = {StressWeb: A Diagnostic Benchmark for Web Agent Robustness under Realistic Interaction Variability},
  author = {Haoyue Bai and Dong Wang and Long Chen and Bingguang Hao and Pengyang Shao and Yonghui Yang and Yicheng He and Chenyi Zhuang},
  year = {2026},
  eprint = {2604.16385},
  archivePrefix = {arXiv},
  primaryClass = {cs.SE}
}
```

## Authors & Contributions

StressWeb and the published website environments are by the benchmark authors credited above. Harbor adapter contributor: Haoyue Bai. [Pinned upstream source](https://github.com/inclusionAI/AWorld-RL/tree/be52dbf33051c9b86e8e4d3c4e2394548906c75b/StressWeb) · [Pinned dataset](https://huggingface.co/datasets/HuggingSelf/StressWeb/tree/4cda241d145b2026365c3f122cccc44123798327)
