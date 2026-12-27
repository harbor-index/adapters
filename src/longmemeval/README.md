# LongMemEval → Harbor Adapter

## Overview

This adapter converts all 500 questions from `longmemeval_s_cleaned.json` into 500 individual Harbor tasks, one task per question. They cover six question types (`multi-session`: 133, `temporal-reasoning`: 133, `knowledge-update`: 78, `single-session-user`: 70, `single-session-assistant`: 56, `single-session-preference`: 30), including 30 abstention questions whose IDs end with `_abs`. Each question has its own uniquely assembled chat history spanning 38–62 sessions (median 48, ~113k tokens / ~0.5 MB on average), so one task per question is the natural unit; with binary 0/1 rewards, Harbor's mean score across all tasks directly matches upstream Overall Accuracy without a custom `metric.py`. Compared with the upstream setup, the adapter places the chat history in `/app/history.md` rather than inlining it in the prompt, instructs the agent to write its answer to `/workspace/answer.txt`, copies the upstream judge prompts verbatim while requesting `gpt-4o` (upstream hardcodes `gpt-4o-2024-08-06`), and supplies written oracle answers for 31 questions.

- **Source repository:** [xiaowu0162/LongMemEval](https://github.com/xiaowu0162/LongMemEval), compared at commit `9e0b455` (MIT)
- **Paper:** [LongMemEval: Benchmarking Chat Assistants on Long-Term Interactive Memory](https://arxiv.org/abs/2410.10813) (Wu et al., ICLR 2025)
- **Data:** [xiaowu0162/longmemeval-cleaned](https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned) at revision `98d7416c24c778c2fee6e6f3006e7a073259d48f`, file `longmemeval_s_cleaned.json` (sha256 `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`, MIT)
- **Task count:** 500, one task per question

## What is LongMemEval?

[LongMemEval](https://arxiv.org/abs/2410.10813) (Wu et al., ICLR 2025) evaluates the long-term interactive memory of chat assistants across five core abilities: information extraction, multi-session reasoning, knowledge updates, temporal reasoning, and abstention (declining to answer when evidence is absent). Each instance presents a long multi-session user–assistant chat history with dated sessions, followed by a question paired with a "current date". The benchmark defines three variants: `LongMemEval_S` (~115k tokens per question), `LongMemEval_M` (~500 sessions per question, 2.7 GB), and an oracle-session variant. This adapter implements the cleaned `LongMemEval_S` release, which upstream published in September 2025 to remove history sessions that interfered with answer correctness, and which the upstream README now points to as the official dataset. Upstream evaluation uses GPT-4o as an LLM judge with question-type-specific prompts to check whether the response contains the correct answer, reporting Overall Accuracy as the primary metric alongside Task-averaged Accuracy and Abstention Accuracy via `print_qa_metrics.py`.

## Adapter Features

- Pinned data download: Fetches `longmemeval_s_cleaned.json` from Hugging Face at a pinned revision and verifies its SHA-256 checksum; `--data-file` validates local copies against the same checksum.
- Byte-identical history formatting: Assembles `/app/history.md` using the same rules as upstream `prepare_prompt` (all sessions, equivalent to `TOPK=1000`, JSON format, stable sort by date string, stripping `has_answer` and session IDs). Compared byte for byte with `prepare_inputs.py --compare_dir` in the fork: 499 of the 500 histories are identical, and `gpt4_7a0daae1` differs only in a masked GitHub token (see Notes & Caveats).
- Minimal instruction changes: Copies the opening paragraph and `Current Date` / `Question` lines verbatim from the upstream `cot` template, replacing only the inline `History Chats:` block with the history file path/format and the closing `Answer (step by step):` with the `/workspace/answer.txt` output path, without mentioning the benchmark name or `question_id`.
- Verbatim judge prompts: Copies `get_anscheck_prompt` verbatim from upstream `evaluate_qa.py` (`9e0b455`) into `tests/llm_judge.py`, using `temperature=0`, `max_tokens=10`, binary scoring (`1` if the response contains `yes`), and the separate abstention prompt.
- Answer loading and truncation: Reads up to 1 MB from `/workspace/answer.txt` and truncates to 2,000 `o200k` tokens before calling the judge; missing and empty files score `0` directly without invoking the judge. Under local Docker a symlinked answer also scores `0` without a judge call, because Harbor copies the link itself and does not pass it to the separate verifier; a runtime whose copy follows links (e.g., podman) passes the link's target to the judge instead.
- Transient-error retry and regrade safety: Retries only transient errors matching the OpenAI SDK policy (`408`, `409`, `429`, `5xx`, connection errors, and timeouts) up to 6 total attempts (5 retries); on failure, no reward file is written, so Harbor marks the trial invalid for `harbor job regrade` instead of scoring it `0`.
- Isolated verification: Uses `environment_mode = "separate"`, so the verifier runs in a fresh container that receives only `/workspace/answer.txt` from the agent's environment (the agent never has access to `tests/`), and clears any stale reward file before grading.
- Structured grading outputs: Writes `reward.txt` and `grading_details.json` (recording question type, abstention flag, raw judge response, and the model name the API reports).
- Configurable judge model: Supports overriding the default `gpt-4o` judge via `LONGMEMEVAL_JUDGE_MODEL` (prefixed to avoid colliding with `JUDGE_MODEL` used by `hle` and `clbench`).
- Real-judge oracle: `solve.sh` writes the reference answer to `/workspace/answer.txt`, and the verifier grades it with the real judge. For 31 questions it uses answers written in `oracle_answers.json`: the 30 preference questions (whose dataset answers are rubrics rather than responses), plus `80ec1f4f_abs`, whose dataset answer starts with "0." and was judged No, No, Yes in a 3-run check; its written answer says the information is not enough and mentions "museum or gallery" to match the question. These 31 answers were drafted with AI assistance and manually verified; all 500 tasks subsequently passed 3/3 judge runs.
- Shared base image layer: Pins `python:3.13-slim` by digest and pre-installs `openai==3.42.1`, `tiktoken==0.14.0`, and the `o200k` vocabulary before `COPY history.md`, so grading requires no package downloads and all 500 task images share the dependency layer.
- Built-in subsets: Provides `--split parity` (25 stratified tasks) and `--split sanity` (7 tasks) alongside the full 500-task set.

## Generated Task Structure

```
datasets/longmemeval/
├── gpt4_4cd9eba1/                # task longmemeval/longmemeval-s__gpt4_4cd9eba1
│   ├── task.toml                 # timeouts, resources, [verifier.env]
│   ├── instruction.md            # the instruction given to the agent
│   ├── environment/
│   │   ├── Dockerfile            # python:3.13-slim pinned by digest, judge dependencies
│   │   └── history.md            # chat history, copied to /app/history.md
│   ├── solution/
│   │   └── solve.sh              # oracle: writes the answer to /workspace/answer.txt
│   └── tests/
│       ├── test.sh               # runs the judge, writes the reward
│       ├── llm_judge.py          # judge prompts copied from upstream evaluate_qa.py
│       └── ground_truth.json     # question ID, question type, question, answer, abstention flag
└── ...                           # 500 task directories, one per question_id
```

Adapter code (`src/longmemeval/` in this repository):

```
src/longmemeval/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── uv.lock
├── run_longmemeval.yaml                # oracle job over datasets/longmemeval
├── run_longmemeval_parity_codex.yaml   # Harbor side of the parity runs
└── src/longmemeval/
    ├── __init__.py
    ├── adapter.py                      # LongMemEvalAdapter with run()
    ├── main.py                         # command-line entry point
    ├── oracle_answers.json             # oracle answers written for 31 questions
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/
        │   └── Dockerfile
        ├── solution/
        │   └── solve.sh
        └── tests/
            ├── test.sh
            └── llm_judge.py
```

## Run Evaluation / Harness

The registry commands below (`-d longmemeval/longmemeval` for the full 500-task set, tag `v1.0`, and `-d longmemeval/longmemeval@parity` for the 25-task subset) will become available once [harbor-framework/harbor-datasets#327](https://github.com/harbor-framework/harbor-datasets/pull/327) is merged and published. Run all commands in this section from the `adapters` repository root using Harbor `0.27.0`; `OPENAI_API_KEY` is required even for oracle runs because oracle answers are graded by the LLM judge.

### Running with Datasets Registry

```bash
# All 500 tasks with the oracle
uvx --from harbor==0.27.0 harbor run -d longmemeval/longmemeval -a oracle

# Your agent and model on all 500 tasks, or on the 25-task parity subset
uvx --from harbor==0.27.0 harbor run -d longmemeval/longmemeval -a <agent_name> -m "<model_name>"
uvx --from harbor==0.27.0 harbor run -d longmemeval/longmemeval@parity -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

```bash
# Oracle over the locally generated tasks (see Usage)
uvx --from harbor==0.27.0 harbor run -c src/longmemeval/run_longmemeval.yaml

# Your agent and model over the locally generated tasks
uvx --from harbor==0.27.0 harbor run -p datasets/longmemeval -a <agent_name> -m "<model_name>"

# Resume an interrupted job
uvx --from harbor==0.27.0 harbor job resume -p jobs/<job_name>

# Run the verifier again on a finished job's answers, as a new job (the agent is not rerun)
uvx --from harbor==0.27.0 harbor job regrade jobs/<job_name> -p datasets/longmemeval -o jobs --job-name <job_name>-regrade
```

The judge reads these from the shell that runs `harbor` (`[verifier.env]` in `task.toml`):

| Variable | Required | Default |
|----------|----------|---------|
| `OPENAI_API_KEY` | yes | — |
| `OPENAI_BASE_URL` | no | `https://api.openai.com/v1` |
| `LONGMEMEVAL_JUDGE_MODEL` | no | `gpt-4o` |

### Running Individual Trial

```bash
# One task with the oracle
uvx --from harbor==0.27.0 harbor trial start -p datasets/longmemeval/gpt4_4cd9eba1

# One task with your agent and model
uvx --from harbor==0.27.0 harbor trial start -p datasets/longmemeval/gpt4_4cd9eba1 -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

```bash
cd src/longmemeval
uv sync
uv run longmemeval                       # all 500 tasks into datasets/longmemeval
uv run longmemeval --split parity --output-dir ../../datasets/longmemeval-parity
uv run longmemeval --task-ids gpt4_4cd9eba1 --overwrite
```

| Flag | Default | Description |
|------|---------|-------------|
| `--output-dir` | `datasets/longmemeval` at the repository root | Where the task directories are written |
| `--limit N` | all | Generate only the first N tasks |
| `--overwrite` | off | Overwrite existing task directories |
| `--task-ids ID [ID ...]` | all | Generate only these question IDs |
| `--variant` | `s` | Benchmark variant; only LongMemEval_S for now |
| `--split` | `full` | `full` (500), `parity` (the 25-task stratified subset), `sanity` (7) |
| `--data-file PATH` | download | Use a local copy of `longmemeval_s_cleaned.json`; its sha256 must match |
| `--cache-dir PATH` | `~/.cache/harbor-longmemeval` | Where the downloaded data file is kept |

## Comparison with Original Benchmark (Parity)

Because upstream LongMemEval is a pure LLM benchmark with no agent harness (Scenario 2), we follow the LoCoMo approach: we forked upstream and added a Codex runner (`harbor_parity/run_codex.py`) so both sides run the same agent and model. Both sides share:

- identical agent settings;
- byte-identical instructions and history files;
- identical container paths (`/app/history.md`, `/workspace`) and launch commands: `run_codex.py` copies the Codex command, environment variables, and `config.toml` of Harbor `0.27.0`'s codex agent, and reads its settings from the adapter's parity YAML and `task.toml`;
- identical answer loading and normalization (`load_answer` and `normalize_hypothesis` imported from `llm_judge.py`);
- identical error classification and retry rules (the fork calls Harbor `0.27.0`'s `Codex._classify_exec_error` and error policy directly).

For grading, both sides send `gpt-4o` to the gateway. The original side runs upstream `evaluate_qa.py` unmodified, and the wrapper `evaluate.py` rewrites its hardcoded `gpt-4o-2024-08-06` request name to `gpt-4o` because the gateway does not serve the dated name. The gateway returned `gpt-4o-2024-11-20` on all 150 calls per side.

Parity uses a 25-task subset (5% of 500, sized per team guidance) stratified by `(question_type × abstention)` with largest-remainder allocation and deterministic selection sorted by `sha256("longmemeval-parity-v1:<question_id>")`, so selection is independent of file order. All runs executed on local Docker (OrbStack) with Harbor `0.27.0`, running both sides concurrently at 4 trials per side.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| codex@0.166.0 | gpt-6-luna-2026-09-22 | accuracy | 6 | 25 (5% of 500) | 88.00 ± 1.7889 | 92.00 ± 2.0656 |

Accuracy in percent, mean ± sample SEM over runs; full numbers are in `parity_experiment.json`.

| Run | 1 | 2 | 3 | 4 | 5 | 6 | Range |
|-----|---|---|---|---|---|---|-------|
| Original | 88 | 88 | 80 | 88 | 92 | 92 | 80–92 |
| Harbor | 96 | 92 | 96 | 84 | 96 | 88 | 84–96 |

| Setting | Value |
|---------|-------|
| Agent | `codex@0.166.0`, `reasoning_effort: medium`, `web_search: disabled`, 4 concurrent trials per side |
| Model | `openai/gpt-6-luna` in the job config; `gpt-6-luna-2026-09-22` from probe requests (see Notes & Caveats) |
| Judge | `gpt-4o` sent on both sides (see Notes & Caveats); the gateway reported `gpt-4o-2024-11-20` on all 300 calls (150 per side) |
| Subset | 25 tasks from `--split parity` |
| Harbor | 0.27.0, local Docker |
| Original side | [Fengzdadi/LongMemEval](https://github.com/Fengzdadi/LongMemEval/tree/38848948f043597b7c2503c6cac9713b662a8d2a), branch `harbor-parity`, commit `3884894` |
| Harbor job config | `src/longmemeval/run_longmemeval_parity_codex.yaml` (runs recorded adapter commit `782c142`, published as `b0261de`; the yaml is unchanged through `93690ad`) |

1. Initial 3 runs (2026-11-28): Original scored `85.33 ± 2.67` (range `80–88`) vs. Harbor `94.67 ± 1.33` (range `92–96`), with non-overlapping ranges.
2. Debugging: Cross-grading all 75 answers from each side with the other side's judge yielded `150/150` exact agreement; the requests Codex sends to the model API, captured from both sides with a mock server, differ only in timestamps, random IDs, and command timings; Codex tool usage matched across sides (~4 tool calls and 100k–115k input tokens per task). Errors stemmed from stochastic search choices: for example, when Codex capped an `rg` call at 5,000 output tokens, the output was cut off before the line with the updated value, so it reported the old one.
3. Diagnostic reruns: Rerunning the 9 discrepant tasks 5 additional times per side (diagnostic only, excluded from reported scores) gave Original `35/45` vs. Harbor `34/45` (Fisher's exact `p = 1.0`).
4. Expansion to 6 runs (2026-11-29): After completing the initial 3 runs (2026-11-28, non-overlapping ranges) and the diagnostic reruns above, we decided—before any Run 4 results existed (the first Run 4 trial started 2026-11-29 23:50 UTC)—to add 3 runs per side and report all 6 runs with no further additions. This decision was recorded in local notes only (no public timestamp). Runs 4–6 scored `88, 92, 92` (Original, `68/75`) vs. `84, 96, 88` (Harbor, `67/75`).
5. Final 6-run parity: Per-run ranges overlap (`80–92` Original vs. `84–96` Harbor). Total correct answers were `132/150` (Original) vs. `138/150` (Harbor; Fisher's exact `p = 0.34`, reported for reference only, since parity is judged by overlapping per-run ranges). Across all 6 runs, 15 tasks were answered correctly every time on both sides, while 10 tasks had at least one error (5 lower on Original, 3 higher on Original, 2 tied).

- Exceptions and infrastructure reruns: Apart from the 4 trials interrupted by a host reboot (below), neither side had agent/verifier exceptions or invalid trials across the 6 runs, and Harbor/fork-level transport retry rules were never triggered (Codex's own internal reconnects—four `503 No available channel` reconnects plus one WebSocket-to-HTTPS fallback per trial—occurred symmetrically across all 150 trials per side). During Run 1, a host reboot interrupted 4 Harbor trials (3 during environment setup, 1 during artifact collection); these were rerun as infrastructure failures, and the original interrupted records are kept in the parity artifacts under `harbor_parity/replaced/run1/`.
- Code provenance: Every run record (`runs.jsonl`) lists adapter commit `782c142` (clean) and runner commit `0de0200` with uncommitted changes. Both histories were rewritten before publication: `0de0200` appears as `796f265` (same tree), and under `src/longmemeval` `b0261de` differs from `782c142` only in the author email in `pyproject.toml`. The tracked changes from `0de0200` to `3884894` (four files under `harbor_parity/`) were committed as `8cf3bdb` and `3884894` on 2026-11-30 00:57 UTC, during Run 6; by file modification time, none of these files was edited after Run 1 started.
- Oracle: Full 500-task oracle run on Harbor `0.27.0` (2026-11-28) passed `500/500` (`mean = 1.000`, zero exceptions).
- Judge proxy: Starting 2026-11-26, the gateway intermittently returned HTTP 403 `"User has been banned"` on some `gpt-4o` requests. Both sides routed judge calls through a local forwarder (`harbor_parity/judge_proxy.py`) that re-sends a request only on that specific 403, up to 30 attempts in total, and passes all other responses through unchanged; Codex requests did not use this proxy.
- Score interpretation: Each run's score is the percentage of the 25 tasks judged correct; invalid trials are never dropped from the denominator (`score.py` requires all 25 tasks to be valid before scoring). Summary numbers report `mean ± sample SEM`, with parity determined by overlapping per-run ranges.
- Artifacts: See [harborframework/parity-experiments#332](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/332). Because `harborframework/parity-experiments` currently exceeds Hugging Face's 1M-file repository limit ([harbor-framework/adapters#129](https://github.com/harbor-framework/adapters/issues/129)), files cannot be pushed directly to the shared repo; the complete artifacts are mirrored and pinned at [fengzc/longmemeval-parity-experiments@f87344b](https://huggingface.co/datasets/fengzc/longmemeval-parity-experiments/tree/f87344bc2a9316c01014a6e215e285291c8ee02b/adapters/longmemeval) and will be pushed unmodified to #332 once the limit is lifted.

Original side, in the fork (`run_codex.py` requires both `OPENAI_API_KEY` and `OPENAI_BASE_URL` in the shell; to use OpenAI directly, set `OPENAI_BASE_URL=https://api.openai.com/v1`):

```bash
# <adapters>: this repository, with datasets/longmemeval-parity generated (see Usage)
# <data>: the directory holding longmemeval_s_cleaned.json, e.g. ~/.cache/harbor-longmemeval
# 3884894 is the code used for the parity runs; later commits on harbor-parity only change the README
git clone -b harbor-parity https://github.com/Fengzdadi/LongMemEval.git && cd LongMemEval && git checkout 3884894
uv venv -p 3.12 .venv && uv pip install --python .venv/bin/python -r harbor_parity/requirements.txt
docker build -t longmemeval-codex:0.166.0 --build-arg CODEX_VERSION=0.166.0 harbor_parity
mkdir -p harbor_parity/runs && ls <adapters>/datasets/longmemeval-parity > harbor_parity/runs/parity_ids.txt
.venv/bin/python harbor_parity/prepare_inputs.py --in_file <data>/longmemeval_s_cleaned.json \
  --out_dir harbor_parity/runs/inputs-parity --question_ids harbor_parity/runs/parity_ids.txt \
  --compare_dir <adapters>/datasets/longmemeval-parity

# One run; repeat with --out harbor_parity/runs/run2 … run6
uvx --from harbor==0.27.0 python harbor_parity/run_codex.py --image longmemeval-codex:0.166.0 \
  --job-config <adapters>/src/longmemeval/run_longmemeval_parity_codex.yaml \
  --task-config <adapters>/datasets/longmemeval-parity/01493427/task.toml \
  --inputs harbor_parity/runs/inputs-parity --out harbor_parity/runs/run1
.venv/bin/python harbor_parity/evaluate.py harbor_parity/runs/run1 --ref <data>/longmemeval_s_cleaned.json
```

Harbor side, in this repository:

```bash
# One run; repeat with --job-name run2 … run6
uvx --from harbor==0.27.0 harbor run -y -c src/longmemeval/run_longmemeval_parity_codex.yaml --job-name run1
```

Scores for both sides, in the fork:

```bash
.venv/bin/python harbor_parity/score.py --questions harbor_parity/runs/inputs-parity/questions.json \
  --original harbor_parity/runs/run{1..6} --harbor <adapters>/jobs/run{1..6} \
  --results-dir harbor_parity/runs/results_collection
```

Judge proxy, only when the gateway refuses part of the judge requests with 403 "User has been banned":

```bash
# In the fork. Always pass --upstream: the proxy forwards your API key to it, and
# its default is the gateway used for the parity runs. <gateway-origin> has no /v1.
.venv/bin/python harbor_parity/judge_proxy.py --upstream <gateway-origin> \
  --log harbor_parity/runs/judge-proxy.jsonl
# Harbor side: add --ve OPENAI_BASE_URL=http://host.docker.internal:18765/v1 to harbor run
# Original side: run evaluate.py with OPENAI_BASE_URL=http://127.0.0.1:18765/v1
```

Links:

- Adapter PR: [harbor-index/adapters#67](https://github.com/harbor-index/adapters/pull/67)
- Dataset PR: [harbor-framework/harbor-datasets#327](https://github.com/harbor-framework/harbor-datasets/pull/327)
- Parity experiments PR: [harborframework/parity-experiments#332](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/332)
- Parity artifacts (mirror, pinned): [fengzc/longmemeval-parity-experiments@f87344b](https://huggingface.co/datasets/fengzc/longmemeval-parity-experiments/tree/f87344bc2a9316c01014a6e215e285291c8ee02b/adapters/longmemeval)
- Hugging Face file limit: [harbor-framework/adapters#129](https://github.com/harbor-framework/adapters/issues/129)
- Original-side fork: [Fengzdadi/LongMemEval @ harbor-parity](https://github.com/Fengzdadi/LongMemEval/tree/38848948f043597b7c2503c6cac9713b662a8d2a) (`3884894`)

## Notes & Caveats

- Judge model: Upstream hardcodes `gpt-4o-2024-08-06` (and `print_qa_metrics.py` asserts that name). Because the gateway does not serve that dated name, both sides send `gpt-4o` and received `gpt-4o-2024-11-20` on every call. OpenAI's deprecations page lists the `gpt-4o` snapshots for shutdown on 2027-01-14 (checked 2026-11-16); future runs can override the judge via `LONGMEMEVAL_JUDGE_MODEL`, though agreement with `gpt-4o-2024-11-20` has not been tested.
- Agent model version: Requests use the alias `gpt-6-luna` because the gateway does not accept `gpt-6-luna-2026-09-22`. The dated version was confirmed via separate probe requests inspecting the `X-Ms-Served-Model` response header (16 probes on 2026-11-28 after runs 1–3; 4 probes on 2026-11-29 before runs 4–6); the parity runs themselves did not log response headers.
- File-based history: Each history is ~0.5 MB, exceeding Linux's 128 KiB per-argument limit when Harbor passes the instruction as a CLI argument to Codex (the same constraint LoCoMo addresses). Because agents can `grep` or selectively read `/app/history.md` rather than ingesting the entire prompt in one forward pass, scores are not directly comparable to long-context baselines in the paper, nor is this an online "remember-as-you-chat" setup.
- Instruction parity: Only the history file location/format and answer output path were changed in the upstream prompt (replacing the inline history and the closing `Answer (step by step):`), identically on both sides.
- History formatting quirks: Each session is stored as a single JSON line (several KB to tens of KB) with non-ASCII characters escaped as `\uXXXX`, so plain-text searches miss non-ASCII terms. A search match returns the whole line, so an agent's output cap can hide the line that matters (this happened during parity; see item 2 above), and Claude Code's `Read` tool truncates very long lines.
- Answer truncation: Answers are truncated to 2,000 `o200k` tokens before grading (upstream generation cap is 800 tokens). No answers were truncated across all 6 parity runs (max 631 tokens, median ~90 tokens). Only the first 1,000,000 bytes of the answer file are read; for a larger file, `answer_tokens` counts only that part, and `answer_truncated` does not flag the byte cap itself.
- Empty answers: Missing and empty files score `0` without calling the judge (whereas upstream sends empty strings to the judge); the fork follows the adapter's rule. For symlinked answers, see Adapter Features.
- Judge failures: Failed judge calls leave no reward file, so Harbor marks the trial invalid rather than `0`, allowing `harbor job regrade` without rerunning the agent.
- Timeouts and resource limits: Tasks configure `1800 s` agent timeout, `600 s` verifier timeout, `600 s` build timeout, `1` CPU, `2048 MB` RAM, and `10 GB` storage. Upstream has no agent harness and imposes no such limits; these values are set by the adapter. The fork's runner reads agent timeout, CPU, and memory from the same `task.toml`, so those three are identical on both sides, while verifier timeout and build timeout apply only on the Harbor side. The storage limit was not enforced on either side, since Harbor's local Docker environment does not apply it. No trial timed out on either side across the 6 parity runs.
- Open agent network: The tasks set no `network_mode` or `allowed_hosts`, so the agent container has open network access and could in principle fetch the public LongMemEval dataset, which includes the answers. Codex web search was disabled on both sides, and a check of the 300 parity rollouts (1,244 tool calls) found no calls that looked like network access.
- Masked third-party token: The upstream history of `gpt4_7a0daae1` contains a GitHub token, 3 times, in a ShareGPT filler session that is not evidence for the question. The adapter replaces it with a placeholder of the same length (`environment/history.md`, line 294), so the published task carries no credential; nothing else in the history changes. The task is not in the parity subset. The 500-task oracle run predates the masking, so its `lock.json` in the parity artifacts lists this task's earlier digest; it was not rerun, because neither the oracle nor the verifier reads the history.
- Written oracle answers: 31 questions use custom oracle answers in `oracle_answers.json` (see Adapter Features).
- `LongMemEval_S` only: `LongMemEval_M` (2.7 GB) is not implemented; `--variant` is retained for future extension.
- Dataset size: The 500 generated tasks total ~265 MB; each task builds its own image while sharing the pre-installed judge dependency layer.
- Parity subset size: Parity was run on 25 tasks (5% of the full dataset), sized per team guidance.
- Execution environment: Parity and oracle runs used local Docker rather than Daytona; the job YAML documents the settings needed to switch to Daytona.

## Installation / Prerequisites

- Docker
- [uv](https://docs.astral.sh/uv/)
- Harbor 0.27.0, run through `uvx --from harbor==0.27.0` as in the commands above
- `OPENAI_API_KEY` for the judge (and for codex, if you run it); `OPENAI_BASE_URL` and `LONGMEMEVAL_JUDGE_MODEL` are optional

```bash
cd src/longmemeval
uv sync
```

On the first task-generation run, the adapter automatically downloads `longmemeval_s_cleaned.json` (277 MB) to `~/.cache/harbor-longmemeval` and verifies its SHA-256 checksum. You can also point to a local copy with `--data-file`.

## Troubleshooting

- `OPENAI_API_KEY` not set: Harbor fails immediately when resolving `${OPENAI_API_KEY}` in `task.toml`.
- Trial has no reward (judge rejected, timed out, or exhausted `5xx` retries): Inspect the logs under the trial's `verifier/` directory, resolve the API issue, and run `harbor job regrade`.
- Gateway rejects some judge requests with HTTP 403 `"User has been banned"`: Route judge calls through `harbor_parity/judge_proxy.py` in the fork, as shown in the Parity section.
- SHA-256 mismatch on data file: The file does not match the pinned revision; replace it or omit `--data-file` to re-download automatically.
- Reward is `0`: Check `verifier/grading_details.json` to see whether the answer file was missing/empty or the judge returned `no`.
- Slow agent installation: Installing Codex locally took a median of 132 s per trial (54–287 s across the 150 Harbor parity trials; Harbor's install timeout is 360 s) and slows down further at high concurrency.

## Citation

```bibtex
@article{wu2024longmemeval,
  title={LongMemEval: Benchmarking Chat Assistants on Long-Term Interactive Memory},
  author={Di Wu and Hongwei Wang and Wenhao Yu and Yuwei Zhang and Kai-Wei Chang and Dong Yu},
  year={2024},
  eprint={2410.10813},
  archivePrefix={arXiv},
  primaryClass={cs.CL},
  url={https://arxiv.org/abs/2410.10813},
}
```

## Authors & Contributions

This adapter was created by [Fengze Cai](mailto:fc389@cornell.edu).

**Issues and Contributions:**
- Please report issues or submit pull requests to the [harbor-index/adapters](https://github.com/harbor-index/adapters) repository.
- For dataset-related issues, refer to the [harbor-framework/harbor-datasets](https://github.com/harbor-framework/harbor-datasets) repository.

## Acknowledgement

API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).
