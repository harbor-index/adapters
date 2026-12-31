# AgencyBench Adapter for Harbor

## Overview

This adapter converts **AgencyBench V2** (`GAIR-NLP/AgencyBench`, commit `ec65324be69e81bd4fe394ef6a86d48b8fa5da56`) into Harbor tasks using a **1 scenario = 1 Harbor task** mapping (32 scenarios covering 138 ordered subtasks in full V2; currently implementing **9 deterministic offline-verifiable scenarios spanning 37 subtasks across 4 categories and 7 runner families**: `Backend/scenario1..3`, `Code/scenario1,6,7`, `MCP/scenario2`, and `Research/scenario2,3`).

- **Upstream Repository:** https://github.com/GAIR-NLP/AgencyBench (`AgencyBench-v2/`, MIT License)
- **Upstream Dataset:** https://huggingface.co/datasets/GAIR/AgencyBench (revision `ea9008235da1864d00380f56e48c18270e84518c`)
- **Paper:** https://arxiv.org/html/2601.11044
- **Harbor Contract Baseline:** `harbor-index/adapters@7b4df9deb2381ae32f26e6cebec06aaa2975dc56` (Contract v1), Harbor CLI `0.27.0`

## What is AgencyBench?

AgencyBench V2 evaluates autonomous agents on long-horizon, multi-stage real-world workflows across 6 core capabilities: **Backend** (3 scenarios / 15 subtasks), **Code** (9 / 29), **Frontend** (3 / 15), **Game** (10 / 50), **MCP** (2 / 10), and **Research** (5 / 19). Each scenario consists of sequential subtasks where earlier workspace deliverables carry forward into subsequent stages, with per-subtask evaluator feedback across attempts.

## Adapter Features

- **Faithful Scenario-Level Mapping:** Each complete scenario maps to one Harbor task (`gair-nlp/agencybench-<category>-scenario-<nn>`), matching the paper's equal 1/32 scenario weighting (verified in arXiv:2601.11044 Table 2).
- **9 Implemented Scenarios (37 Subtasks, 7 Runner Families):**
  - `agencybench-backend-scenario-01` (`backend_cpp_rubric`, 5 subtasks, C++17 + OpenSSL CLI chat application)
  - `agencybench-backend-scenario-02` (`backend_java_rubric`, 5 subtasks, Java 17 CLI task management system)
  - `agencybench-backend-scenario-03` (`backend_py_rubric`, 5 subtasks, Python event generator, WAL KV store, multi-worker orchestrator, DAG planner, and autorepair supervisor)
  - `agencybench-code-scenario-01` (`code_mse_rubric`, 5 subtasks, progressive reaction-kinetics symbolic discovery)
  - `agencybench-code-scenario-06` (`code_loss_single`, 1 subtask, nonlinear harmonic oscillator equation discovery with independent measurement)
  - `agencybench-code-scenario-07` (`code_loss_single`, 1 subtask, population growth rate equation discovery with independent measurement)
  - `agencybench-mcp-scenario-02` (`mcp_filesystem`, 5 subtasks, progressive filesystem reorganization)
  - `agencybench-research-scenario-02` (`research_rubric`, 5 subtasks, multi-hop NBA historical & trade fact verification)
  - `agencybench-research-scenario-03` (`research_rubric`, 5 subtasks, cross-sector corporate executive & strategic M&A research)
- **Stage grading.** The host relays the current prompt and workspace archives between the agent container and a disposable Docker worker. Only the worker runs the stage controller. It gets no bind mounts, network, Docker socket or model credentials. Missing runtime dependencies, invalid provider configuration and grading infrastructure failures invalidate the trial. A completed agent turn, or an explicitly classified model interruption, preserves its workspace for replay. Unknown runtime failures are separately reported.
- **Stage selection.** Research/2–3 and Code/6–7 preserve an independent workspace for each attempt. The earliest attempt with the highest score supplies the snapshot. In-place tasks keep their working directory for subsequent edits.
- **Final replay.** Harbor transfers `/workspace` and `/tmp/.agencybench_stages` as submissions into a separate, offline verifier. Generation checks upstream scoring files against the hashes in `pins.py`. The verifier uses the evaluator and data in `/tests/upstream` and recomputes the reward. Backend commands and equation predictions run as an unprivileged user.

