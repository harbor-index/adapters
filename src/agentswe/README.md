## AgentSWE → Harbor Adapter

## Overview

[AgentSWE](https://github.com/VectorSpaceLab/AgentSWE) ([arXiv:2610.13361](https://arxiv.org/abs/2610.13361), Apache-2.0)
evaluates coding agents as agent builders. This adapter turns each AgentSWE task into one Harbor task, from upstream
commit [`6643c739`](https://github.com/VectorSpaceLab/AgentSWE/tree/6643c7398b2d7dd58b32b6a3a829e564ab68a23f).

- Upstream has 25 tasks: Creation (10), Editing (10) and Optimization (5).
- This release includes 20 of them. [Task coverage](#task-coverage) lists them and gives the reason for each task
  left out.
- Reward = held-out score / 100, in [0, 1]. An Optimization delivery that scores below the starter gets 0; the signed
  score stays in `agentswe_result.json`.

## What is AgentSWE?

In each task the agent under test, the Builder, receives a requirement and a few public example cases. In one
session it builds (Creation), extends (Editing) or improves (Optimization) a task-specific agent, and it can submit
that agent for feedback on the public cases. When the session ends, its last accepted submission is frozen and run
on held-out cases. Creation and Editing score the held-out results from 0 to 100 with validity checks and an LLM
judge; Optimization scores how much the delivery improves on the starter agent. Every delivered agent calls the same
fixed runtime model, so the scores reflect what the Builder built.

## Adapter Features

- **Upstream files, unchanged:** the Builder prompt (`instruction.md`), the public package, the dev controller, the
  cases, rubrics and evaluators are upstream's files at the pinned commit, with upstream's `lite-v1.1` profile.
- **One trial per task:** the Builder works in `main`. Upstream's dev controller runs in an `evaluator` sidecar and
  answers `submit_dev_candidate` with upstream's feedback. When the Builder's session ends, the delivery is frozen
  and run on the held-out cases, which the Builder's container never holds.
- **Evaluation keys stay out of the Builder's container:** the runtime and judge keys live only in the containers
  that evaluate.
- **Builder agents:** any Harbor agent can be the Builder. `agentswe.codex_agent:AgentSWECodex` is upstream's Codex
  Builder (Codex 0.144.1 with upstream's model catalog and configuration generator, vendored in `codex_builder/`)
  ported to Harbor; the parity experiments use it. It reaches its model through a broker in the sidecar, and in
  Optimization tasks it resumes the Codex session after an early exit, as upstream's `ResumableCodex` does.
- **Failures are not zeros:** a provider or evaluator failure withholds the reward instead of scoring 0, as upstream
  does. A Builder that delivered no accepted submission is scored only when its
  [session record](#session-record) says that it finished or reached its limit.
- **Isolation:** no `--privileged` container and no Docker socket. The `evaluator` sidecar of the Editing tasks has
  `CAP_SYS_ADMIN` and `CAP_NET_ADMIN` and runs without AppArmor or seccomp profiles; the Builder's container never does.

## Generated Task Structure

```
datasets/agentswe/<task-id>/
├── task.toml         # Builder session limit, separate verifier, freeze hook
├── instruction.md    # upstream's Builder prompt
├── environment/      # Builder image, evaluator sidecar, public package
├── solution/         # solve.sh: the oracle's submission (see Notes & Caveats)
└── tests/            # verifier image with the held-out cases, test.sh
```

## Run Evaluation / Harness

From the registry:

```bash
harbor run -d agentswe/agentswe -a <agent> -m "<model>"
```

From generated tasks (see below), at the repository root:

```bash
# Oracle
harbor run -c src/agentswe/run_agentswe.yaml

# AgentSWECodex as the Builder, as in the parity experiments
uv run --project src/agentswe --extra parity harbor run -p datasets/agentswe \
  --agent agentswe.codex_agent:AgentSWECodex -m gpt-5.6-sol --ak version=0.144.1 --ak reasoning_effort=xhigh
```

Model providers are read from the environment of the `harbor` process; pass `--yes` to accept the verifier's
environment in non-interactive runs.

| Variable | Used for | Default |
|---|---|---|
| `AGENTSWE_RUNTIME_BASE_URL`, `_API_KEY`, `_MODEL`, `_EFFORT` | the model every delivered agent calls | official DeepSeek API, `deepseek-flash`, `high` |
| `AGENTSWE_JUDGE_BASE_URL`, `_API_KEY`, `_MODEL`, `_EFFORT` | the LLM judge | official DeepSeek API, `deepseek-flash`, `max` |
| `AGENTSWE_BUILDER_BASE_URL`, `_API_KEY`, `_MODEL`, `_EFFORT` | the Builder's model (`AgentSWECodex` only) | unset, effort `xhigh` |
| `AGENTSWE_SEARCH_BASE_URL`, `_API_KEY` | search in `web-research-report`, `document-to-editable-pptx` and `browsecomp` | `https://google.serper.dev`, key unset |

## Usage: Create Task Directories

```bash
cd src/agentswe
uv run agentswe --output-dir ../../datasets/agentswe
```

- `--split full|lite|parity`: the dataset's 20 [included](#task-coverage) tasks (default), upstream's 8-task
  AgentSWE-Lite subset, or the 5 parity tasks.
- `--task-ids <id>...`: only these tasks (upstream id or short name, e.g. `repo`). The 5 tasks outside the dataset are
  generated only when named here.
- `--upstream-dir <dir>`: an existing AgentSWE checkout at the pinned commit; otherwise it is cloned into
  `--cache-dir` (default `~/.cache/harbor-agentswe`). Generating Editing tasks needs Git 2.28 or later.
- `--output-dir`, `--overwrite`, `--limit`, `--profile` (default `lite-v1.1`).

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| agentswe-codex@0.144.1 | gpt-5.6-sol | held-out mean score | 3 | 5 (`db`, `pdf`, `formal`, `schema`, `web`) | 32.56 ± 2.44 | 35.16 ± 5.23 |

A run's score is the mean of the five tasks' held-out means; the table gives mean ± sample SEM over runs. Per task:

| Task | Original runs | Harbor runs |
|---|---|---|
| `database-analytics` | 16.7, 60.0, 34.2 | 7.3, 68.2, 0.0 |
| `scientific-pdf-translation` | 42.3, 34.3, 39.2 | 15.0, 27.0, 55.3 |
| `formal-theorem-proving` | 66.3, 66.7, 83.0 | 83.3, 83.3, 66.7 |
| `schema-guided-web-extraction` | 13.3, 16.7, 10.0 | 19.3, 20.2, 13.3 |
| `web-research-report` | 0.0, 0.0, 5.7 | 0.0, 12.8, 55.7 |
| Run score | 27.72, 35.54, 34.42 | 24.98, 42.30, 38.20 |

The run ranges overlap (original 27.72–35.54, Harbor 24.98–42.30). On `web`, four of the six Builders (original
runs 1 and 2, Harbor runs 1 and 2) delivered solvers that fail at least five of the six held-out cases outright, so
that task's mean rests on one build per side.

- **Setup (both sides):** Builder Codex 0.144.1 with `gpt-5.6-sol` (effort `xhigh`); runtime and judge
  `deepseek-v4.1-flash-1017`; 2 h Builder session, up to 10 dev rounds, 6 held-out cases per task.
- **Scope:** parity covers Creation only. No Editing or Optimization task has a parity run.
- **Subset:** `repo` and `vuln` were left out because the parity host's kernel lacks Landlock; `gui` and `pptx` have
  no parity runs. `qa` was dropped on 2026-12-01: on this host upstream's trusted browser check often ran into its 90 s
  limit, which withholds the whole run. Its attempts are [listed below](#qa-attempts).
- **Repeated runs:** a run was repeated only after an infrastructure failure (a withheld score, a search key or
  certificate fault on the host, a reboot, a duplicate start), and the first completed run of each seed counts, with
  one exception. Three original `web` runs, one per seed, had completed with 0.0 and were excluded, because every web
  search had failed on a certificate the host had signed; their counted repeats scored 0.0, 0.0 and 5.7. In all, 2
  Harbor runs and 18 original runs of the five tasks were repeated. A Builder that reached the 2 h limit counts and
  was never repeated. The artifacts list every repeated run and its reason.
- **Original-side revision:** the runs used `6643c739` plus [`parity/original_side.patch`](parity/original_side.patch),
  so their result files name local commits and `repo_dirty: true`: `bcd705f` for run 1 of `db`, `pdf`, `formal` and
  `schema` and run 2 of `formal`; `9415cae` for the other ten.
  The patch lets upstream run on the parity host: a Docker root for the snap package, an optional
  `no-new-privileges` switch and a search-front key mode, each off unless its environment variable is set, and a mirror
  host for three images with unchanged digests (the uncommitted part). `bcd705f` lacks only the search-front key mode.
- **`comparable: false`** in the original result files is upstream's own flag: `lite-v1.1` names `deepseek-flash`, not
  `deepseek-v4.1-flash-1017`, and covers only `db` and `pdf` of these tasks. The two sides are comparable with each
  other, not with the paper's numbers.
- **Session limit in the launch files:** `builder_session_sec: 28800` there is the nominal value of upstream's
  `task.json`. The runs had `AGENTSWE_BUILDER_TIMEOUT_SEC=7200`, which replaces it.
- **Models:** the parity runs pinned the dated `deepseek-v4.1-flash-1017`; the task default is `deepseek-flash`, the
  name in upstream's profile and the only one the Editing evaluators accept. Set `AGENTSWE_RUNTIME_MODEL` and
  `AGENTSWE_JUDGE_MODEL` to reproduce the parity setup. `gpt-5.6-sol` is the provider's undated name.
- **Artifacts:** [harborframework/parity-experiments#327](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/327).
  The bundle exceeds that repository's file limit, so it is mirrored at
  [wannabeyourfriend-hf/agentswe-parity-experiments](https://huggingface.co/datasets/wannabeyourfriend-hf/agentswe-parity-experiments).
- **Pull requests:** [adapter](https://github.com/harbor-index/adapters/pull/60),
  [dataset](https://github.com/harbor-framework/harbor-datasets/pull/322).
- **Adapter revision:** the Harbor runs used task directories byte-identical to those generated at `b30dda3`. Later
  commits change where the Builder's environment is archived (in the evaluator, not in the Builder's container), mount
  the controller volume read-only and withhold the score of a session that failed or left no evidence of its end.
  Prompts, cases and evaluators of the Creation tasks are the same, and all 15 counted Harbor sessions had accepted
  submissions and finished or reached their limit.
- Harbor's built-in `codex` agent also works as the Builder: one run with `deepseek-v4.1-flash-1017` as the Builder's
  model scored 16.7 on `db` and 20.0 on `qa`.

<a id="qa-attempts"></a>The `qa` attempts, which count nowhere:

| Side | Run | Attempts, in order |
|---|---|---|
| Harbor | 1 | browser check timed out (1 case), (2 cases), (3 cases); cancelled minutes before the host went down for a reboot; cancelled |
| Harbor | 2 | browser check timed out (1 case); 56.0 |
| Harbor | 3 | browser check timed out (1 case), (1 case); every case had a broker failure; cancelled minutes before the reboot; cancelled |
| Original | 1 | withheld (a held-out case without a reward file); 0.0; started once more before the 0.0 was registered, no result |
| Original | 2 | 56.2 |
| Original | 3 | 23.3 |

Reproduction:

```bash
# Original side: upstream at the pinned commit
git clone https://github.com/VectorSpaceLab/AgentSWE.git && cd AgentSWE
git checkout 6643c7398b2d7dd58b32b6a3a829e564ab68a23f
# Only for a host like the parity one: git apply <adapter>/parity/original_side.patch
cat >> .env <<'EOF'
AGENTSWE_PROFILE=lite-v1.1
AGENTSWE_DEFAULT_BASE_URL=<runtime and judge provider>/v1
AGENTSWE_DEFAULT_API_KEY=<key>
AGENTSWE_RUNTIME_MODEL=deepseek-v4.1-flash-1017
AGENTSWE_JUDGE_MODEL=deepseek-v4.1-flash-1017
AGENTSWE_CREATION_RUNTIME_MODEL=deepseek-v4.1-flash-1017
AGENTSWE_CREATION_JUDGE_MODEL=deepseek-v4.1-flash-1017
AGENTSWE_RUNTIME_MODEL_ALIASES=deepseek-flash
AGENTSWE_BUILDER_BASE_URL=<builder provider>/v1
AGENTSWE_BUILDER_API_KEY=<key>
AGENTSWE_BUILDER_MODEL=gpt-5.6-sol
AGENTSWE_BUILDER_EFFORT=xhigh
AGENTSWE_SEARCH_API_KEY=<Serper key>
EOF
for task in db pdf formal schema web; do python3 -m agentswe setup $task; done
for task in db pdf formal schema web; do for seed in 1 2 3; do
  AGENTSWE_BUILDER_TIMEOUT_SEC=7200 python3 -m agentswe run $task --builder codex --seed $seed
done; done
python3 -m agentswe status

# Harbor side (the same provider settings as AGENTSWE_RUNTIME_*, AGENTSWE_JUDGE_*, AGENTSWE_BUILDER_*)
cd src/agentswe && uv run agentswe --split parity --output-dir ../../datasets/agentswe-parity && cd ../..
uv run --project src/agentswe --extra parity harbor run -c src/agentswe/run_agentswe_parity.yaml --yes
```

## Notes & Caveats

- **Oracle:** AgentSWE has no reference solutions: the paper prescribes no reference implementation, and upstream
  publishes no deliveries. `solution/solve.sh` delivers as a Builder would, so the oracle run checks that submission,
  freezing and held-out scoring work end to end. In Creation tasks it leaves its delivery in the workspace without
  asking for dev feedback, and writes the [session record](#session-record) itself. The delivery implements
  nothing (Creation: a valid null agent; Editing: a minimal delivery, or upstream's reference patch for `deeptutor`
  and `dyad`; Optimization: the starter, for the 5 required rounds), so the reward is 0 on most tasks.
  `ai-scientist` scores its held-out cases only for a product that runs, so its delivery is a small one written from
  the task's public contract and dev cases only.
- <a id="task-coverage"></a>**Task coverage:** a task is included when an oracle run scored its held-out cases
  without an exception, and a Builder run on it ended without an adapter failure. The latest oracle run of
  `openwiki-change-impact`, at `5999e50`, was withheld: upstream's evaluator keeps 1 MiB of a case's process trace and
  voids the case when more is written, and one held-out case wrote 2.4 MB. The run before it was withheld for three
  cases recorded as infrastructure failures. An earlier build of the task scored 0.0.

  | Family | Included | Not included |
  |---|---|---|
  | Creation | all ten: `repository-bug-repair`, `database-analytics`, `scientific-pdf-translation`, `evidence-grounded-document-qa`, `schema-guided-web-extraction`, `formal-theorem-proving`, `desktop-gui-automation`, `web-research-report`, `document-to-editable-pptx`, `authorized-vulnerability-validation` | — |
  | Editing | `deeptutor-adaptive-remediation`, `aider-worktree-transaction`, `openwiki-change-impact`, `deepcode-claim-traceability`, `claude-policy-provenance`, `dyad-acceptance-driven`, `ai-scientist-reproducibility-gate` | `openhands-effect-recovery`, `codex-execution-residual`, `openclaw-channel-handoff` |
  | Optimization | `tau3-retail`, `pinchbench-openclaw`, `browsecomp` | `osworld`, `terminalbench` |

  - `openhands`: upstream often withholds its Result, because held-out cases fail intermittently at product-server
    startup (EPIPE).
  - `openclaw`: upstream accepts a submission only from a live Codex session, so the oracle cannot submit, and no
    Builder run has reached the held-out cases. A session of any other agent is withheld, an empty one too.
  - `codex`, `osworld`, `terminalbench`: no run has reached the held-out cases yet.
- **Differences from upstream:**
  - Upstream's controller runs inside the task, in the `evaluator` sidecar, instead of on the evaluation host. The
    per-case jobs it starts run as processes in the evaluator containers instead of in containers of their own;
    each step keeps its own mounts, user and network policy.
  - Editing tasks: the host's systemd and Docker, which upstream's Editing evaluators use, are replaced inside the
    sidecar (cgroup v2 scopes, bubblewrap containers). The Builder is the Harbor agent, so a submission is bound to
    the Harbor agent session instead of a Codex rollout.
  - <a id="session-record"></a>Upstream reads from its own Builder trial whether the Builder failed, and gives a failed
    run no score. Harbor does not tell a verifier that the agent failed, so the verifier reads
    `/logs/agent/agentswe_session.json`: `{"status": "started"}` while the session runs, then `"completed"` or
    `"session_limit"`. `AgentSWECodex` writes it, and another agent can. A record that still says `started` withholds
    the score, before and after a submission. Without a record, a run with no accepted submission (Optimization: fewer
    than the 5 required rounds) is withheld, and a run with one is scored on its delivery, even if the agent failed
    later: that case cannot be told from a finished session, and upstream would withhold it.
  - The Builder session is 2 h for Creation and Editing (upstream: 8 h and 5 h; `--agent-timeout-multiplier 4` or
    `2.5` restores them) and 16 h for Optimization, as upstream. As upstream, an Optimization run is scored only
    after its 5 dev rounds.
  - Creation tasks run the held-out cases one at a time (upstream: two at a time); only the wall time changes.
- **Upstream issues found:** the GUI evaluator passes random tokens as separate arguments, and argparse rejects one
  that starts with `-` (one case in 32); the adapter passes them as `--option=value`. `deeptutor`'s reference patch
  fails every held-out case, upstream too: its `mastery_remediation_status` tool requires a `topic_id` that the case
  fixtures omit.
- **Variance:** one build can score very differently from the next; compare means over several runs.

## Installation / Prerequisites

- Linux x86-64 host with Docker Compose ≥ 2.20 and about 20 GB of disk per task (`dyad` about 20 GB more).
- `repository-bug-repair` and `authorized-vulnerability-validation` need Linux 5.13+ (Landlock) on the Docker host;
  without it every real delivery ends as an evaluator error and its score is withheld.
- Editing tasks need a cgroup v2 Docker host. Their `evaluator` sidecar runs with `CAP_SYS_ADMIN` and `CAP_NET_ADMIN`
  and without AppArmor or seccomp profiles, which upstream's sandboxes need; the Builder container and the verifier
  get neither.
- Harbor 0.27.0, or the adapter's environment: `cd src/agentswe && uv sync --extra parity`.
- Provider keys (see the table above). Editing tasks require the official DeepSeek API (`deepseek-flash`) for the
  runtime and the judge, which is the default. `web-research-report` and `document-to-editable-pptx` need a
  Serper-compatible search key.

## Troubleshooting

- **The verifier exits without a reward:** an evaluator-side failure (provider error, broker failure, missing
  evidence) withholds the score; see `verify.log` in the trial's `verifier/` directory.
- **A trial without an accepted submission has no reward:** the agent left no [session record](#session-record), so the
  verifier cannot tell whether it finished or failed, or the record says that it failed.
- **A trial with an agent error has a reward:** an agent without a session record failed after an accepted submission,
  and the trial is scored on what it delivered; check `exception_info` in the trial's `result.json`.
- **Image builds behind a proxy or mirror:** set `AGENTSWE_DOCKER_REGISTRY` and `AGENTSWE_BUILD_PROXY`;
  `AGENTSWE_APT_MIRROR`, `AGENTSWE_UBUNTU_MIRROR`, `AGENTSWE_CONDA_CHANNEL`, `AGENTSWE_PIP_INDEX_URL`,
  `AGENTSWE_NODE_DIST_URL`, `AGENTSWE_NPM_REGISTRY` and `AGENTSWE_CFT_BASE_URL` follow upstream's build arguments.
- **`submit_dev_candidate` reports the controller missing:** the `evaluator` sidecar failed to start; check its logs.

## Citation

```bibtex
@misc{wang2026agentswe,
  title         = {AgentSWE: Can Coding Agents Build the Agent You Actually Want?},
  author        = {Jiahao Wang and Hongjin Qian and Yuyang Hu and Jiajun Zhang and Zheng Liu},
  year          = {2026},
  eprint        = {2610.13361},
  archivePrefix = {arXiv},
  url           = {https://arxiv.org/abs/2610.13361}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Zixuan Wang](https://github.com/wannabeyourfriend).

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines

## Acknowledgement

AgentSWE was created by Jiahao Wang, Hongjin Qian, Yuyang Hu, Jiajun Zhang and Zheng Liu. The vendored
`codex_builder/` (Codex provider agent, configuration generator and model catalog) is upstream's `builders/codex` code
under the Apache-2.0 license.
