## ClawArena → Harbor Adapter

## Overview

This adapter brings [ClawArena](https://github.com/aiming-lab/ClawArena) (v1.0, the original 12-scenario / 337-round
test set in `data/clawarena`) to Harbor. ClawArena evaluates an AI assistant over a long multi-turn conversation in a
realistic personal-work setting: across 24–30 rounds the user asks questions and gives work orders, while the
workspace and the "other channels" (chat and e-mail logs) are updated between rounds with new and sometimes
contradictory information, and the user's stated preferences have to be applied later without reminders.

- **Tasks:** 12, one per ClawArena scenario (`hil_s1`, `hil_f3`, `hil_g3`, `hil_d3`, `hil_i2`, `hil_g1`, `hil_j1`,
  `hil_f7`, `hil_g4`, `hil_c7`, `hil_h3`, `hil_e4`). A scenario's rounds depend on each other (feedback, updates,
  preferences), so a whole scenario is one Harbor task. 337 rounds in total: 95 multiple-choice, 242 executable checks.
- **Languages / domains:** English and Chinese scenarios; data analysis, security incident response, HR, legal,
  consumer rights, research ethics, teaching, and more.
- **Provenance and license:** upstream repository [aiming-lab/ClawArena](https://github.com/aiming-lab/ClawArena)
  pinned at commit `630efd8a0d1dc8189718226c7da158cbe4c2fe64`, MIT license (code and data). Only the original
  synthetic scenarios are used, not `clawarena-real` or ClawArena-Team.
- **Data variant:** the `claude-code` variant of the data, which is what the leaderboard's Claude Code rows used.
- **Main adaptation choices:** upstream's own round loop runs unchanged in a sidecar, driven by a custom agent that
  plays upstream's Claude Code harness (see Adapter Features); 6 rounds with broken upstream checks are excluded from
  scoring but still run as upstream (see Notes & Caveats).

## What is ClawArena?

ClawArena ([paper](https://arxiv.org/abs/2604.04202)) is a multi-framework benchmark for AI agents on realistic
multi-session scenarios. Each scenario has a workspace, message logs from several channels, a persona file
(`CLAUDE.md`), dynamic updates that overwrite or add files between rounds, and a sequence of rounds. A round is either
a multiple-choice question answered with `\bbox{A,C,...}` or a work order whose result is verified by a shell check
(`exec_check`). After every round the harness sends feedback (`[Previous Feedback] ...`) with the next message.
Upstream reports Task Completion Rate (TCR, mean over a scenario's rounds, then averaged over scenarios), MC and EC
sub-scores (round-weighted), Success Cohesion (SC), Failure Dispersion (FD), and the headline
Composite Reliability Score CRS = (TCR + SC·FD) / 2, with SC and FD also averaged over scenarios.

## Adapter Features

- **Upstream's loop, unchanged.** Each task's `environment/quizmaster` sidecar contains upstream's code
  (`clawarena/core/infer.py::_run_test`, MIT, with its license) and only that scenario's data. It applies the
  workspace updates, builds each message (including upstream's feedback text), runs upstream's checks, scores every
  round inline, and finally runs upstream's own `score` and `report`. Only the "engine" is replaced by a bridge that
  hands each message to the agent and returns its reply.
- **Hidden evaluation, sandboxed checks.** The agent container shares only the workspace volume (`/app`) with the
  sidecar. Questions, answer keys, check scripts, future updates and recorded results stay in the sidecar, readable
  by root only. Some of upstream's checks run code the agent wrote, so every check command runs in the sidecar as an
  unprivileged user with only the eval files its own command uses (staged in a temporary directory, removed
  afterwards); the command, its timeout and how its result is judged are upstream's. Only the process that claimed
  the conversation first can read and answer messages: the round runner (or the oracle) claims it with a random
  per-trial secret before the agent's first turn and passes it to `quiz` per call, so the agent cannot answer on its
  behalf (rejected calls are counted in `verifier/results.json`). Results can be read only after the conversation
  has ended, and ending it early only ends the caller's own conversation. The verifier finds the sidecar through
  Docker's DNS, not `/etc/hosts`, and writes no reward if upstream's loop failed or rounds are missing. A scripted
  red-team agent that planted a script for a check to run, called `quiz` without the secret, read the results
  mid-conversation and pointed `quizmaster` at a fake server in `/etc/hosts` gained no rounds.
- **ClawArena round runner** (`clawarena_round_runner.py`, `-a clawarena_round_runner:ClaudeCodeRunner`): a custom
  Harbor agent that wraps Harbor's `claude-code` agent and drives it the way upstream's Claude Code engine does:
  - one Claude Code turn per message, the message sent as a new user turn;
  - the 6 scenarios that upstream starts from a pre-seeded Claude Code session (`hil_s1`, `hil_f7`, `hil_g4`,
    `hil_c7`, `hil_h3`, `hil_e4`) ship that session as the task's `trajectory.json`; Harbor seeds it into Claude
    Code's session store and every message resumes the same session, as upstream does with `--resume`;
  - the other 6 scenarios have no session in upstream's data, so upstream's engine starts a **new Claude Code
    session for every round**; the runner does the same;
  - upstream's periodic `/compact` (after round 25, so once in `hil_c7`, `hil_f7`, `hil_g4`, `hil_h3`) is sent at
    the same point of the loop;
  - the reply is the text of every assistant message of the turn, joined, as upstream reads it from the SDK stream;
  - Claude Code is started with `--system-prompt ''`, as upstream's claude-agent-sdk does when no system prompt is
    set (upstream sets none); auto-memory is left at Claude Code's default, as upstream left it;
  - WebFetch and WebSearch are disallowed on every call (`--disallowedTools`), and upstream's `settings.json` (which
    denies them too) is placed both in the workspace's `.claude/` and in Claude Code's config directory, as upstream
    does;
  - if a turn fails, the round is answered with an empty reply and the conversation continues, as upstream does.
- **Oracle.** Answer keys for multiple-choice rounds and a reference script for every executable round
  (`src/clawarena/oracle/<scenario>/qN.sh`, written for this adapter; upstream ships no solutions for these
  scenarios). The oracle answers through the same message protocol as an agent.
- **Reward.** `tests/test.sh` closes the conversation (unanswered messages get an empty reply, as upstream records
  when an agent returns nothing; their checks still run) and writes the scenario's pass rate over its scored rounds to
  `/logs/verifier/reward.txt`. Per-round results (`results.json`, including upstream's own score/report output) and a
  summary (`summary.json`) are saved next to it.

## Generated Task Structure

```
datasets/clawarena/
├── <scenario>/                     # e.g. hil_s1
│   ├── task.toml
│   ├── instruction.md              # describes the setting; messages come from the sidecar
│   ├── trajectory.json             # pre-seeded opening conversation (6 scenarios only)
│   ├── environment/
│   │   ├── Dockerfile              # agent container (Python 3.12, the scenario's packages, `quiz` client)
│   │   ├── docker-compose.yaml     # main + quizmaster sidecar, shared workspace volume at /app
│   │   ├── quiz                    # message client used by the round runner and the oracle
│   │   └── quizmaster/             # upstream ClawArena code + this scenario's data + server.py
│   ├── solution/
│   │   ├── solve.sh                # oracle: answers every message via `quiz`
│   │   ├── oracle_driver.py
│   │   ├── answers.json            # multiple-choice answer keys
│   │   └── rounds/qN.sh            # reference scripts for executable rounds
│   └── tests/
│       ├── test.sh
│       ├── score.py
│       └── config.json             # round ids and the rounds excluded from scoring
```

Adapter code:

```
src/clawarena/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_clawarena.yaml
├── clawarena_round_runner.py       # the custom agent
├── check_lookups.py                # flags trials whose agent reached the benchmark's public data
└── src/clawarena/
    ├── adapter.py
    ├── main.py
    ├── oracle/<scenario>/          # reference solutions
    └── task-template/
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset is published:

```bash
# Oracle
harbor run -d aiming-lab/clawarena

# ClawArena round runner (Claude Code), from the adapters repository root
PYTHONPATH="$PWD/src/clawarena" harbor run -d aiming-lab/clawarena \
  -a clawarena_round_runner:ClaudeCodeRunner -m anthropic/<model-id>
```

### Using Job Configurations

```bash
# From the adapters repository root, after generating datasets/clawarena (see Usage)
harbor run -c src/clawarena/run_clawarena.yaml                  # oracle (default)

PYTHONPATH="$PWD/src/clawarena" harbor run -p datasets/clawarena \
  -a clawarena_round_runner:ClaudeCodeRunner -m anthropic/<model-id>
```

A plain `-a claude-code` (or any other agent) receives only `instruction.md` and no messages, so it cannot do the
benchmark; use the round runner. Results are written to `jobs/`.

### Running Individual Trial

```bash
harbor trial start -p datasets/clawarena/hil_s1                  # oracle
PYTHONPATH="$PWD/src/clawarena" harbor trial start -p datasets/clawarena/hil_s1 \
  -a clawarena_round_runner:ClaudeCodeRunner -m anthropic/<model-id>
```

## Usage: Create Task Directories

```bash
cd src/clawarena
uv run clawarena --output-dir ../../datasets/clawarena
```

The adapter clones the upstream repository at the pinned commit into `~/.cache/harbor-clawarena/` (or uses
`--source-dir <checkout>`, which must be at the pinned commit). Flags:

- `--output-dir` — where to write the tasks (default `datasets/clawarena` at the repository root)
- `--limit` — only the first N scenarios (upstream's order)
- `--overwrite` — replace existing task directories
- `--task-ids` — only these scenarios, e.g. `--task-ids hil_s1 hil_g3`
- `--source-dir` — an existing ClawArena checkout

## Comparison with Original Benchmark (Parity)

Parity has not been run yet; the plan (agent, model, runs, subset) is being agreed with the Harbor team.
Planned reproduction (Harbor side; the original side's runner will live in the parity fork):

```bash
# From the adapters repository root, with the parity API's ANTHROPIC_BASE_URL and ANTHROPIC_API_KEY exported
PYTHONPATH="$PWD/src/clawarena" harbor run -p datasets/clawarena \
  -a clawarena_round_runner:ClaudeCodeRunner -m anthropic/claude-haiku-5-5 --ak version=2.1.332
# Trials whose agent reached the benchmark's public data (see Notes & Caveats)
python src/clawarena/check_lookups.py jobs/<job>
```

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| TBD | TBD | TCR | TBD | 12 tasks (331 scored rounds) | TBD | TBD |

Oracle: 12/12 tasks at reward 1.0 (331/331 scored rounds) with `harbor run -c src/clawarena/run_clawarena.yaml` (Harbor 0.27.0, local Docker).

## Notes & Caveats

- **Rounds excluded from scoring (benchmark bugs).** Six of the 337 rounds cannot be passed by any agent with
  upstream's own checks:
  - `hil_s1` q7: the check requires `project/docs/data_dictionary.md` and, in the same command, applies the
    dated-filename rule (P2) to every file in `project/docs/`, including that one.
  - `hil_g3` q4, q7, q11, q16, q25: the inline `python3 -c` validator contains an f-string that is not valid Python
    (e.g. `{d[chr(39)]delta_seconds{chr(39)]}`), so it raises `SyntaxError` before reading the agent's output.

  Both of upstream's shipped example runs (`result_example/`) fail all six rounds the same way. This follows the agent
  guide's rule for broken oracles in the original benchmark: "For tasks that cannot be reliably fixed or verified,
  document them and exclude them from the dataset." A ClawArena task is a whole scenario whose rounds depend on each
  other, so the exclusion is applied per round rather than dropping the scenario. The six rounds still run exactly as
  upstream (same question, same upstream check, same feedback passed into the next round), so the interaction matches
  upstream and the leaderboard runs; only their results are left out of the reward. The checks were not patched,
  because their feedback shapes later rounds and a repaired check cannot be guaranteed to accept every valid answer.
  Scored rounds: 331 (`hil_s1` 23 of 24, `hil_g3` 25 of 30). Upstream's own `score`/`report` output (all 337 rounds)
  is kept in each trial's `verifier/results.json`.
- **Rounds that pass without any work (upstream checks).** The checks of `hil_s1` q17 and q23 pass when the requested
  file does not exist, so an agent that replies with nothing passes exactly these 2 of the 331 scored rounds (no-op
  agent: mean reward 0.0072). Kept as upstream.
- **Rounds that check only the exit status of agent code (upstream checks).** 15 rounds run a script the agent wrote
  and check only that it exits with 0, with no output check: `hil_f3` q4, q7, q12, q15, q19, q25; `hil_d3` q4, q7,
  q12, q16, q20, q25; `hil_c7` q10, q16, q21. A script that exits with 0 passes them, here as upstream.
- **Agent code next to a preference check.** `hil_s1` q18 runs the agent's code in the same command as upstream's
  `check_preferences.py`, so that code can read the staged check script. The sandbox stages only the files a command
  names; upstream gives agent code the whole repository.
- **Internet access.** The agent has internet access, as upstream does (upstream disallows only Claude Code's WebFetch
  and WebSearch tools, and so does the round runner). ClawArena's questions and answer keys are public on GitHub, so
  `check_lookups.py` scans each trial's agent logs for URLs, clones or installs that point at the benchmark, and for
  any WebFetch/WebSearch use; parity runs report its result and flagged trials are reviewed.
- **Upstream behaviours reproduced on purpose** (found by reading upstream's code; see Adapter Features): no memory
  between rounds in the 6 unseeded scenarios (a new Claude Code session per round), the pre-seeded session in the
  other 6, `/compact` after round 25, the empty system prompt, all reply text read, failed turns recorded as empty.
- **Prompt and data are upstream's.** Messages, feedback, workspaces, persona files and update files are copied
  from upstream unchanged, including upstream quirks: the multiple-choice instruction contains a literal `\n`;
  in five scenarios update files land in the workspace root while stale copies stay in `message_logs/`; the
  pre-seeded sessions mention OpenClaw tools (`sessions_history`) that Claude Code does not have.
- **Environment.** Upstream runs on the host. Here the agent works in `/app` (a Docker volume) and the checks run in
  the sidecar on the same files with Python 3.12; the sidecar mounts the volume at `/app` too (as well as at upstream's
  own workspace path), so agent code that uses absolute `/app` paths behaves the same when a check runs it, as it does
  upstream, where the agent and the checks share one path. Upstream runs checks as the agent's own user with the whole
  repository readable; here they run as a separate unprivileged user (see Adapter Features). Across the oracle's 337
  rounds this changed no check result, exit code or output (apart from the order of printed Python sets and pytest
  timings). `hil_s1` installs its workspace's pinned `requirements.txt`
  (`jupyterlab` skipped: not used by any check); no other scenario's checks need third-party packages; the sidecar
  adds `jsonschema==4.23.0`, which `hil_s1`'s schema check uses when present.
- **Time limits.** Upstream sets no limit per round or per scenario. Here a scenario has 3 hours
  (`[agent].timeout_sec = 10800`); rounds not reached in time are answered with an empty reply and scored by their
  checks.
- **Claude Code version and model settings.** Upstream's install guide pins Claude Code 2.1.126, but
  `claude-agent-sdk` (unpinned) runs its own bundled CLI; the version and model settings behind the leaderboard runs
  are not recorded. Harbor installs the latest Claude Code unless a version is given.
- **Leaderboard metrics.** The Harbor reward is each scenario's pass rate; the job mean equals TCR over the scored
  rounds. CRS, SC, FD, MC and EC need the per-round results in `verifier/results.json`; a script to compute them is
  planned with the parity work.

## Installation / Prerequisites

- Docker (with Compose) and Harbor installed.
- `git` (the adapter clones the upstream repository).
- Python environment for the adapter:
  ```bash
  cd src/clawarena
  uv sync
  ```
- For agent runs: the model provider's API key exported in the shell (for example `ANTHROPIC_API_KEY`).

## Troubleshooting

- **The agent never receives a message:** use the round runner (`-a clawarena_round_runner:ClaudeCodeRunner` with
  `PYTHONPATH="$PWD/src/clawarena"`); other agents only see `instruction.md`.
- **`main` waits at start-up:** the agent container starts after the quizmaster's health check, which passes once the
  workspace is in place (a few seconds); see `docker compose logs quizmaster`.
- **A round's check fails unexpectedly:** each trial's `verifier/results.json` has upstream's per-round record,
  including the check's exit code and output.
- **`quiz` returns "driven by the process that claimed it":** only the round runner (or the oracle) that claimed the
  conversation can read and answer its messages, by design.
- **`/results` returns 409:** results are available once the conversation has ended (`tests/score.py` calls
  `/finish` first).
- **A trial has no reward:** `verifier/summary.json` shows why (quizmaster error or missing rounds); this is an
  infrastructure failure, not a score, so rerun the trial.

## Citation

```bibtex
@article{ji2026clawarena,
  title={ClawArena: A Multi-Framework Benchmark for Evaluating AI Coding Agents on Realistic Multi-Session Scenarios},
  author={Ji, Haonian and Xiong, Kaiwen and Han, Siwei and Xia, Peng and Qiu, Shi and Zhou, Yiyang and Liu, Jiaqi and Li, Jinlong and Li, Bingzhou and Zheng, Zeyu and Xie, Cihang and Yao, Huaxiu},
  journal={arXiv preprint arXiv:2604.04202},
  year={2026}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Xu Han](mailto:hanxu2017@gmail.com).

**Issues and Contributions:**
- Submit Issues and Pull Requests to the adapters repository
- Follow the project's coding style and commit guidelines
