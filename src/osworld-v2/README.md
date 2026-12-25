# OSWorld-V2 → Harbor Adapter

## Overview

This adapter brings [OSWorld-V2](https://github.com/xlang-ai/OSWorld-V2) to Harbor for evaluating computer-use agents on long-horizon tasks across desktop applications and websites, including office productivity, software development and multimedia editing.

The adapter targets the `osworld-v2.1` release and includes 95 of the original 108 tasks, 73 of which belong to the offline subset. The remaining 13 tasks are documented under [Excluded Tasks](#excluded-tasks).

The original benchmark code is licensed under Apache 2.0. Task definitions and assets require gated access through Hugging Face.

## What is OSWorld-V2?

Introduced in [OSWorld 2.0: Benchmarking Computer Use Agents on Long-Horizon Real-World Tasks](https://arxiv.org/abs/2606.29537), the benchmark evaluates an agent's ability to complete real-world workflows that require reasoning across multiple sources, responding to changing conditions and interacting with users.

Tasks are evaluated against the resulting environment state and output files using programmatic checks and, where applicable, model-based judgments. Each task receives a score between 0 and 1. The benchmark reports both binary completion and partial scores.

## Adapter Features

- **Task generation** — Generates Harbor tasks from locally downloaded benchmark definitions and assets.
- **Desktop environment** — Provisions a dedicated desktop VM for each trial using the original benchmark's Docker provider image and virtual disk.
- **Desktop interaction** — Provides a `desktop` CLI for screenshots, mouse and keyboard input, shell execution and file transfer.
- **Setup and evaluation** — Uses a controller container to execute the original benchmark's setup and evaluation procedures, preserving partial credit.
- **Dynamic instructions** — Provides instructions generated during task initialization to the agent at runtime.
- **Multi-phase tasks** — Maps individual phases to Harbor steps, preserving progression requirements and cumulative scoring.
- **Offline evaluation** — Includes a separate job configuration for the benchmark's offline subset.

## Generated Task Structure

Each task is generated under `datasets/osworld-v2/` with the following structure.

```text
osworld-v2__<task_id>/
├── task.toml                  # Task configuration and metadata
├── instruction.md             # Agent instructions
├── environment/
│   ├── Dockerfile             # Agent environment
│   ├── docker-compose.yaml    # Agent, desktop VM and controller
│   ├── desktop                # Desktop interaction CLI
│   └── controller/
│       ├── Dockerfile         # Task-specific controller image
│       ├── task/              # Original task class and dependencies
│       └── assets/            # Task assets
├── solution/
│   └── solve.sh               # Placeholder without the private oracle solution
└── tests/
    ├── Dockerfile             # Verifier environment
    └── test.sh                # Report the evaluator's score to Harbor
```

Multi-phase tasks share the same environment across phases, with instructions and oracle solutions organized under `steps/` in place of the root-level `instruction.md` and `solution/`.

```text
steps/
├── phase-1/
│   ├── instruction.md
│   └── solution/
│       └── solve.sh
├── phase-2/
│   ├── instruction.md
│   └── solution/
│       └── solve.sh
└── ...
```

## Run Evaluation / Harness

### Running with Datasets Registry

The adapted dataset has not yet been published to the Harbor registry. To run evaluations, generate the task directories locally using the instructions under [Usage: Create Task Directories](#usage-create-task-directories).

### Using Job Configurations

Both configurations read from `datasets/osworld-v2/` and default to the oracle agent. The [oracle solutions](#oracle-verification) are private, so specify your agent and model when running from this checkout.

From the adapters repository root, choose one configuration.

| Selection | Command |
|---|---|
| Full adapted dataset | `harbor run -c src/osworld-v2/run_osworld-v2.yaml -a <agent_name> -m <model_name>` |
| Offline subset | `harbor run -c src/osworld-v2/run_osworld-v2_offline.yaml -a <agent_name> -m <model_name>` |

The offline configuration selects the [adapted tasks](src/osworld_v2/adapted_tasks.txt) on the [offline list for `osworld-v2.1`](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/evaluation_examples/test_v2_offline_no_internet.json). It filters task names without changing network access.

Results are saved under `jobs/` by default. To resume an interrupted job, replace `<job_name>` with the name of its directory.

```bash
harbor job resume -p "jobs/<job_name>"
```

### Running Individual Trial

From the adapters repository root, replace `001` with the desired task ID and specify your agent and model.

```bash
harbor trial start -p datasets/osworld-v2/osworld-v2__001 -a <agent_name> -m <model_name>
```

Trial results are saved under `trials/` by default.

## Usage: Create Task Directories

With the environment variables from **Installation / Prerequisites** exported, run the following from the adapters repository root.

```bash
cd src/osworld-v2
uv run osworld-v2 \
    --output-dir ../../datasets/osworld-v2 \
    --build-controller-image
```

This builds the shared controller image and generates one directory per [adapted task](src/osworld_v2/adapted_tasks.txt) under `datasets/osworld-v2/`, following the [Generated Task Structure](#generated-task-structure).

The controller image can be reused across subsequent generations.

### Available options

| Argument | Description |
|---|---|
| `--output-dir` | Destination directory. Defaults to `datasets/osworld-v2/` at the repository root. |
| `--limit` | Generate only the first N tasks. |
| `--overwrite` | Replace existing task directories. |
| `--task-ids` | Generate specific task IDs, overriding the default selection. |
| `--osworld-root` | Path to the OSWorld-V2 checkout. Defaults to `OSWORLD_V2_ROOT` or `./OSWorld-V2`. |
| `--qcow2-path` | Path to the extracted VM disk. Defaults to `OSWORLD_V2_QCOW2` or the disk under `docker_vm_data/` in the checkout. |
| `--website-host-suffix` | Host suffix of the mocked website deployment. Defaults to `WEBSITE_HOST_SUFFIX`. |
| `--build-controller-image` | Build the shared controller image before generating tasks. |

Existing task directories are preserved by default. When generating a different selection, use a separate output directory since `--overwrite` only replaces the selected tasks.

## Comparison with Original Benchmark (Parity)

Parity experiments are pending coordination with the Harbor team.

## Notes & Caveats

### Gated Task Content

OSWorld-V2 restricts access to [task definitions and assets](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/README.md#download-task-classes-and-assets) to prevent benchmark leakage. The adapter reads these files from your local checkout. Keep generated tasks, controller images and execution records private.

### Oracle Verification

Oracle solutions were developed for all 108 tasks in `osworld-v2.1` and are kept private because they contain gated task material. The following Harbor run used those solutions for all 95 included tasks.

![Harbor oracle results for 95 tasks with zero exceptions and a mean reward of 1.000](oracle_run_summary.svg)

Task 075 earned full credit on every check, but floating-point arithmetic produced a reward of `0.9999999999999999` in both Harbor and OSWorld-V2.

The remaining 13 oracle solutions have been retained to verify upstream corrections and integrate the affected tasks as they are resolved.

### Excluded Tasks

The following 13 tasks are excluded from the `osworld-v2.1` adaptation pending upstream remediation, in accordance with [Harbor's oracle verification requirements](https://github.com/harbor-index/adapters/blob/main/docs/adapters.mdx#broken-oracles-in-the-original-benchmark).

Exclusions are classified according to the [OSWorld-V2 task analysis criteria](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/.codex/skills/analyze-task/prompts/analyze-single-task.md#L33-L61).

| Task | Failed check | Finding | Upstream |
|---|---|---|---|
| 006 | Feasibility | A required document was inaccessible and no alternative copy was available. | [Issue #498](https://github.com/xlang-ai/OSWorld-V2/issues/498) |
| 011 | Feasibility, false negative | Human verification prevented unattended access to required resources. The evaluator also penalized valid references. | [Issue #531](https://github.com/xlang-ai/OSWorld-V2/issues/531) |
| 015 | False positive | Two independently incomplete submissions received full credit. | [Issue #532](https://github.com/xlang-ai/OSWorld-V2/issues/532) |
| 019 | False negative | A correctly completed submission received inconsistent scores across repeated evaluations. | [PR #254](https://huggingface.co/datasets/xlangai/osworld_v2_tasks/discussions/254) |
| 020 | Instruction and environment alignment | The supplied website does not support a required operation. The same oracle earned full credit with the proposed correction. | [Issue #500](https://github.com/xlang-ai/OSWorld-V2/issues/500) · [Website PR #1](https://github.com/Task-Web/budgetwise_web/pull/1) |
| 037 | Environment setup, false negative | Setup reported success after a dependency installation failed. Independently, rate-limited reference requests caused the evaluator to withhold credit for correct work. | [Issue #493](https://github.com/xlang-ai/OSWorld-V2/issues/493) |
| 055, 056 | Evaluator execution | Both evaluators failed to locate the required renderer in the Docker environment. Both tasks earned full credit during local verification with the proposed correction. | [Issue #460](https://github.com/xlang-ai/OSWorld-V2/issues/460) · [PR #241](https://huggingface.co/datasets/xlangai/osworld_v2_tasks/discussions/241) |
| 076 | False positive | A submission with an unresolved layout defect received full credit. | [Issue #533](https://github.com/xlang-ai/OSWorld-V2/issues/533) |
| 077 | Instruction alignment, false positive, false negative | Task materials contain conflicting requirements. Both visual and semantic evaluation produced incorrect verdicts. | [Issue #530](https://github.com/xlang-ai/OSWorld-V2/issues/530) |
| 079 | False negative | Two visual checks withheld credit from the benchmark's own completed presentation across separate evaluations. | [PR #255](https://huggingface.co/datasets/xlangai/osworld_v2_tasks/discussions/255) |
| 092 | Do-nothing evaluation, false positive | The initial environment received partial credit. An incomplete submission received full credit. | [Issue #534](https://github.com/xlang-ai/OSWorld-V2/issues/534) |
| 093 | False negative | A response parsing error caused the evaluator to withhold credit for correct work. A separate Qt 6 compatibility issue affects annotation evaluation. | [Issue #487](https://github.com/xlang-ai/OSWorld-V2/issues/487) · [PR #252](https://huggingface.co/datasets/xlangai/osworld_v2_tasks/discussions/252) |

### Special Treatments

In `osworld-v2.1`, task 033 can report successful setup following a failed dependency installation. A correction has been proposed upstream in [PR #251](https://huggingface.co/datasets/xlangai/osworld_v2_tasks/discussions/251).

The Harbor controller and local OSWorld-V2 runner verify the completion of the following setup operations.

| Operation | Tasks |
|---|---|
| Required dependency installation | 002, 022, 033 |
| Repository clone | 023, 033 |

These operations can exceed the desktop's default 120-second timeout. Both environments allow up to 900 seconds per command and stop setup if a command fails or times out.

Harbor checks the desktop before starting the agent. Both job configurations allow one retry on a fresh VM for a `HealthcheckError`. If the check fails twice, Harbor records an error without assigning a reward.

### Deviations from the Original Benchmark

Local verification was performed over a residential internet connection with the residential proxy disabled to preserve access to locally hosted benchmark websites.

The evaluated dataset uses the original task implementations from `osworld-v2.1`. Proposed upstream corrections were tested separately and have not been incorporated into the evaluated dataset.

### Known Limitations

**Task 090** — The unmodified input receives a reward of `0.0175` in both Harbor and OSWorld-V2. The adapter preserves the original scoring behavior pending upstream remediation through [PR #253](https://huggingface.co/datasets/xlangai/osworld_v2_tasks/discussions/253).

## Installation / Prerequisites

The provided job configurations run each desktop VM through Docker with KVM acceleration. The following instructions apply to a Linux workstation or server running Harbor and Docker on the same host.

### Docker host requirements

- Linux x86_64 with KVM support (`/dev/kvm`)
- Docker Engine and Docker Compose
- Python 3.12 or later
- [uv](https://docs.astral.sh/uv/), Git, `rsync` and `unzip`

On Ubuntu 24.04, install the build tools and OpenCV libraries required by the benchmark's Python environment.

```bash
sudo apt install build-essential python3-dev linux-libc-dev libgl1 libglib2.0-0t64
```

Install Harbor and the adapter from the adapters repository root.

```bash
uv tool install harbor
uv sync --project src/osworld-v2
```

### Benchmark setup

Follow the upstream [package setup](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/README.md#package-setup) and [task download instructions](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/README.md#download-task-classes-and-assets) for `osworld-v2.1`.

Access to both [task definitions](https://huggingface.co/datasets/xlangai/osworld_v2_tasks) and [task assets](https://huggingface.co/datasets/xlangai/osworld_v2_assets_gated) is required.

From the OSWorld-V2 checkout, download the desktop VM image specified in the [release manifest](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/benchmark_releases/osworld-v2.1.json).

```bash
uvx --from huggingface_hub hf download xlangai/v2-image \
    osworld-v2-ubuntu-x86.qcow2.zip \
    --repo-type dataset \
    --revision 6e16459a2feb5a8f1ed65babcfe7a2a6205d049d \
    --local-dir docker_vm_data

sha256sum docker_vm_data/osworld-v2-ubuntu-x86.qcow2.zip
```

Verify the checksum against `provider_images.docker.ubuntu.artifact_sha256` in the release manifest before extracting.

```bash
unzip docker_vm_data/osworld-v2-ubuntu-x86.qcow2.zip \
    -d docker_vm_data

export OSWORLD_V2_ROOT="$PWD"
```

The shared Ubuntu 24.04 controller image provides the benchmark's scoring dependencies and is built during [task generation](#usage-create-task-directories) with `--build-controller-image`.

### Networking and self-hosted services

The desktop VM runs services that use `172.17.0.0/16` and `172.25.0.0/16`. Keep trial networks and service addresses outside these ranges.

When using Docker's default address pools, reserve `172.25.0.0/16` once on the Docker host to prevent its allocation to a trial network.

```bash
docker network create --driver bridge \
    --subnet 172.25.0.0/16 reserve-172-25
```

The full dataset requires the following self-hosted services.

- [OSWorld-web](https://github.com/Task-Web/OSWorld-web/tree/osworld-v2.1) at `osworld-v2.1`
- [GitLab](https://github.com/Task-Web/gitlab) with GitLab Pages enabled and a registered runner

Both services must be accessible from the controller and desktop VM. If they share a host, leave ports 80 and 443 with OSWorld-web's Caddy proxy. Remove GitLab's host mappings for those ports, connect GitLab to Caddy's network and route the GitLab hostname and wildcard Pages domain through Caddy.

Export the following variables before generating and running tasks.

| Variable | Description |
|---|---|
| `WEBSITE_HOST_SUFFIX` | The `HOST_SUFFIX` used by OSWorld-web |
| `GITLAB_URL` | URL of the self-hosted GitLab instance |
| `GITLAB_PRIVATE_TOKEN` | GitLab administrator access token |

The generator writes the website host suffix and absolute VM disk path into each task. Regenerate the tasks with `--overwrite` if either changes.

### LLM Judge and Simulated User

Some tasks use an LLM to evaluate results or simulate user interaction. Oracle verification used Claude Sonnet 4.6 for both, following the [upstream configuration](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/scripts/bash/run_multienv_claude.sh#L19-L28).

Export `ANTHROPIC_API_KEY` and the following settings in the shell where you run Harbor.

```bash
export OSWORLD_EVAL_MODEL_PROVIDER=anthropic
export OSWORLD_EVAL_MODEL_NAME=claude-sonnet-4-6
export OSWORLD_EVAL_MODEL_API_KEY_ENV=ANTHROPIC_API_KEY

export OSWORLD_USER_SIM_PROVIDER=anthropic
export OSWORLD_USER_SIM_MODEL=claude-sonnet-4-6
export OSWORLD_USER_SIM_API_KEY_ENV=ANTHROPIC_API_KEY
```

## Troubleshooting

For unexpected results, inspect the individual trial's `result.json` under `jobs/<job_name>/<trial_name>/` or `trials/<trial_name>/`. A trial can contain both a reward and an exception.

| Issue | Resolution |
|---|---|
| Desktop VM fails to start | Confirm `/dev/kvm` is accessible to Docker and the configured VM disk exists on the Docker host. |
| Controller image unavailable | Repeat task generation with `--build-controller-image`. |
| Mocked websites are accessible from the host but unreachable from the desktop VM | Check for overlapping network ranges and verify the subnet reservation described under [Networking and self-hosted services](#networking-and-self-hosted-services). Docker network pruning can remove the reservation. |
| Tasks reference an outdated website deployment or VM disk path | Regenerate the affected tasks with `--overwrite` using the updated configuration. |
| Excessive memory usage during parallel execution | Both job configurations run four trials concurrently by default. Append `--n-concurrent 1` to run them sequentially. |
| `HealthcheckError` during task initialization | Run the affected task individually. During initialization, identify its controller container with `docker ps` and inspect its setup logs using `docker logs -f <container_name>`. |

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
