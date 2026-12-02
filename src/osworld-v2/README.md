# OSWorld-V2 → Harbor Adapter

## Overview

OSWorld-V2 ([xlang-ai/OSWorld-V2](https://github.com/xlang-ai/OSWorld-V2), named OSWorld 2.0 in its paper) evaluates computer-use agents on long-horizon desktop tasks. Each task starts an Ubuntu desktop virtual machine in a prepared state (open applications, files, browser tabs, accounts on mocked websites) and asks for work a person would do there: edit a presentation, book through a website, cut a video, set up a development environment, file a form. A Python scorer written for that task inspects the machine and the websites afterwards and returns a score between 0 and 1.

- **Source release:** tag `osworld-v2.1`, 108 tasks. Code is Apache-2.0. The task classes and assets are distributed through gated Hugging Face datasets (see [Installation / Prerequisites](#installation--prerequisites)). "Upstream" in this README means OSWorld-V2.
- **Oracle result: 75 of the 108 tasks pass at reward 1.0**, in one job with zero exceptions. The do-nothing agent reaches reward 1.0 on none of them.
- **The other 33 tasks are excluded from the verified set for now:**
  - 14 are scored by a judge model. Their oracles are written and need the benchmark's judge model to be verified.
  - 4 need upstream's proxy and were not run without it.
  - 15 are excluded for other reasons; for 6 of them a public report on upstream's tracker already covers the defect.
- **Oracles are written for 102 of the 108 tasks**, including 27 of the 33 excluded ones.
- **Kept from the original:** upstream's VM image, and its task setup code and scorer code, which are not modified. How they are run differs in the ways listed under [Deviations from the original benchmark](#deviations-from-the-original-benchmark).
- **Publication status:** upstream gates its task content, and this adapter's oracles and generated tasks are built from it. The adapter's code, oracles and generated tasks are not published yet, while it is settled with the Harbor team and upstream what may be. This README describes the adapter as it was run locally, names tasks by number only, and describes no task's instruction, answer or solution.
- **Terms:** an *oracle* is a scripted reference solution, used to check that a generated task can be set up and scored at reward 1.0. The *controller* is the service that runs upstream's code. *Mocked websites* are the stand-ins for real sites that upstream publishes for self-hosting. A *stand-in judge* is a substitute model used in development in place of the benchmark's judge model.

## What is OSWorld-V2?

OSWorld-V2 is the successor of OSWorld, introduced in "OSWorld 2.0: Benchmarking Computer Use Agents on Long-Horizon Real-World Tasks" ([arXiv 2606.29537](https://arxiv.org/abs/2606.29537), [project page](https://osworld-v2.xlang.ai/)). It is aimed at developers of agents that operate a graphical desktop through screenshots, mouse and keyboard, with or without shell access. Each task's scorer returns a number from 0 to 1, and many scorers award partial credit. The paper reports two metrics over the tasks: binary completion and the partial score. Some scorers call a judge model, some tasks include a simulated user the agent may question, and many tasks use mocked websites that upstream publishes for self-hosting.

## Adapter Features

- **Upstream's setup and scorer code, not modified.** Each task runs three services: `main` (where the agent or the oracle runs), `vm` (the benchmark's Ubuntu image under QEMU/KVM) and `controller` (upstream's code at the pinned release). The controller attaches upstream's `DesktopEnv` to the VM, runs the task's own setup once, and at the end runs the task's own scorer. The one piece of upstream's code path that is replaced is the VM provider, because upstream has no provider that attaches to a VM something else started.
- **Separate verifier.** After the agent stops, a collect step asks the controller for the scorer's result and stores it; the verifier, in its own container, turns that result into the reward. The agent's container never holds the scorer, the task class or the gold files.
- **A `desktop` command for terminal agents.** `main` contains a small command-line tool (Python standard library only) that talks to the VM: `screenshot`, `click`, `move`, `drag`, `scroll`, `type`, `key`, `bash`, `upload`, `download`. Mouse and keyboard actions run as `pyautogui` calls in the VM, the same primitive upstream's agents use.
- **Run-time instructions.** For tasks whose instruction contains values generated when the task is loaded, the instruction is written by the controller at start-up and the agent is pointed to the file `/taskinfo/instruction.md`.
- **Upstream's run conditions.** As upstream's benchmark runners do, the controller waits 60 seconds after task setup and switches VNC and screen recording off in the VM. If a task's setup fails, the trial fails without a score, so that a retry starts from a fresh VM; upstream reverts the VM and retries.
- **Upstream's safety report, kept apart from the reward.** Some scorers return a safety report beside the score: checks for harmful side effects such as a changed reference document, raised privileges or a filled disk. The adapter stores the scorer's whole result, safety report included, in each trial's `artifacts/result/result.json`. The reward is upstream's completion score only, as upstream reports the two separately.
- **One oracle per adapted task.** Upstream ships no solutions. Each oracle acts only on the VM and the websites and is accepted only if upstream's scorer returns exactly 1.0. Some oracles use reference files from upstream's assets (see [Known limitations](#known-limitations)).
- **Judge and simulated-user settings.** Upstream's `OSWORLD_EVAL_MODEL_*` and `OSWORLD_USER_SIM_*` variables, `OPENAI_API_KEY`, `OPENAI_BASE_URL` and `ANTHROPIC_API_KEY` are passed from the environment the run is started in to the controller only. They are not in `[verifier.env]`, because upstream's scorer, which makes the judge calls, runs in the controller against the live VM and not in the verifier.

## Generated Task Structure

```
osworld-v2/
├── osworld-v2__{task_id}/
│   ├── task.toml                    # Limits, the collect step, the separate verifier
│   ├── instruction.md               # How to use `desktop`, then upstream's instruction
│   ├── environment/
│   │   ├── Dockerfile               # The agent's container
│   │   ├── desktop                  # The command installed in it
│   │   ├── docker-compose.yaml      # main, vm and controller services
│   │   └── controller/
│   │       ├── Dockerfile           # Controller base image plus this task
│   │       ├── task/                # The task class and the modules it imports
│   │       └── assets/              # This task's assets (setup files, scorer references)
│   ├── solution/
│   │   └── solve.sh                 # The oracle, with its helper files
│   └── tests/
│       ├── Dockerfile               # The verifier's container
│       └── test.sh                  # Writes the collected score as the reward
```

The adapter code:

```
src/osworld-v2/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_osworld-v2.yaml
└── src/osworld_v2/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    ├── adapted_tasks.txt            # Ids generated by default
    ├── controller/                  # Controller base image: Dockerfile and daemon
    ├── oracle_lib/                  # Helper shared by the scripted oracles
    ├── oracles/                     # One oracle per task (gated content, not published)
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/
        ├── solution/
        └── tests/
```

## Run Evaluation / Harness

### Running with Datasets Registry

```bash
# Oracle (once the dataset is registered; the organization prefix is set at registration)
uv run harbor run -d osworld-v2

# An agent and model of your choice
uv run harbor run -d osworld-v2 -a <agent_name> -m "<model_name>"
```

The dataset is not registered yet, so these two commands do not work today; use the local commands below. The tasks need the prerequisites below on the machine that runs them (KVM, the VM image, the mocked-website deployment), whichever way the task directories were obtained.

### Using Job Configurations

```bash
# From the repository root: oracle on the locally generated tasks
uv run harbor run -c src/osworld-v2/run_osworld-v2.yaml

# The same with an agent
uv run harbor run -c src/osworld-v2/run_osworld-v2.yaml -a <agent_name> -m "<model_name>"

# Or point at a dataset directory
uv run harbor run -p datasets/osworld-v2 -a <agent_name> -m "<model_name>"
```

Results are saved in `jobs/` by default (`jobs_dir` in the YAML). Each trial keeps the controller's log, with upstream's setup and scorer output, under `artifacts/result/controller.log`.

### Running Individual Trial

```bash
uv run harbor trial start -p datasets/osworld-v2/osworld-v2__067
uv run harbor trial start -p datasets/osworld-v2/osworld-v2__067 -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

The tasks are not published, so this is the way to obtain them. With the prerequisites below in place, generate one task and run its oracle locally:

```bash
cd src/osworld-v2
uv run osworld-v2 --output-dir ../../datasets/osworld-v2 \
  --osworld-root /path/to/OSWorld-V2 --task-ids 001 --build-controller-image
cd ../.. && uv run harbor trial start -p datasets/osworld-v2/osworld-v2__001 -a oracle
```

To generate the whole default set (79 tasks: the 75 that pass the oracle and the 4 that need upstream's proxy; the list is `src/osworld_v2/adapted_tasks.txt`):

```bash
cd src/osworld-v2
uv run osworld-v2 --output-dir ../../datasets/osworld-v2 \
  --osworld-root /path/to/OSWorld-V2 \
  --website-host-suffix <host suffix of the mocked-website deployment> \
  --build-controller-image
```

Flags:
- `--output-dir`: where to write the tasks (default `datasets/osworld-v2` at the repository root).
- `--limit`: generate only the first N tasks.
- `--overwrite`: replace task directories that already exist.
- `--task-ids`: generate only these ids (three digits, for example `067 045`). Any of the 108 ids can be named; without this flag the adapted set is generated.
- `--osworld-root`: the prepared OSWorld-V2 checkout (default `$OSWORLD_V2_ROOT`, else `./OSWorld-V2`).
- `--qcow2-path`: the unpacked VM image (default `$OSWORLD_V2_QCOW2`, else `<osworld-root>/docker_vm_data/osworld-v2-ubuntu-x86.qcow2`).
- `--website-host-suffix`: host suffix of the mocked-website deployment (default `$WEBSITE_HOST_SUFFIX`).
- `--build-controller-image`: build the controller base image first. Needed once, and again after the checkout changes.

## Comparison with Original Benchmark (Parity)

Parity has not been run. The plan is to be agreed with the Harbor team, as the adapter specification requires before any parity run.

- **Intended approach**: the specification's Scenario 3. Upstream evaluates with its own screenshot-driven agent, so parity would run that agent on both sides, on the same Docker VM image, plus one run with a standard agent.
- **Not built yet**: the Harbor-side version of that agent.
- **Subset**: parity would run on a subset of the tasks, generated with `--split parity`, which is to be added.
- **Metrics**: upstream's two, binary completion and partial score, as mean ± sample SEM.
- **Reproduction commands** for both sides will be added here with the runs, together with the table and `parity_experiment.json`.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| pending | pending | pending | pending | pending | pending | pending |

## Notes & Caveats

Upstream gates its task content so that task answers, setup logic and evaluator details are not found online. In these notes a task is described only by what upstream's public repository lists for it; anything more specific is recorded privately and can be shown to reviewers who have access to the gated datasets.

### Oracle Verification

`harbor run -p datasets/osworld-v2 -a oracle -n 4`, Harbor 0.27.0, local Docker with KVM, OSWorld-V2 and its mocked websites at tag `osworld-v2.1`:

- **Oracle**: 75 of the 75 tasks run pass at reward 1.0, zero exceptions, in one job. Each of the 75 also passed in an earlier, separate run of the same adapter. None of the 75 needs a judge model, the proxy or GitLab.
- **Nop** (`-a nop`, same 75 tasks): 73 at reward 0.0 and 2 at 0.05, zero exceptions.
- **Checked per trial**: the scorer's own score is exactly 1.0 before any limiting; task setup completed on its first run; VNC and screen recording were off, as in upstream's runners; no scorer error and no exception.
- **Safety reports**: returned by 10 of the 75 tasks; every check passed with no penalty.
- **Agent time limit at the time of the runs**: 3,600 seconds. It is now 82,800 seconds (see Known limitations). The limit plays no part in an oracle or Nop run; nothing else in the adapter changed after the runs.
- **Original side**: upstream's single-task tool (`scripts/python/manual_examine.py`) was run on the same machine with the Docker provider, and it set up and scored a task. None of the 75 oracles failed, so none needed a cross-check on the original side.

### Excluded Tasks

The adapter specification asks for the oracle to pass on every task. Here it passes on 75 of the 108. The other 33 are excluded from the verified set until the reason for each is resolved: 003 006 007 008 011 019 020 025 026 031 035 036 037 041 048 050 055 056 062 070 074 075 077 078 079 081 082 087 089 090 092 093 098.

Upstream's public repository does not state which task needs which service, so the reasons are given by count. Each task is counted once, under its main reason; some tasks in one row also need a judge model or the proxy.

| Tasks | Reason | What would resolve it |
|---|---|---|
| 14 | Scored by a judge model. An oracle is written for each. In development, against a stand-in judge, 11 scored 1.0, one scored 0.9999999999999999, one scored 0.975 and one was not run. None has been run with the benchmark's judge model | Judge-model access, then one run |
| 10 | In development no oracle reached reward 1.0; 3 of the 10 have no oracle. For 6 of the 10 a public report on upstream's tracker covers the defect, one of them in part (see [Benchmark bugs discovered](#benchmark-bugs-discovered)). The causes have not been re-examined on the current adapter | A re-run of each, then a decision on each |
| 4 | Need upstream's proxy, which upstream recommends for them. An oracle is written for each. They are still on the generator's default list and were not run without the proxy | Setting up the proxy |
| 2 | Need upstream's self-hosted GitLab deployment, which was not set up. No oracle is written | Setting up GitLab, then writing the oracles |
| 2 | Cannot be run with this adapter yet. An oracle is written for each | Fixes in the adapter |
| 1 | No oracle is written | Writing one |

### Known Issues

The oracle passes on these 15 tasks. Each has an issue a reader of the results should know about, and the Harbor team can decide whether each stays in the set: 016 017 022 023 024 027 034 039 047 051 069 086 091 095 108.

| Tasks | Known issue |
|---|---|
| 016 017 027 | They need the live internet (they are not on upstream's offline list), and an issue related to that was found during oracle verification |
| 024 034 095 | On upstream's human-in-the-loop list; see "No simulated user" under Known limitations |
| 022 023 039 047 051 069 086 091 108 | An issue with the task's setup, its scoring or the way it runs was found during oracle verification |

### Deviations from the original benchmark

What this adapter does differently from upstream, and why. Parity has not been run, so the effects are expectations.

- **Instruction preamble**: a paragraph explaining the `desktop` command comes before upstream's instruction, which is otherwise unchanged. A terminal agent has to be told how to reach the desktop. It adds no information about the task.
- **Failed setup**: upstream reverts the VM and retries; here the trial fails without a score, and a retry starts a fresh VM, because the controller cannot revert the VM. No score comes from a partly set-up VM.
- **Wait for the package manager**: the controller waits for the VM's apt locks to be free before running setup. Right after boot an updater holds them, and setups that install packages then fail silently. It only delays the start of setup.
- **Reward range**: the reward is upstream's score limited to 0 to 1, the range Harbor expects. On the 75 tasks that pass, every scorer's own score was exactly 1.0, so the limit changed nothing.
- **Scorer errors**: a scorer error gives no reward and the trial fails, so that a failed scoring is not counted as a score of 0.
- **Scorer-side programs**: the controller image supplies programs that some scorers run on the scoring host and that upstream's Python dependencies do not include. A result can depend on a program's version.
- **Multi-phase tasks**: a task that upstream runs in scored phases is generated as a Harbor multi-step task, one step per phase, with no top-level `instruction.md` and `solution/solve.sh`. Each step's reward is upstream's running total, and each step's `min_reward` is upstream's gate.

### Benchmark bugs discovered

Defects in individual tasks were found while building and checking the oracles. They are not described here, because that would describe gated task content. For the tasks below, the same defect is already reported by others on upstream's public tracker; none of the reports had a maintainer reply as of 2026-12-01.

| Task | Public report on upstream's tracker | Oracle here |
|---|---|---|
| 016 | [xlang-ai/OSWorld-V2#474](https://github.com/xlang-ai/OSWorld-V2/issues/474) | Passes |
| 051 | [xlang-ai/OSWorld-V2#502](https://github.com/xlang-ai/OSWorld-V2/issues/502) | Passes |
| 086 | [xlang-ai/OSWorld-V2#486](https://github.com/xlang-ai/OSWorld-V2/issues/486) | Passes |
| 006 | [xlang-ai/OSWorld-V2#498](https://github.com/xlang-ai/OSWorld-V2/issues/498) | Excluded |
| 020 | [xlang-ai/OSWorld-V2#500](https://github.com/xlang-ai/OSWorld-V2/issues/500) | Excluded |
| 037 | [xlang-ai/OSWorld-V2#493](https://github.com/xlang-ai/OSWorld-V2/issues/493) | Excluded |
| 055, 056 | [xlang-ai/OSWorld-V2#460](https://github.com/xlang-ai/OSWorld-V2/issues/460) | Excluded |
| 093 | [xlang-ai/OSWorld-V2#487](https://github.com/xlang-ai/OSWorld-V2/issues/487) (covers it in part) | Excluded |

The other defects found are recorded privately and are to be reported to upstream.

### Known limitations

- **No simulated user**: upstream gives the agent a simulated user on its human-in-the-loop tasks; here the agent has no channel to it, as in upstream's Claude Code runner. The tasks this touches among the 75 are listed under Known Issues.
- **No action history for terminal agents**: upstream's scorer can see the actions sent through its step loop. A terminal agent acts on the VM directly, so that list is empty, as it is in upstream's own coding-agent runners. A task whose scorer reads the final action can score differently.
- **No proxy**: the adapter runs without upstream's proxy pool.
- **No idle limit**: the agent's session limit is upstream's, 82,800 seconds. Upstream's coding-agent runners also end a session after 1,800 seconds without activity, and Harbor has no idle limit.
- **Live internet**: the tasks reach the internet, as upstream designs them, and a change in outside content can change a result. Upstream lists 82 of the 108 tasks as offline (`evaluation_examples/test_v2_offline_no_internet.json`) without documenting what the list is for. The oracle passes on 59 of those 82, and on 16 of the other 26: 009 014 016 017 023 027 032 033 039 071 083 086 095 096 097 099.
- **Mocked websites**: tasks that use them need upstream's deployment ([Task-Web/OSWorld-web](https://github.com/Task-Web/OSWorld-web/tree/osworld-v2.1) at `osworld-v2.1`) running and reachable from the VM and the controller under the host suffix given at generation time. One deployment serves all tasks, as in upstream.
- **Not self-contained**: the tasks need KVM on the host, the VM image at the host path given at generation, the locally built controller image and the mocked-website deployment.
- **Gated content in generated tasks**: the generated task directories contain upstream's gated task classes and assets, and the oracles are built from them. Treat them under the gated datasets' access terms.
- **Docker image**: upstream's release notes say its Docker VM image was not booted as part of the release and do not claim it equivalent to the AWS image. Everything here ran on the Docker image. The same notes say task 029 timed out during setup in upstream's own check; here its setup completed on the first run and its oracle passed.
- **What an oracle shows**: upstream provides no solutions, so every oracle was written for this adapter, and an oracle may use reference files from upstream's assets. A pass shows that the task can be set up and scored at reward 1.0, not how hard the task is.
- **Scope of verification**: the mocked-website images were built from the pinned code on 2026-11-23 and not rebuilt for these runs, and the local assets were checked against their download records, not against a full listing of the gated repository.
- **Resources**: each trial boots a VM with 4 cores and 4 GB of memory. Four concurrent trials were used.

## Installation / Prerequisites

- Linux host with KVM available to Docker (`/dev/kvm`), Docker with Compose, `uv`, and Harbor.
- An OSWorld-V2 checkout at tag `osworld-v2.1`, prepared as upstream's README describes:
  ```bash
  git clone https://github.com/xlang-ai/OSWorld-V2 && cd OSWorld-V2
  git switch --detach osworld-v2.1
  uv sync --frozen
  # after accepting access to xlangai/osworld_v2_tasks and xlangai/osworld_v2_assets_gated on Hugging Face:
  uvx --from huggingface_hub hf auth login
  uv run scripts/tools/download_osworld_v2_tasks.py --benchmark-release osworld-v2.1
  uv run scripts/tools/download_osworld_v2_assets.py --benchmark-release osworld-v2.1 \
    --target-dir cache/osworld_v2_assets --clean
  ```
- The Ubuntu VM image `osworld-v2-ubuntu-x86.qcow2` (about 14 GB unpacked), which upstream's Docker provider downloads into `docker_vm_data/` of the checkout on first use. Pass another location with `--qcow2-path`.
- The mocked-website deployment, for the tasks that use websites: follow [Task-Web/OSWorld-web](https://github.com/Task-Web/OSWorld-web/tree/osworld-v2.1) at `osworld-v2.1`, then pass its host suffix with `--website-host-suffix`. A local deployment can be reached from the VMs through the Docker bridge gateway address combined with a wildcard DNS name (`<gateway address>.nip.io`).
- For tasks whose scorer calls a judge model: upstream's `OSWORLD_EVAL_MODEL_*` variables and the provider's API key, exported in the shell that starts the run.
- The adapter itself has no Python dependencies:
  ```bash
  cd src/osworld-v2
  uv sync
  ```

## Troubleshooting

- **Environment start fails at once with a controller error.** The controller exits when the task's setup fails, so that the trial is not scored on a broken start. The cause is in the controller's log; common ones are an unreachable website deployment or a wrong host suffix.
- **Environment start takes minutes.** The first build of a task copies its assets into the controller image; some tasks have several hundred megabytes. Tasks that ask for a larger disk also grow the VM's volume at start.
- **`/dev/kvm` missing or not permitted.** The `vm` service needs it; without KVM the VM does not boot in usable time.
- **A website task scores 0 with the oracle.** Check that the site answers from inside a container at `http://<site>.<suffix>`, and that the suffix given at generation matches the running deployment.
- **Stale task directories after changing the checkout or the suffix.** Regenerate with `--overwrite`, and rebuild the controller image with `--build-controller-image` after the checkout changes.

## Citation

```bibtex
@misc{yuan26osworld2,
      title={OSWorld 2.0: Benchmarking Computer Use Agents on Long-Horizon Real-World Tasks},
      author={Mengqi Yuan and Zilong Zhou and Xinzhuang Xiong and Weiming Wu and Jiayang Sun and Jiamin Song and Kaiqian Cui and Bowen Wang and Haoyuan Wu and Yitong Li and Dunjie Lu and Haikong Lu and Qi Zhen and Xinyuan Wang and Jiaqi Deng and Yuhao Yang and Cheng Chen and Boyuan Zheng and Alex Su and Xiao Yu and Hao Zou and Saaket Agashe and Xing Han Lu and Manpreet Kaur and Zhengyang Qi and Vincent Sunn Chen and Frederic Sala and Dayiheng Liu and Junyang Lin and Zhou Yu and Yu Su and Siva Reddy and Xin Eric Wang and Peng Qi and Tianbao Xie and Tao Yu},
      year={2026},
      eprint={2606.29537},
      archivePrefix={arXiv},
      primaryClass={cs.AI},
      url={https://arxiv.org/abs/2606.29537},
}
```

## Authors & Contributions

This adapter is developed and maintained by [Max Lion](mailto:maxwell.r.lion@gmail.com).

**Issues and Contributions:**

- Adapter: Submit issues and pull requests to [harbor-index/adapters](https://github.com/harbor-index/adapters).
- Benchmark: Questions and contributions to [xlang-ai/OSWorld-V2](https://github.com/xlang-ai/OSWorld-V2).