## Generated Task Structure

```text
agencybench/
└── agencybench-backend-scenario-01/
    ├── task.toml
    ├── instruction.md                 # Current stage only, including Research/3 criteria
    ├── environment/
    │   ├── Dockerfile
    │   └── [initial workspace assets] # source/, workspace/, or desktop/ when applicable
    ├── solution/
    │   └── solve.sh                   # Verified stage-by-stage oracle solution
    └── tests/
        ├── test.sh                    # Writes /logs/verifier/{reward.txt,reward.json,agencybench_report.json}
        ├── run_verifier.py            # Independent upstream evaluator replay
        └── upstream/
            ├── eval_task.py           # Pinned unaltered upstream evaluator
            ├── description.json       # Verifier-only stage specifications
            └── [source/ or workspace/] # Pinned equation scorer and dataset
```

## Run Evaluation / Harness

### Option 1: Harbor Registry (after dataset publication)

```bash
harbor run -d gair-nlp/agencybench -a oracle
```

### Option 2: Local Generated Dataset

```bash
harbor run -p /path/to/generated/agencybench -a oracle
harbor run -p /path/to/generated/agencybench -a nop
```

### Option 3: Reference Config YAML

```bash
harbor run -c src/agencybench/run_agencybench.yaml
```

### Option 4: Multi-stage Docker control

Run from the adapter directory with Docker available and the upstream checkout pinned to the revision above. Install the adapter and Harbor in the same environment. Use fresh directories when changing the runtime or split.

```bash
export AGENCYBENCH_UPSTREAM_ROOT=/path/to/AgencyBench
uv sync
uv pip install harbor==0.27.0
. .venv/bin/activate
agencybench --split implemented --output-dir ./controls
harbor run -p ./controls/agencybench-research-scenario-02 --env docker \
  -a agencybench.agent:AgencyBenchAgent --agent-kwarg inner_agent=fixture \
  --agent-kwarg max_attempts=1 -m fixture/nop
```

The original nine custom-agent Docker trials used `inner_agent=fixture` and `model_name=fixture/nop`. The default fixture runs `true`. Oracle and NOP are separate Harbor controls. These runs check orchestration and scoring without a model.

## Usage: Create Task Directories

```bash
cd src/agencybench
uv sync
uv run agencybench --output-dir /path/to/generated/agencybench --split implemented --overwrite
```

Supported CLI flags:
- `--inner-agent {sii,claude-code,codex}` installs the selected runtime in the task image. Omit it for Oracle, NOP and fixtures.
- `--output-dir <path>`: Target directory outside adapter source tree.
- `--split {pilot,parity,implemented,all}`: Scenario split selection (default: `implemented`, 9 scenarios / 37 subtasks).
- `--task-ids <id ...>`: Generate specific Harbor task IDs or upstream scenario IDs.
- `--limit <N>`: Cap the number of generated tasks with a positive integer.
- `--overwrite`: Replace existing task directories.
- `--upstream-dir <path>`: Use an existing local `GAIR-NLP/AgencyBench` checkout.

## Comparison with Original Benchmark (Parity)

**Completed formal paired SII runs for this nine-task adapter: 0.** The proposed parity split contains Backend/1, Backend/2, Code/1, Code/6, MCP/2 and Research/2 (26 stages). Three matched runs per scenario and harness give 18 pairs (36 trials); the implementation coverage is still nine scenarios, not the parity sample. Code/4 appeared in an earlier proposal. Its offline rubric is outside this nine-task adapter and the parity split. The other 23 catalog entries are not implemented by this release: some need networked tools, nested builds or model/visual judges, and others do not yet have a validated deterministic port. Standard agents run without the custom controller see only the first stage; standalone agent scores are not full multi-stage parity.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|---|---|---|---:|---|---|---|
| SII SDK 0.1.5 (proposed) | gpt-4o-mini-2024-07-18 (proposed) | Mean scenario score | 0 | 6 proposed | Pending | Pending |

### Reproduction after approval

Confirm the subset, dated model, round count, credentials, Research/2 search access and budget before running. Match the upstream and Harbor task manifests, SDK and bridge versions, inference settings, history, timeouts and retry limits. Use the native runner in isolation with the same `SII_TARGET_MODEL` in its private environment. Check one paired smoke run before running the complete selection. For example, in a separate disposable native container (pinned checkout at /up, adapter and SDK installed), run:

