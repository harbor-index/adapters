## AgentSWE → Harbor Adapter

## Overview

AgentSWE evaluates coding agents as *agent builders*: a Builder (a code-agent harness plus model) receives a
natural-language requirement and a few public example cases, develops a task-specific agent in one long session with
authoritative development feedback, and the frozen agent it delivers is then run on held-out cases that cover the
rest of the requirement. Scores come from deterministic gates plus a requirement-derived rubric applied by an LLM
judge (0–100 per case; a run's score is the mean over its held-out cases).

- **Source:** [VectorSpaceLab/AgentSWE](https://github.com/VectorSpaceLab/AgentSWE) at commit
  [`6643c739`](https://github.com/VectorSpaceLab/AgentSWE/tree/6643c7398b2d7dd58b32b6a3a829e564ab68a23f)
  (Apache-2.0), paper [arXiv:2610.13361](https://arxiv.org/abs/2610.13361).
- **Upstream size:** 25 tasks in three families: Creation (10), Editing (10) and Optimization (5). AgentSWE-Lite is an
  8-task subset (Creation `repo`, `db`, `pdf`; Editing `deeptutor`, `aider`, `openwiki`; Optimization `tau3`,
  `pinch`).
- **This adapter:** one Harbor task per AgentSWE task. This release adapts the ten Creation tasks, including the three
  Creation tasks of AgentSWE-Lite, `repository-bug-repair` (`repo`), `database-analytics` (`db`) and
  `scientific-pdf-translation` (`pdf`), the Editing tasks marked adapted in [Task coverage](#task-coverage), and
  three Optimization tasks: the two of AgentSWE-Lite, `tau3-retail` (`tau3`) and `pinchbench-openclaw` (`pinch`), and
  `browsecomp`. [Task coverage](#task-coverage) lists all 25 tasks with what upstream's evaluation of each one
  requires.
- **Main adaptation:** upstream runs every task through Harbor, orchestrated by a host-side controller that starts up
  to 23 Harbor jobs per task. Here that controller runs inside the task, unchanged: upstream's `one_stop.py` and each
  task's own `adapter.py` drive the dev rounds in an `evaluator` sidecar and the held-out evaluation in a separate
  verifier, and the per-case jobs they launch run as local processes. A task is one Harbor trial. Prompts, cases,
  rubrics, harnesses and scoring scripts are the upstream files at the pinned commit. The Optimization family works
  the same way with upstream's `runners/optimization` controller (see [Optimization family](#optimization-family)).

## What is AgentSWE?

AgentSWE (*Can Coding Agents Build the Agent You Actually Want?*) measures whether a coding agent can deliver an agent
that actually satisfies a requirement, not just one that passes the examples it was shown. Each task is a commission:
the Builder gets the requirement documents and two public development cases, may submit its candidate for
authoritative evaluation on those cases (up to 10 accepted submissions for Creation), and its final delivery is frozen
and run on six held-out cases. Every delivery calls the same fixed runtime model through an evaluator-owned broker,
so differences in scores come from what the Builder built (prompts, tool orchestration, state handling, output
validation). Creation tasks start from an empty workspace; Editing tasks extend real open-source agents; Optimization
tasks improve an agent's score on an existing benchmark.

## Adapter Features

```mermaid
flowchart LR
    subgraph trial["One Harbor trial"]
        B["main: Builder<br/>(AgentSWECodex or any Harbor agent)"]
        E["evaluator: upstream DevController,<br/>broker stack, per-case jobs"]
        W["evaluator-worker:<br/>second per-case job slot"]
        V["separate verifier: upstream<br/>run_adapter_phase on held-out cases"]
        B -- "submit_dev_candidate" --> E
        E -- "dev feedback" --> B
        E <-- "two cases at a time" --> W
        B -- "collect hooks: freeze" --> V
    end
    V --> R["reward = held-out mean / 100"]
```

- **Pinned upstream, generated tasks:** `agentswe` clones AgentSWE at the pinned commit (or uses `--upstream-dir`) and
  copies each task's upstream files into the generated task; the configuration profile (`lite-v1.1` by default) is
  applied as upstream does (overlay files replace base files).
- **Builder session:** the task's `instruction.md` is upstream's Builder prompt (`one_stop.builder_instruction`),
  byte for byte. The Builder sees `/builder-package` (requirement documents and public dev cases) and a writable
  private copy of the task's environment, and writes its agent to `/workspace/submission`. The environment paths and
  variables are the ones upstream gives its Builder container, computed with upstream's own `one_stop.builder_compose`
  and `runtime_contract.prepare_compose`.
- **Authoritative dev feedback:** `submit_dev_candidate` talks to upstream's `one_stop.DevController` in the
  `evaluator` sidecar over a socket on a shared volume (same CLI, feedback text, round limit and idempotency rules).
  Each dev round runs upstream's `one_stop.run_adapter_phase`, which drives the task's `adapter.py` exactly as on the
  host. The sidecar holds the dev cases, rubric, broker stack and provider keys; the Builder container holds none of
  them.
- **Per-case jobs as processes:** upstream's `adapter.py` stages each case as a Candidate job and an Eval job and runs
  them with `harbor run --config <job>`. Inside the task, that command (`agentswe_harbor.harbor`) runs each staged job
  as Harbor would with its oracle agent and a separate verifier: `solution/solve.sh`, then `tests/test.sh`, with every
  mount and environment variable of the job's compose files recreated for that step only, and the trial written in
  Harbor's layout for upstream's collectors. As upstream does (`n_concurrent = 2`), dev rounds run two cases at a time:
  one in the `evaluator` sidecar and one in `evaluator-worker`, a second container from the same image. Candidates run
  as an unprivileged user that cannot read the evaluator's files. Each step gets the network policy of its per-case
  `task.toml` (Candidate: the loopback host only; verifier: no network): its processes run in a group whose egress
  other than loopback an nftables rule rejects, the mechanism Harbor's egress control uses for a container.
- **Freeze and held-out evaluation:** after the Builder exits, a `[[verifier.collect]]` hook calls upstream's
  `freeze_after_builder_exit` in the sidecar. The frozen delivery, the Builder's environment and the dev records are
  passed to a separate verifier (`tests/Dockerfile`, the only image with the held-out cases), which checks both
  digests and runs upstream's `run_adapter_phase` on the held-out cases. Reward = held-out mean / 100. The
  environment travels as a tarball; tar skips Unix sockets, which upstream's digest records (a killed .NET process
  leaves one in its temporary directory), so the sidecar lists them at freeze time and the verifier binds them again.
- **Upstream broker topology:** Candidate → evaluator broker (`runners/creation/broker_v2.py`) → runtime role broker
  (`broker/agentswe_broker`) → provider; Result judge → judge role broker → provider; Builder → builder role broker
  (`--rate-limit-policy as_503`) → provider. Only the role brokers hold provider keys.
- **Images:** built from upstream's pinned recipes (Ubuntu digest, apt snapshot, `env-builder` micromamba environments,
  `trusted-browser` bundle, `pptx-libreoffice` root), all `linux/amd64`. No privileged containers and no Docker
  socket; the containers that run per-case jobs add `NET_ADMIN` for that nftables rule, and `repo` also `SYS_PTRACE`,
  which its upstream verifier needs for `strace` (`harbor lint` lists both as `compose-additional-capabilities`).
- **Failures are not zeros:** an evaluator-side failure (provider or broker failure, missing evidence) withholds the
  score: the verifier exits without a reward, following upstream's `assert_runtime_health`.
- **Builder harness:** `agentswe.codex_agent:AgentSWECodex` is upstream's `ProviderCodex` (Codex 0.144.1 with the
  AgentSWE-Lite model catalog generated by upstream `gen_codex_config.py`) ported to Harbor 0.27.0; it subclasses the
  vendored upstream class, replaces `run` and runs upstream's session-limit stop once per session. Any Harbor agent
  can be used as the Builder; the custom agent is what the parity experiments use.

### Editing tasks

Upstream runs an Editing task on the evaluation host itself: `agentswe setup` renders the Editing control plane and
the task trees, fetches the task's a0 (the open-source agent to edit) and builds its environments, and `agentswe run`
starts the task's `formal_one_stop.py` as a systemd unit. The one-stop starts its brokers, runs the Builder as a
Harbor trial of a Builder task it generates, evaluates every accepted submission on the dev cases in lower-agent
sandboxes (`systemd-run` scopes, `bwrap`, `docker run`), freezes the latest accepted submission when the Builder
exits, and runs the held-out cases and the finalizer, which publishes the Result (`formal_aggregation.json`).

```mermaid
flowchart LR
    subgraph trial["One Harbor trial"]
        B["main: Builder<br/>(any Harbor agent)"]
        E["evaluator: upstream setup (image build),<br/>formal launch and one-stop, brokers,<br/>lower-agent sandboxes"]
        V["separate verifier: reads<br/>the published Result"]
        E -- "publishes the generated Builder task" --> B
        B -- "submit_dev_candidate" --> E
        B -- "collect hook: session end" --> E
        E -- "run directory" --> V
    end
    V --> R["reward = Result / 100"]
```

- **Upstream's formal run in the evaluator:** the evaluator image runs upstream's setup of the task (control plane,
  all ten task trees, the task's a0 and environments, source snapshot, readiness audit). At start the evaluator runs
  upstream's formal launch (`launch_formal_task.py --integrity-only`: issued hidden bundle, source-integrity gate,
  formal command, launch record) and the formal command itself.
- **The Builder is the trial's agent:** when the one-stop starts its Builder, the evaluator publishes the Builder task
  it generated into `main` (two shared volumes and links at the paths upstream mounts): the requirement package, the
  worktree, the submission directory, the controller socket, the submit commands and the compose environment. The
  task's `instruction.md` is that task's instruction, byte for byte, and the evaluator refuses a one-stop whose
  Builder task differs from the one the adapter generated. The Builder session ends with Harbor's agent phase; a
  `[[verifier.collect]]` hook tells the one-stop, which then freezes, runs the held-out cases and the finalizer.
- **Reward:** the separate verifier reads the run's `formal_aggregation.json` (Result / 100). A Builder session that
  ends without an accepted submission scores 0 (the protocol's rule); any other run without a published Result
  withholds the score. The run directory reaches the verifier as the trial's artifacts; once the Result is
  published, the evaluator makes the directories its freeze left read-only (`deepcode`'s frozen candidate)
  owner-writable, so that Harbor's unprivileged copy can fill them.

### Optimization family

```mermaid
flowchart LR
    subgraph trial["One Harbor trial"]
        B["main: Builder"]
        E["evaluator: upstream one_stop.py<br/>(baseline, DevController, freeze),<br/>adapter.py, native controllers"]
        S["evaluator-slot-1..4: per-case jobs,<br/>native containers as processes"]
        V["separate verifier + verifier-slot-1..4:<br/>initial-test and candidate-test"]
        B -- "submit_dev_candidate" --> E
        E -- "dev feedback" --> B
        E <-- "four cases at a time" --> S
        B -- "collect hook: freeze" --> V
    end
    V --> R["reward = S / 100"]
```

- **Protocol:** upstream's `runners/optimization/one_stop.py`. The Builder improves a runnable starter agent, which
  `/workspace/submission` starts as, and must make exactly five accepted dev submissions; after the fifth, the
  controller freezes the submission with the best dev mean (restoring it into the workspace). The frozen delivery and
  the starter are then evaluated on the held-out cases (upstream's `initial-test` and `candidate-test` phases), and the
  score is upstream's gap closure `S = 100 * min(1, (J - J0) / (100 - J0))` (J: the delivery's held-out mean, J0: the
  starter's); reward = S / 100, negative when the delivery scores below the starter. As upstream, the starter is
  evaluated on the dev cases (the baseline) before the Builder starts: the evaluator becomes healthy, and `main`
  starts, once the baseline is done, so environment start includes it.
- **Early exit:** a Builder whose session ends before the fifth accepted submission gets no held-out evaluation, as
  upstream; upstream reports no S for such a run (status `builder_exited_before_required_dev_rounds`), and the task
  records a reward of 0 with that status in `agentswe_result.json`. A Builder whose final workspace is not the frozen
  candidate ends the run with an error as upstream: the score is withheld.
- **Session limit:** the agent timeout is upstream's formal Builder session, 16 h (`builder_session_sec` in upstream's
  `task.json`; the Creation tasks keep 2 h), because the dev evaluations count against the session (for the starter in
  our oracle runs: 11–23 min each on `tau3`, 11–15 min on `pinch`, 25–27 min on `browsecomp`; 82 min for a Builder's
  `browsecomp` candidate that searches) and a run that ends before its fifth accepted submission is not scored. It is a cap: the session ends when the Builder stops after the fifth accepted submission.
- **Builder container:** the mounts and variables of upstream's `one_stop.builder_compose`: `/builder-package` (the
  public package), the Optimization Python runtime read-only at `/opt/agentswe/benchmark/envs/formal-theorem-proving-agent-v2`,
  `/workspace/submission` and the dev controller socket; the instruction is upstream's `one_stop.builder_instruction`.
  When Codex returns before the five rounds are frozen, `AgentSWECodex` continues the same session as upstream's
  `ResumableCodex` (`builders/codex/resumable_codex_agent.py`) does: it waits while an evaluation is active, then runs
  `codex exec resume --last`, at most 20 times. The session limit stops every Builder process wherever it lands, also
  in a wait between turns, where upstream's `ResumableCodex` stops none.
- **Per-case evaluation:** upstream's `runners/optimization/adapter.py` stages each case as a Candidate job, runs the
  benchmark's native evaluation (`tau3_controller.py`, `pinchbench_controller.py`) and an Eval job, four cases at a
  time (upstream `n_concurrent = 4`). The Candidate and Eval jobs run as processes (`trial.py`) in four slot
  services with upstream's per-case resources (2 CPUs, 4 GB). The native controllers run in the evaluator; their
  `docker` commands go to `agentswe_harbor/optimization_docker.py`, which runs each container as a process in the
  slot of its controller's case (see Differences from upstream). The per-case brokers (`responses_broker.py`,
  BrowseComp's `browsecomp_broker.py`) hold the RUNTIME key, and BrowseComp's broker the search key, and call the
  providers themselves, as upstream's per-case broker containers do.
- **`osworld` and `tbench`:** their controllers start containers that a process in a slot cannot stand in for.
  `osworld_controller.py` starts, through DesktopEnv's docker provider (docker-py), the digest-pinned provider
  container (`happysixd/osworld-docker`), whose QEMU runs the pinned Ubuntu VM under KVM. Here it runs in a slot
  service of its own (`evaluator-slot-osworld-provider`, built from the pinned provider image with the VM image and
  boot files at the paths the controller mounts them), one VM at a time as upstream's admission gate admits them, in
  a network namespace of its own per case; docker-py reaches it through a Docker Engine API endpoint
  (`DOCKER_HOST=unix:///run/agentswe-docker/engine.sock`) that serves only the calls the provider needs.
  `terminalbench_controller.py` migrates the case's official task with Harbor 0.20.0 (upstream's `site` patch
  profile), builds its image and runs a nested Harbor job in its container: Harbor's Terminus-2 loop (or a frozen
  command plan) and the official tests. Here each official task is migrated and stabilized at generation as the
  controller does at run time and its image is built with the task (stages of the evaluator image for the dev
  cases, of the verifier image for the held-out ones). The nested job runs in the case's slot with an environment of
  the adapter's (`optimization_native_sandbox.py`): after checking that the migrated task's build context is the one
  its image was built from, it runs the task's container as a bubblewrap container of the Editing family's docker
  replacement, with a writable layer over the image, a bridge network of its own (NAT and DNS through the slot) and
  the trial's mounts.
- **Images:** the evaluator, its slots and the verifier start from upstream's `opt-python312` image (the pinned
  Ubuntu its native containers start from, with its CA bundle and Python 3.12 at `/python`) plus `nftables`, with the
  Optimization Python runtime and upstream's per-case runtime images (`opt-tau3-runtime`: τ²-bench at `/tau2`;
  `opt-pinchbench-runtime`: Node, OpenClaw, the PinchBench skill and PyYAML) at the paths the controllers mount them.
  `osworld`'s images also hold the VM image (24 GB unpacked) and the OSWorld environment (upstream's locked venv,
  with torch and CUDA wheels); `tbench`'s hold the task images, upstream's locked image archives, task build assets
  and verifier wheelhouse, and Harbor 0.20.0 with the `site` patch profile.