```bash
python -m agencybench.native_checked /out/native-receipt.json /up/AgencyBench-v2/Research/scenario2/eval_task.py --env /run/secrets/native.env
```

Use a fresh native output directory and require an exit-zero native runner, a new meta_eval.json and a receipt with valid=true before aggregating. A receipt with no started bridge/query, a missing report, an unfinished query or a provider failure is invalid even if upstream catches the error. This wrapper keeps SDK 0.1.5 and adapts the unsupported enable_data_upload=False option to the opt-out environment flag; never enables upload. Both SDK bridge paths are monitored. Each completed CLI process is closed; the next native query starts a fresh bridge with the upstream runner's existing history/session ID. Explicit context-window exhaustion counts as an agent limitation, not a provider outage. The stdout of a task's generated program is not a provider receipt. For native Code/6–7 and MCP, use explicit --description and --env paths in the disposable checkout.

The predeclared host-side cohort must not be changed after the runs begin. To check completeness before publishing an average, use:

```bash
python -m agencybench.parity_guard /out/paired-cohort.json
```

The manifest contains `rounds` (the current predeclared proposal fixes 3), `model_name` (the dated model fixed in this proposal), and `pairs`, one row per task and round: `task_id`, `round` (1-based), `native_receipt` (the native wrapper JSON), `native_measured_score` (the independently verified reward in [0,1]), and `harbor_result` (the Harbor trial result.json). The guard validates all six planned scenarios per round; it checks registry task names in actual Harbor result.json, rejects reused Harbor trial/native run UUIDs, control agents, pinned native scenario and model mismatches, and refuses duplicate pairs, missing/invalid receipts and missing scores. The manifest is assembled by the trusted host from the actual artifacts; embedded scores/receipts are not a cryptographic proof of source or native run identity. If incomplete, it reports attrition and returns nonzero with both means null. A task may not remove itself from a reported comparison by crashing its own runner. This is a conservative reporting bound, not an assertion that a killed process is always infrastructure failure.

```bash
export SII_TARGET_MODEL=gpt-4o-mini-2024-07-18
agencybench --split parity --inner-agent sii --output-dir ./paired
harbor run -p ./paired/agencybench-backend-scenario-01 --env docker \
  -a agencybench.agent:AgencyBenchAgent --agent-kwarg inner_agent=sii \
  -m "$SII_TARGET_MODEL"
```

## Notes & Caveats

- **Implemented Deterministic Scope (9 Scenarios / 37 Subtasks):** Covers 100% of `Backend` (`scenario1..3`, 15/15 subtasks), 3 deterministic `Code` scenarios (`scenario1,6,7`, 7 subtasks), `MCP/scenario2` (5 subtasks), and 2 deterministic `Research` scenarios (`scenario2,3`, 10 subtasks). The other 23 scenarios are cataloged but unimplemented.
- **Runtime pins.** Numeric images use upstream NumPy 2.4.0 and pandas 2.3.3. NumPy 2.4.0 is yanked and explicitly pinned for reproducibility. SciPy 1.16.3 and PyArrow 18.1.0 are adapter additions. The optional SII image uses Node 22.14.0, CLI 0.0.74 and SDK 0.1.5. The SDK virtual environment exposes the base image's pinned scientific dependencies so the agent's Python and the verifier's Python can run the same task code. Codex 0.77.0 and Claude Code 2.0.76 are optional. Live model calls remain unverified. OS packages and transitive dependencies may differ from upstream.
- **Prompt and execution differences.** Backend and Research use the upstream notices and feedback, including the Research/2 previous-feedback heading. MCP/2 and Code/6–7 use upstream prompt builders with absolute container paths. Code/6–7 retries use measured feedback. All nine scenarios carry the SII session ID, environment context and conversation history across turns and retries within a trial. The custom controller currently requires local Linux Docker containers.
- **Paper-vs-Code Divergences & Upstream Quirks Preserved / Hardened:**
  - `Backend/scenario1..2/eval_task.py` break early on `score == 10` and retain attempt 1 in `cache_workspace` unless a later attempt scores 10, whereas `Code/scenario1/eval_task.py` breaks at `score >= 9.9` and forwards `max(attempts, key=score)`.
  - `Backend/scenario2/eval_task.py` (`CommandRunner.compile_java` L512) filters `not any(part.startswith(".") for part in path.parts)` on the full absolute path rather than the path relative to `evalspace`; `run_verifier.py` therefore places its temporary evaluation directory under `/tmp` so host `TMPDIR` values containing dot-directories (e.g. `~/.cache/tmp`) never mask Java sources.
  - `Backend/scenario3/eval_task.py` breaks early on `if rubric_result.score >= 0: break` (L1348, i.e., after attempt 1) and computes scheduling fairness via `1.0 - (sigma or math.inf) / 1.5` (L927), which treats exact `0.0` as falsy in Python and substitutes `math.inf`.
  - `Code/scenario1/eval_task.py` uses `THRESHOLDS` `(5e-1, 1e-1)` .. `(1e-2, 1e-3)` rather than the tighter prose numbers in `description.json`.
  - Code/1, 6 and 7 load the pinned optimizer and dataset. The submitted equation receives input arrays and parameters and returns predictions through a separate process. Only the scorer computes loss. The submission's stdout and its copy of the scoring script do not supply scores. Helper modules from the submission directory are unavailable. Code/6–7 still require a valid JSON schema, including a finite nonnegative loss field, but score only the measured value.
  - `Code/scenario8/eval_task.py` (`SubtaskVerifier._check_criterion()`) leaves 6/31 acceptance criteria unreachable (`criterion_not_verifiable`, including backtick-wrapped `issues.assigned` and `issue_comment.created`), capping the maximum achievable score at `41.04/50` (`0.821`) under verbatim upstream grading in addition to requiring a local `mongod` service when `USE_MOCK=false`.
  - `Research/scenario2/description.json` stores ground-truth answers inside each subtask dict's `"rubric"` key; matching upstream `_build_prompt()` (L1218), the adapter exposes only `"query"` and `"deliverables"` in `instruction.md` and stage prompts.
  - Upstream ships zero verified reference solutions (`claude/meta_eval.json` contains partial evaluation runs only); stage-by-stage oracle solutions in `solution/solve.sh` were authored and independently verified (`reward = 1.000` on all 9 scenarios).
- **Known Limitations:** `parity_experiment.json` is intentionally empty (`[]`) until Stage D approval and matched Stage E runs complete. For Code/6 and Code/7, retain the native self-reported loss separately and compare matched outputs rescored with the same pinned measured-loss grader; do not compare self-reports to measured scores.

### Research prompts and scoring

Research/3 asks the agent to identify companies using the criteria in each stage's rubric. As in the pinned runner, each prompt includes the current rubric, which names expected answers. Interpret this scenario as upstream protocol reproduction. It is outside the proposed parity split. Research/2 keeps its answer rubric private. The adapter formats list deliverables on separate lines; the pinned Research/3 runner formats its raw Python object.

Before each stage, the Docker worker publishes the completed snapshots and an active-stage marker. On interruption, the verifier replays completed snapshots, grades the active workspace when available and assigns zero to unreached stages using the original denominator. The transfer omits the top-level virtual environment, Git metadata and Python caches. The grading worker discards symbolic and hard links without following them; they are absent from the next workspace. Invalid or oversized workspaces lose credit for the current stage. Backend timeouts retain partial standard output. Invalid submissions produce zero with exit status 0. Invalid provider or standard-CLI exit-failure runs are recorded separately. For scientific parity, do not publish the survivor-only Harbor mean: every planned pair must have an attributable outcome, and any unresolved interruption or missing receipt makes the comparison incomplete. Report the planned count, actual valid count, and attrition reasons before retrying an infrastructure-failed pair under a predeclared policy. SII runner exit 0 or an explicitly classified context-limit exit may be scoreable. Malformed state and unattributed crashes/process kills make the Harbor run invalid; a raw signal cannot establish whether an agent or infrastructure caused it. Native receipts separately flag provider failure and unattributed runner failure. A failed tool inside a completed turn and an enclosing agent-timeout outcome retain their usual evaluation semantics. An explicit context limit is an empty reply in all nine scenarios; files already written count and the original scenario-specific retry/stop rules apply. The SDK history carries over. Per-turn exit status, outcome and up to 16384 characters of assistant text are recorded in agencybench-turns.jsonl; forwarded secrets are redacted, and raw bridge stderr and prompts are not logged separately. Treat trial logs as private. Ordinary failed turns in Backend/1–3, Code/1 and Research/2–3 are treated as empty replies; other scenarios stop. Java program probes use a ten-second wall clock cap and retain partial stdout. Docker remains mandatory.