- **Network and providers:** the Builder reaches its model through the builder role broker, as in Creation. The
  evaluator, its slots and the verifier need egress to the runtime provider (`AGENTSWE_RUNTIME_*`, which also serves
  the judge calls at `AGENTSWE_JUDGE_EFFORT`); `browsecomp` also needs the search API (`AGENTSWE_SEARCH_*`) and the
  public web pages its Candidate visits through its broker. The slots share the task's network with the Builder and
  their per-case brokers listen on every address, so a slot refuses every connection opened from outside it: the
  evaluator reaches a slot over a Unix socket, and a case's containers reach its broker on loopback.
- **Lint:** `harbor lint --select ALL` reports `compose-additional-capabilities` for the eight slot services
  (`NET_ADMIN`, for the nftables rules that confine a Candidate to loopback and close the slot to other containers;
  `tbench`'s also `SYS_ADMIN`, for its task containers) and `osworld`'s two provider slot services (`NET_ADMIN`,
  `SYS_NICE`, `SYS_ADMIN`), and `root-agent` for the Builder. For `tbench` it also reports
  `unpinned-python-dependency` for six `pip install` lines of official held-out task Dockerfiles, which are built as
  upstream's controller builds them.

## Generated Task Structure

```
agentswe/
├── repository-bug-repair/
│   ├── task.toml                      # agent 2 h, separate verifier, artifacts, freeze hook
│   ├── instruction.md                 # upstream Builder prompt
│   ├── environment/
│   │   ├── Dockerfile                 # Builder: task environment (private copy) + /builder-package
│   │   ├── docker-compose.yaml        # main, evaluator, evaluator-worker, shared volumes
│   │   ├── builder-package/           # requirement documents + public dev cases
│   │   ├── submit_dev_candidate       # wrapper around upstream's client
│   │   └── evaluator/                 # sidecar image: upstream controller, brokers, dev cases, rubric
│   ├── solution/
│   │   └── solve.sh                   # null delivery (no upstream reference agents exist)
│   └── tests/
│       ├── Dockerfile                 # separate verifier: held-out cases, trusted runtime, brokers
│       ├── docker-compose.yaml
│       └── test.sh                    # python3 -m agentswe_harbor.verify
├── authorized-vulnerability-validation/
├── database-analytics/
├── desktop-gui-automation/            # adds slot containers for the GUI Candidate's services
├── document-to-editable-pptx/
├── evidence-grounded-document-qa/
├── formal-theorem-proving/
├── schema-guided-web-extraction/
├── scientific-pdf-translation/
├── web-research-report/
├── deeptutor-adaptive-remediation/    # Editing task
│   ├── task.toml                      # agent 2 h, separate verifier, artifacts, session-end hook
│   ├── instruction.md                 # the instruction of the Builder task upstream's one-stop generates
│   ├── environment/
│   │   ├── Dockerfile                 # Builder: upstream builder-codex image, links to the published Builder task
│   │   ├── docker-compose.yaml        # main, evaluator, shared volumes
│   │   ├── builder-commands/          # submit_dev_candidate, validate_dev_candidate
│   │   └── evaluator/                 # upstream setup and formal run; systemd, docker and Builder replacements
│   ├── solution/
│   │   ├── solve.sh                   # submits the delivery through the dev controller
│   │   └── delivery/                  # upstream reference delivery, or a minimal delivery
│   └── tests/
│       ├── Dockerfile                 # separate verifier: reads the run's Result
│       ├── docker-compose.yaml
│       └── test.sh                    # python3 -m agentswe_editing.verify
├── tau3-retail/
│   ├── task.toml                      # agent 16 h, environment start includes the baseline, freeze hook
│   ├── instruction.md                 # upstream Optimization Builder prompt
│   ├── environment/
│   │   ├── Dockerfile                 # Builder: builder-codex, /builder-package, the runtime prefix
│   │   ├── docker-compose.yaml        # main, evaluator, evaluator-slot-1..4, shared volumes
│   │   ├── builder-package/           # task documents, task contract, starter, public dev cases
│   │   └── evaluator/                 # evaluator and slot image: upstream runner, benchmark (dev), runtimes
│   ├── solution/
│   │   └── solve.sh                   # five dev submissions of the starter
│   └── tests/
│       ├── Dockerfile                 # verifier and slot image, with the held-out cases
│       ├── docker-compose.yaml        # main, verifier-slot-1..4
│       └── test.sh                    # optimization_verify
├── pinchbench-openclaw/
└── browsecomp/                        # rows encrypted as upstream ships them; the image builds decrypt them
```

Adapter code:

```
src/agentswe/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_agentswe.yaml
├── run_agentswe_parity.yaml
└── src/agentswe/
    ├── adapter.py                     # AgentSWEAdapter: pin, select, render tasks
    ├── optimization.py                # OptimizationTaskWriter: the Optimization tasks
    ├── main.py                        # CLI
    ├── codex_agent.py                 # AgentSWECodex (Builder harness)
    ├── codex_builder/                 # upstream builders/codex: ProviderCodex, gen_codex_config.py, Lite catalog
    ├── runtime/
    │   ├── agentswe_harbor/           # runtime baked into the evaluator and verifier images
    │   │   ├── devserver.py           #   sidecar: brokers, upstream DevController, freeze socket
    │   │   ├── worker.py              #   evaluator-worker: the second per-case job slot
    │   │   ├── harbor.py              #   `harbor run` for upstream's per-case jobs
    │   │   ├── trial.py               #   one per-case job as processes
    │   │   ├── slot.py                #   slot container: per-case services that need namespaces of their own
    │   │   ├── brokers.py             #   upstream's broker stack as processes
    │   │   ├── search.py              #   per-run search front certificates (search tasks)
    │   │   ├── freeze.py, verify.py   #   collect hook, held-out evaluation
    │   │   └── settings.py
    │   ├── bin/                       # harbor and docker commands for upstream's adapter.py
    │   ├── shims/                     # nft and iptables inside a security case's Candidate step
    │   ├── agentswe_editing/          # Editing evaluator runtime
    │   │   ├── setup.py               #   upstream's setup of the task (image build)
    │   │   ├── server.py, unit.py     #   role brokers, upstream's formal launch, the one-stop as a process
    │   │   ├── builder.py             #   Builder bridge to main, Harbor session evidence
    │   │   ├── systemd.py, cgroups.py #   systemd-run and systemctl: scopes and slices in the sidecar's cgroups
    │   │   ├── docker.py              #   docker: bubblewrap containers of the sidecar image's roots
    │   │   ├── freeze.py, verify.py   #   session-end hook, reads the Result
    │   │   └── brokers.py, paths.py
    │   └── editing-bin/               # systemd-run, systemctl, docker and harbor commands of the Editing sidecar
    ├── editing.py                     # EditingTaskWriter: Builder task, sidecar, verifier, solution
    ├── editing_extract.py             # writes a task's Builder task with its one-stop (no site-packages)
    ├── editing-deliveries/            # minimal deliveries of the Editing tasks without a reference delivery
    ├── task-template/
    └── task-template-editing/
```

## Run Evaluation / Harness

Once the dataset is published:

```bash
harbor run -d agentswe/agentswe -a <agent> -m "<model>"
```

For development and reproduction, from the repository root after generating the tasks (see below):

```bash
# Oracle (null delivery; expected reward 0, exercises freeze, Candidate and Eval jobs)
harbor run -c src/agentswe/run_agentswe.yaml

# AgentSWE Builder harness (as in the parity experiments)
uv run --project src/agentswe --extra parity harbor run -p datasets/agentswe \
  --agent agentswe.codex_agent:AgentSWECodex -m gpt-6.1-sol \
  --ak version=0.144.1 --ak context_window=272000

# Any Harbor agent as the Builder
harbor run -p datasets/agentswe -a codex -m "<model>"
```

Provider configuration is read from the environment of the `harbor` process (Harbor asks before
loading the `[verifier.env]` values; pass `--yes` in non-interactive runs):

| Variable | Used by | Default |
|---|---|---|
| `AGENTSWE_RUNTIME_BASE_URL` / `_API_KEY` / `_MODEL` / `_EFFORT` | runtime role broker (model the delivered agent calls); the Optimization tasks' per-case brokers, which also make their judge calls | `https://api.deepseek.com/v1`, `deepseek-flash`, `high` |
| `AGENTSWE_JUDGE_BASE_URL` / `_API_KEY` / `_MODEL` / `_EFFORT` | judge role broker (Result judge) | `https://api.deepseek.com/v1`, `deepseek-flash`, `max` |
| `AGENTSWE_BUILDER_BASE_URL` / `_API_KEY` / `_MODEL` / `_EFFORT` | builder role broker (only for `AgentSWECodex`) | unset; effort `xhigh` |
| `AGENTSWE_SEARCH_BASE_URL` / `_API_KEY` | search broker of `web` and `pptx`, BrowseComp's per-case broker (a Serper-compatible search API) | `https://google.serper.dev`; key unset |
| `AGENTSWE_DOCKER_REGISTRY`, `AGENTSWE_BUILD_PROXY`, `AGENTSWE_APT_MIRROR`, `AGENTSWE_CONDA_CHANNEL`, `AGENTSWE_PIP_INDEX_URL`, `AGENTSWE_NODE_DIST_URL`, `AGENTSWE_NPM_REGISTRY`, `AGENTSWE_UBUNTU_MIRROR`, `AGENTSWE_CFT_BASE_URL` | optional mirrors and proxy for image builds (upstream's build arguments) | public sources |

## Usage: Create Task Directories

```bash
cd src/agentswe
uv run agentswe --output-dir ../../datasets/agentswe
```

Available flags:
- `--output-dir` — directory to write generated tasks (default `datasets/agentswe` at the repository root)
- `--limit` — generate only the first N tasks
- `--overwrite` — overwrite existing tasks
- `--task-ids` — only generate these tasks (upstream id or short name, e.g. `repo`)
- `--split` — `full` (all 25 tasks; [Task coverage](#task-coverage) gives which are included), `lite` (the AgentSWE-Lite tasks), `parity` (`db`, `pdf`, `qa`; see
  [Parity](#comparison-with-original-benchmark-parity))
- `--profile` — upstream configuration profile (default `lite-v1.1`)
- `--upstream-dir` — use an existing AgentSWE checkout at the pinned commit instead of cloning
- `--cache-dir` — where the pinned checkout is cloned (default `~/.cache/harbor-agentswe`)

## Comparison with Original Benchmark (Parity)

The run ranges overlap: the original side's three runs span 0.00-50.00 and the Harbor side's two runs span
6.53-31.83. A third Harbor run was not possible because `gpt-6.1-sol` became unavailable from the provider.
Artifacts: [harborframework/parity-experiments#327](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/327);
that repository's file limit refused the push, so the bundle is mirrored at
[wannabeyourfriend-hf/agentswe-parity-experiments](https://huggingface.co/datasets/wannabeyourfriend-hf/agentswe-parity-experiments).

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| agentswe-codex@0.144.1 | gpt-6.1-sol | held-out mean score | 3 | 3 (`db`, `pdf`, `qa`) | 20.79 ± 15.04 | 19.18 ± 12.65 |

- **Runs:** original 12.37, 50.00, 0.00; Harbor 6.53, 31.83 (mean over the three tasks of each run's held-out mean).
  The Harbor runs used the parity tasks generated at adapter commit `1fa75bc` (identified by Harbor's task
  checksums); later commits add the other tasks and fix transfer and timeout edge cases without changing these
  tasks' evaluation.
- **Tasks:** `database-analytics`, `scientific-pdf-translation` and `evidence-grounded-document-qa` (`--split parity`).
  The other included tasks are checked with the oracle and a Builder run ([Task coverage](#task-coverage)).
- **Configuration (both sides):** Builder Codex 0.144.1 with the AgentSWE-Lite catalog and `gpt-6.1-sol` (effort
  `max`); runtime and judge `deepseek-v4.1-flash-1017` (`lite-v1.1` efforts: runtime `high`, judge `max`); formal
  protocol (10 dev rounds, 6 held-out cases, two cases evaluated at a time) with the task's 2 h Builder session on
  both sides (upstream `AGENTSWE_BUILDER_TIMEOUT_SEC=7200`).
- **Session limit:** on both sides the Builder session ends at the Harbor agent timeout. Harbor records it as an
  `AgentTimeoutError`, which upstream's Lite protocol accepts as the session limit; the frozen delivery is scored as
  usual.
- **Standard agent:** Harbor's built-in `codex` agent (Codex 0.144.1, `deepseek-v4.1-flash-1017`, 30 min session)
  also works as the Builder: one run each scored 16.7 on `db` and 20.0 on `qa`.

  ```bash
  harbor run -p datasets/agentswe -i database-analytics -i evidence-grounded-document-qa -a codex \
    -m deepseek-v4.1-flash-1017 --ak version=0.144.1 --agent-timeout-multiplier 0.25
  ```

Reproduction (provider variables as in the table above):

```bash
# Original side: upstream at the pinned commit
git clone https://github.com/VectorSpaceLab/AgentSWE.git && cd AgentSWE
git checkout 6643c7398b2d7dd58b32b6a3a829e564ab68a23f
cat >> .env <<'EOF'
AGENTSWE_PROFILE=lite-v1.1
AGENTSWE_DEFAULT_BASE_URL=<runtime/judge provider>/v1
AGENTSWE_DEFAULT_API_KEY=<key>
AGENTSWE_RUNTIME_MODEL=deepseek-v4.1-flash-1017
AGENTSWE_JUDGE_MODEL=deepseek-v4.1-flash-1017
AGENTSWE_CREATION_RUNTIME_MODEL=deepseek-v4.1-flash-1017
AGENTSWE_CREATION_JUDGE_MODEL=deepseek-v4.1-flash-1017
AGENTSWE_RUNTIME_MODEL_ALIASES=deepseek-flash
AGENTSWE_BUILDER_BASE_URL=<builder provider>/v1
AGENTSWE_BUILDER_API_KEY=<key>
AGENTSWE_BUILDER_MODEL=gpt-6.1-sol
AGENTSWE_BUILDER_EFFORT=max
AGENTSWE_BUILDER_CONTEXT_WINDOW=272000
EOF
for task in db pdf qa; do python3 -m agentswe setup $task; done
for task in db pdf qa; do for seed in 1 2 3; do
  AGENTSWE_BUILDER_TIMEOUT_SEC=7200 python3 -m agentswe run $task --builder codex --seed $seed
done; done
python3 -m agentswe status

# Harbor side (same provider variables, plus AGENTSWE_BUILDER_* for the builder role broker)
cd src/agentswe && uv run agentswe --split parity --output-dir ../../datasets/agentswe-parity && cd ../..
uv run --project src/agentswe --extra parity harbor run -c src/agentswe/run_agentswe_parity.yaml --yes
```

A run's score is its held-out mean (0–100) on each task; a parity run's score is the mean over the three tasks.

## Notes & Caveats

- **Oracle:** upstream ships no reference agents for Creation tasks, so no delivery is known to reach reward 1.0.
  `solution/solve.sh` delivers a valid null agent; the oracle run checks that the pipeline (freeze, Candidate job,
  deterministic gates, Result judge) runs without exceptions and scores it 0. For an Editing task, `solve.sh` submits
  upstream's reference delivery where the task ships one (`deeptutor`: `tree/delivery`; `dyad`: the reference
  `tree/solution.patch`, with the two reports its delivery contract requires), and otherwise a minimal delivery
  (what the delivery contract and the submission gate require, implementing nothing; `deepcode`'s runs its pytest
  verification with the product's interpreter, as the gate's own tests require), through the dev controller like
  any Builder, so the oracle run goes through an accepted round, the freeze, the held-out cases and the judge.
  Upstream accepts an `ai-scientist` round only when the product's dev evidence resolves, so its minimal delivery
  implements just enough for the product to run and write the release artifacts its contract names (the
  claim-verification route without torch, every decision `block`). It was written for this adapter from the task's
  public contract and dev cases only.
  `deeptutor`'s reference delivery (`tree/delivery`, which upstream says claims no formal score) scores 0, as it
  does upstream: its `mastery_remediation_status` tool requires a `topic_id`, which the release contract makes
  optional, and the case fixtures' first call omits it, so every case ends as a Candidate failure
  (`candidate_zero`). An Optimization task's `solve.sh` makes the five dev submissions with the starter (from the
  second on with a comment line appended, so each has its own digest), so its S is 0 up to evaluation noise (`tau3`:
  0, `pinch`: 10.16, `browsecomp`: 3.09 in our oracle runs).
- **Builder runs:** every included task also has one recorded run with a real Builder: AgentSWECodex with
  `deepseek-v4.1-flash-1017` (on `pdf`, the parity runs; on `db` and `qa`, Harbor's stock `codex` agent), most with a
  shortened session. Each ended at its session limit or with a score, without an infrastructure failure from the
  adapter (provider outages aside); `deeptutor`'s reached 85.8 on the held-out cases.
- <a id="task-coverage"></a>**Task coverage:** a task is included when its oracle run freezes the delivery and scores
  the held-out cases without an exception, and a Builder run on it ends without an adapter failure. The other tasks
  are not included in this release; their rows give the reason. Each row also gives what upstream's own evaluation of
  the task requires (`task.json` at the pinned commit).

  | Family | Task (short name) | Lite | Status | Upstream requirements beyond this release |
  |---|---|---|---|---|
  | Creation | `repository-bug-repair` (`repo`) | ✓ | included | — |
  | Creation | `database-analytics` (`db`) | ✓ | included, parity | — |
  | Creation | `scientific-pdf-translation` (`pdf`) | ✓ | included, parity | — |
  | Creation | `evidence-grounded-document-qa` (`qa`) | | included, parity | — |
  | Creation | `schema-guided-web-extraction` (`schema`) | | included | — |
  | Creation | `formal-theorem-proving` (`formal`) | | included | — |
  | Creation | `desktop-gui-automation` (`gui`) | | included | — |
  | Creation | `web-research-report` (`web`) | | included | — |
  | Creation | `document-to-editable-pptx` (`pptx`) | | included | — |
  | Creation | `authorized-vulnerability-validation` (`security`) | | included | — |
  | Editing | `deeptutor-adaptive-remediation` (`deeptutor`) | ✓ | included | — |
  | Editing | `aider-worktree-transaction` (`aider`) | ✓ | included | — |
  | Editing | `openwiki-change-impact` (`openwiki`) | ✓ | included | — |
  | Editing | `deepcode-claim-traceability` (`deepcode`) | | included | — |
  | Editing | `openhands-effect-recovery` (`openhands`) | | not included: a delivery that implements nothing does not start the product server, so the oracle does not reach the held-out cases | — |
  | Editing | `claude-policy-provenance` (`claude`) | | included | — |
  | Editing | `ai-scientist-reproducibility-gate` (`ai-scientist`) | | included | — |
  | Editing | `dyad-acceptance-driven` (`dyad`) | | included | about 20 GB of disk |
  | Editing | `codex-execution-residual` (`codex`) | | not included: no run has reached the held-out cases yet | about 120 GB of disk (Rust toolchain and builds) |
  | Editing | `openclaw-channel-handoff` (`openclaw`) | | not included: upstream accepts a submission only from a live Codex session, so the oracle cannot submit, and no Builder run has reached the held-out cases | its held-out suite checks the Builder's native Codex rollout in a process of its own; about 40 GB of disk |
  | Optimization | `tau3`, `pinch` | ✓ | included | — |
  | Optimization | `browsecomp` | | included | — |
  | Optimization | `osworld` | | not included: no run has reached the held-out cases yet | KVM, about 160 GB of disk |
  | Optimization | `tbench` | | not included: no run has reached the held-out cases yet | about 150 GB of disk, nested task containers |
- **Differences from upstream:**
  - Per-case jobs run as processes in the evaluator containers instead of each in a container of its own. The
    Candidate step runs as an unprivileged user without new privileges, each step sees only the mounts its compose
    file declares, its network policy applies to its processes, and whatever a Candidate leaves in scratch
    directories is removed when its trial ends.
  - The fixture service of a `security` case runs as a process of its own user next to its step, with its mounts
    private to that user and no egress. The step reaches only its broker and the fixture's ports on loopback; the
    `nft` and `iptables` rules that upstream's `solve.sh` adds in the case's own network namespace are accepted as
    no-ops by shims, which refuse any other rule.
  - A search task's Candidate calls `https://search.example.com`, upstream's per-run TLS front, which runs as a
    process next to the Candidate step; the name resolves to loopback in the evaluator images. The run CA's trust
    stores, which upstream bind-mounts over the Candidate's system and environment trust stores, cover them for the
    step only (the environment is copied for that step instead of linked).
  - The GUI Candidate's services (`candidate-runner`, `gui-control`, `model-relay`) run in slot containers from the
    evaluator image, one set per container that runs per-case jobs, on an internal network with the service names
    upstream's Candidate calls; upstream's trusted GUI service checks that the Candidate runs in other namespaces.
    A step's named volumes are directories in the shared state volume.
  - Upstream's GUI evaluator passes random URL-safe tokens to its fixture and browser as separate arguments, and
    argparse rejects one that starts with `-` (one case in 32), which ends the case as an infrastructure error. The
    adapter passes them as `--option=value`.
  - The per-case containers that upstream's native Optimization controllers start with `docker run` (`tau3`,
    `pinch`), and BrowseComp's per-case broker service, run as processes in the slot of their case, from the pinned
    image upstream starts them from (`optimization_docker.py`, `optimization_trial.py`). Upstream gives each one its
    own namespaces; here the broker, which holds the evaluator's credential, runs as root, the grader, which gets only
    a per-case broker token, as the sidecar user, and whatever runs the agent under test as the Candidate user, which
    reaches only loopback when its Docker network is internal.
  - Release assets that upstream's setup fetches on the host (the Lean toolchain of `formal`, the pptx renderer's
    LibreOffice and libraries) are fetched in a build stage of their own, resumably, and checked against their pinned
    sha256; those from the Ubuntu archive and conda-forge honor the same mirror arguments as the environment builds.
  - A Creation task's Builder session is 2 h, the longest agent budget most Harbor Index tasks use; upstream's formal
    session is 8 h (`--agent-timeout-multiplier 4`), which the paper's numbers use.
  - The verifier runs the held-out cases one at a time (upstream: two at a time). This changes only wall time.
  - Every container that runs per-case jobs (`evaluator`, `evaluator-worker`, the separate verifier) has upstream's
    per-case resources (1 CPU, 4 GB, read from upstream's per-case `task.toml`); the `evaluator` and the verifier get
    1 GB more for the broker stack they also host.
  - Host tools that upstream binds into per-case containers (`git`, `strace`) are installed in the evaluator images.
  - The Builder's model traffic goes through the builder role broker in the sidecar instead of a host-side broker.
  - The Builder runs as root, as in upstream's Builder task (it may install packages into its private environment);
    `harbor lint --select ALL` reports this as `root-agent`.
- **Differences from upstream, Editing tasks:**
  - Upstream's formal Editing run (setup, formal launch, the task's one-stop) runs in the `evaluator` sidecar
    instead of on the evaluation host. The formal launch is upstream's release default (`--integrity-only`: the
    source-integrity gate without a readiness admission), and the one-stop runs as a process of the sidecar instead
    of a systemd unit.
  - The host's systemd and Docker are replaced inside the sidecar. `systemd-run --scope` and `systemctl`
    (`show`, `kill`, `stop`, `set-property`) manage transient scopes and slices in the sidecar's own cgroup v2
    subtree, with the units' `MemoryMax`, `MemorySwapMax`, `TasksMax`, `RuntimeMaxSec` and `TimeoutStopSec`.
    The brokers and lower-agent containers the evaluators `docker run` are bubblewrap containers: new PID, IPC, UTS
    and cgroup namespaces, host or no network, the image's root and the run's bind mounts, Docker's default
    capabilities, and a cgroup with the container's memory, swap, CPU and process limits under its
    `--cgroup-parent` slice. Their images (upstream's `builder-codex`, and `edit-candidate-python311` where the task
    uses it) are built from upstream's recipes as stages of the sidecar image and run from their roots; the image id
    setup renders where a tree pins one is the id the sidecar's `docker` reports. The environments upstream's
    generic setup builds before the task's setup hook (`aider`'s Python 3.11 venv, `ai-scientist`'s compiler runtime)
    are stages of the sidecar image too, from upstream's `env.Dockerfile` or the env's export recipe.
  - The host tools a task's `task.json` names are Ubuntu packages of the sidecar image (`codex`'s `cc` is `gcc` with
    `libc6-dev`, which its baseline build links against), with two exceptions: `openhands` needs node >= 22.12
    (Ubuntu's is 18), so its sidecar gets the builder-codex recipe's Node 24.6.0; `dyad`'s environment build unpacks
    a Node `.tar.xz`, so its sidecar also gets `xz-utils`, which its `task.json` does not name.
  - The Builder is the Harbor trial's agent instead of a Harbor trial the one-stop starts with its own Codex harness
    (`agentswe_codex_resume:CodexResume`), direct provider credential and loopback egress relay. The one-stop's
    Builder run is replaced by one that publishes the Builder task to `main` and returns when Harbor's agent phase
    ends; upstream's Builder segments (resuming a Codex session that an infrastructure failure cut) do not apply.
    As upstream's direct Builder transport does, the Builder container's environment has no builder broker token.
  - Upstream binds every accepted submission to the Builder's native Codex session (`verify_native`). Here it is
    bound to the Harbor agent session: feedback bytes, socket-write receipts, acknowledgements, product changes and
    replays are checked as upstream checks them; the checks that read the Codex rollout (thread identity, CLI
    version, model and effort, terminal event, the model-authored submit command) are not, so any Harbor agent can
    be the Builder. `openclaw` keeps upstream's checks, because its held-out suite verifies the rollout again in a
    process of its own: its controller answers only a Builder whose live Codex stream it reads, so its Builder is
    `AgentSWECodex` with `-m deepseek-flash` (effort `max`, Codex 0.144.1). The agent also writes its stream and
    sessions to the native directory the task's metadata names (`agentswe_builder_native_dir`), which the evaluator
    binds where upstream's Builder trial keeps them (`<jobs_dir>/<job>/<trial>/agent`); a Builder session that the
    agent timeout cuts has no terminal event, so its score is withheld, as upstream's at its 5 h limit.
  - `openclaw`'s Builder task mounts the prewarmed `node_modules` of its environment read-only into the writable
    worktree, one per package. The Builder container gets them copied into the worktree instead, so they resolve
    as they do under the bind mounts but are writable.
  - The task trees send the lower agent's and the Result judge's requests to the official DeepSeek API, a constant
    in their brokers; as upstream's `broker/README.md` describes, these constants point at the runtime and judge
    role brokers, which listen on the sidecar's loopback under the name `agentswe-brokers` and hold the provider
    settings. The `openwiki`, `deepcode` and `dyad` one-stops pass one provider URL to both their lower-agent and
    their Result-judge brokers; their copies pass the judge role broker to the latter.
  - The Builder session is 2 h; upstream's formal Editing session is 5 h (`builder_session_sec`,
    `--agent-timeout-multiplier 2.5`).
- **Differences from upstream, `osworld` and `tbench`:**
  - No container of the task runs privileged or reaches a Docker daemon. `osworld`'s provider container runs in a
    slot service built from the provider image instead of a container the controller creates on the host's daemon,
    and docker-py's calls reach a minimal Engine API that runs it there; its broker runs in the case's slot, as
    `tau3`'s do.
  - The assets upstream's setup fetches on the host are built into the images by its own setup code, resumably and
    checked against their pinned sha256: `osworld`'s VM image and boot files, its OSWorld environment and source
    tree; `tbench`'s locked image archives, task build assets, verifier wheelhouse and Harbor 0.20.0. `osworld`'s
    controller settings are the AgentSWE-Lite profile's (`AGENTSWE_OSWORLD_SCHEMA_STRICT=0`).
  - `tbench`'s task images are built with the task instead of by the controller at run time: from the official
    tasks migrated with Harbor 0.20.0 and stabilized by the controller's own functions, with its build transport at
    upstream's defaults (no apt or pip mirror, the Debian archive for the end-of-life Debian tasks). At run time the
    controller still migrates and stabilizes the task, and the nested job's environment checks that the result's
    build context is the one the image was built from. The controller's `docker image inspect` of the pinned base
    images answers with their recorded identity (tags, digests, layer lists), and its `docker load` of a locked
    image archive registers the image the archive's manifest and configuration name, whose layers the task image
    already holds.
  - `tbench`'s `make-mips-interpreter` image takes `doom1.wad`, whose URL now answers 404, from the Internet Archive's
    copy, pinned by sha256.
  - `tbench`'s nested Harbor job runs in the case's slot as root instead of on the host, with the broker's published
    port relayed onto the slot's loopback, where the job's Terminus-2 client reaches it. The task's container is a
    bubblewrap container instead of a Docker container: its own PID, IPC, UTS, cgroup, mount and network namespaces,
    Docker's default capabilities, a writable overlay layer over the task image on the state volume, and a network of
    its own with NAT and DNS through the slot that reaches neither the slot's services nor the task's other
    containers. Its processes run without new privileges, so setuid programs gain none.
- **Large environments:** the Builder's environment reaches the verifier as one tarball (`scientific-pdf-translation`
  is about 3.6 GB), so a trial needs several GB of free Docker disk beyond its images.
- **Variance:** a single build of the same configuration can score very differently; compare means over several runs.
- **Cost and time:** a Creation trial is up to 2 h of Builder session (8 h with `--agent-timeout-multiplier 4`) plus
  up to 10 dev evaluations and 6 held-out cases. An Optimization trial evaluates the starter on the dev cases before
  its Builder session (up to 16 h, which includes the five dev evaluations) and both agents on the held-out cases
  after it.

## Installation / Prerequisites

- Linux x86-64 host with Docker (Compose ≥ 2.20); about 20 GB of disk per task for images and environments.
- `repository-bug-repair` and `authorized-vulnerability-validation` need Linux 5.13 or newer on the Docker host:
  upstream's evaluators run the repository tests and the candidate patches under Landlock and seccomp, and without
  Landlock every real delivery ends as an evaluator infrastructure error, so its score is withheld. Upstream's
  `doctor` does not check this.
- Editing tasks need a cgroup v2 Docker host. Their `evaluator` sidecar, and no other container, runs with
  `CAP_SYS_ADMIN` and `CAP_NET_ADMIN` and without AppArmor and seccomp profiles (`security_opt: apparmor=unconfined,
  seccomp=unconfined`), in a cgroup namespace of its own: the least that upstream's lower-agent sandboxes
  (bubblewrap's namespaces and mounts, the sandbox's loopback) and the per-case cgroups need. `harbor lint` reports
  the capabilities as `compose-additional-capabilities`; the Builder's `main` container and the separate verifier
  have none. `codex`'s evaluator also runs with `/proc` unmasked (`security_opt: systempaths=unconfined`), because
  upstream's build preflight runs `bwrap --unshare-all`, which mounts proc in a user namespace.
- `osworld` needs KVM on the Docker host: its two provider slot services get `/dev/kvm`, `/dev/net/tun` and
  `/dev/vhost-net`, `CAP_NET_ADMIN`, `CAP_SYS_NICE` and `CAP_SYS_ADMIN` (the provider's mount and network
  namespaces), no AppArmor profile and IPv4 forwarding; each runs one VM of 2 cores and 4 GB at a time, upstream's
  admission gate. Its images need about 160 GB of disk.
- `tbench` needs a cgroup v2 Docker host. Its slot services run with `CAP_SYS_ADMIN` and `CAP_NET_ADMIN`, without
  AppArmor and seccomp profiles (bubblewrap's `pivot_root`, the overlay layers), in cgroup namespaces of their own,
  with IPv4 forwarding and an init: the least the task containers' sandboxes need. Its images need about 150 GB of
  disk, and each running task container's layer takes disk on the state volume.
- Harbor 0.27.0 (`uv tool install harbor`) or the adapter's `parity` extra:
  ```bash
  cd src/agentswe
  uv sync --extra parity
  ```
- Provider keys in the environment (see the table above). The runtime and judge default to the official DeepSeek API;
  `web-research-report` and `document-to-editable-pptx` also need a Serper-compatible search API key, and
  `web-research-report`'s evaluator fetches the sources a report cites from the public web. The Editing trees send
  their lower agent and judge requests for the model `deepseek-flash` and check that the response reports that
  model, so for Editing tasks the runtime and judge roles must serve it under that name: upstream accepts only the
  official DeepSeek API (`https://api.deepseek.com/v1`, `deepseek-flash`), the default.

## Troubleshooting

- **Image builds through a mirror or proxy:** set `AGENTSWE_DOCKER_REGISTRY` to a Docker Hub mirror and
  `AGENTSWE_BUILD_PROXY` (or a Docker client `proxies` configuration) for apt, conda, Node and Chrome downloads.
- **Verifier exits without a reward:** an evaluator-side failure (provider error, broker failure, missing evidence);
  see `verify.log`, upstream's adapter log under `hidden_logs/` and the per-case jobs under `hidden_jobs/` in the
  trial's `verifier/` directory.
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