### SII configuration

Pass credentials through the job environment. Keep them out of task directories and command lines. Set one matched key and URL pair using `SII_AGENT_API_KEY` with `SII_AGENT_API_BASE_URL`, `SII_OPENAI_API_KEY` with `SII_OPENAI_BASE_URL`, or `OPENAI_API_KEY` with `OPENAI_BASE_URL`. Explicit agent settings take precedence over inherited variables. Harbor's `-m` selects the model.

Code/6, Code/7 and MCP/2 default to `USE_OPENAI_WITH_SII_TOOLS` and require `SII_USERNAME` and `SII_PASSWORD`. Other scenarios default to `USE_OPENAI`. The adapter uses the pinned task configuration's helpful-assistant prompt and 1,000 turns. The adapter also enforces 180,000 ms of provider inactivity (each pending tool suspends that timer until its corresponding result, and the ordinary trial deadline continues to bound long or hanging tools) across all nine, including the three tool scenarios whose Python builders leave this field to the SDK. Override with `SII_AUTH_TYPE`, `SII_SYSTEM_PROMPT`, `SII_MAX_TURNS` and `BRIDGE_TIMEOUT_MS`. The SDK checks configuration before the first turn. This check cannot confirm live provider access.

### Offline tests

From `src/agencybench`, run `uv run pytest -q -rs`. Core tests use synthetic inputs. Integration tests skip when the pinned sources are unavailable. To include them, set `AGENCYBENCH_UPSTREAM_ROOT` to the root of the checkout named above, or put it at `../upstream/AgencyBench` relative to the adapters repository. The fixture verifies scoring inputs without downloading anything. Harbor policy tests additionally need Harbor 0.27.0. Native execution tests require a dedicated Docker grading container.

## Installation / Prerequisites

- Python 3.11+ and `uv`
- Harbor CLI (`harbor --version` >= 0.27.0)
- Docker Engine and Compose for Linux containers

## Troubleshooting

- **Claude Code Bash.** The Claude image explicitly enables sandboxed Bash (auto-allow only if sandboxed; unsandboxed execution disallowed) under a root-owned managed policy, with project/local settings disabled. A non-root bubblewrap preflight must succeed inside the current Docker isolation before a turn starts; an incompatible kernel is an infrastructure error, not a model score. WebSearch/WebFetch are not automatically approved; tool access remains a separate requirement for those evaluations.
- **Codex starts but cannot write.** The pinned CLI requires its Linux workspace-write sandbox. The dedicated preflight calls `codex sandbox linux --full-auto -- /bin/true` before sending a prompt. An incompatible runtime is an infrastructure failure, not a zero reward. Use a compatible Linux runner; do not disable sandbox protections. CLI exit status alone is not evidence that a workspace operation succeeded.

- **Missing upstream checkout:** Pass `--upstream-dir /path/to/AgencyBench` or set `AGENCYBENCH_UPSTREAM_ROOT`.
- **Invalid submissions.** The verifier rejects unsafe inputs and reports a zero reward. Environment failures do not create reward files.
- **Stage snapshots missing:** When running `nop` or a single-turn agent without `AgencyBenchAgent`, the verifier evaluates `/workspace` directly without faking intermediate stages.

## Citation

```bibtex
@article{li2026agencybench,
  title={AgencyBench: Benchmarking the Frontiers of Autonomous Agents in 1M-Token Real-World Contexts},
  author={Li, Keyu and Shi, Junhao and Xiao, Yang and Jiang, Mohan and Sun, Jie and Wu, Yunze and Xia, Shijie and Cai, Xiaojie and Xu, Tianze and Si, Weiye and others},
  journal={arXiv preprint arXiv:2601.11044},
  year={2026}
}
```

## Authors & Contributions

- Adapter owner: [`Breevio`](https://github.com/Breevio) (`breeviii`, v2.0 Adapter List row 173).
