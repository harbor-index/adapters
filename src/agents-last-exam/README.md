# Agents' Last Exam: Windows KiCad PCB layout

## Overview

Convert the public PCB layout task from [Agents' Last Exam v1.1](https://github.com/rdi-berkeley/agents-last-exam/tree/2e91edd3cd26baa35a38127c90c8e5241dfbe62f) to Harbor. The agent gets a schematic. Harbor collects its board, stops the agent VM and runs ALE's original evaluator on a **fresh Windows VM**.

Conversion requires no credentials. A live trial requires a prepared desktop image and a provider. This is a work in progress, not a registry release or a model parity result.

## What is Agents' Last Exam?

[ALE](https://agents-last-exam.org/) evaluates agents doing professional work in real applications. In `engineering/pcb_layout_kicad_1` (base variant), the agent must place components, route connections and satisfy the board's mechanical and electrical constraints in KiCad.

## Adapter Features

- [sources.json](src/agents_last_exam/sources.json) selects the public task, pins code and data revisions and lists the Oracle files. The converter checks SHA-256 before importing ALE. On GitHub Raw 502–504 it reads only the listed sources from the same revision's archive.
- The prompt comes from ALE's `load()`, not the shorter task card. A separate verifier receives `tests/`, restores the submission and calls `evaluate()`. No scoring formula changes.
- Empty submissions and design violations can legitimately score zero. A failed transfer, missing KiCad CLI or invalid DRC report after CLI success leaves **no reward**. See `verifier/scorer.json` for scorer status.

### Pluggable VM providers

```mermaid
flowchart LR
    accTitle: Agent, Environment, Provider and Plugin
    accDescr: The Agent acts through the Environment. The Environment delegates resource management to the Provider. The Agent can also invoke optional Plugin hooks.

    agent("<b>Agent</b><br/>Chooses actions") --> env("<b>Environment</b><br/>Executes actions")
    env --> provider("<b>Provider</b><br/>Manages resources")
    agent -.-> plugin("<b>Plugin</b><br/>Handles lifecycle hooks")

    classDef core fill:#edf4ff,stroke:#4974b8,color:#143566
    classDef extension fill:#e5f7f1,stroke:#16836d,color:#115548
    class agent,env core
    class provider,plugin extension
    style plugin stroke-dasharray:5 4
```

[WindowsVmEnvironment](src/agents_last_exam/runtime/environments/windows_vm.py) handles CUA, Windows commands and file transfers. [VmProvider](src/agents_last_exam/runtime/cloud/base.py) handles validation, acquisition, status and release; it has no KiCad or guest OS logic. The two built-in providers share instance checks and lifecycle handling. A new provider does not require modifying the task or the agent.

The [example job](run_agents-last-exam.yaml) uses `volcengine`. For `tencent` use its matching image ID and networking options. For a trusted external pool, replace the following fields under `environment.kwargs`:

```yaml
provider: my_lab.pool:DesktopPool
provider_params: {pool: kicad-desktops}
```

The loader accepts `module:Class` or `/path/to/file.py:Class` and calls the class with `**provider_params`. Supply a fresh Windows desktop with a private CUA endpoint for each phase and reclaim it on release.

### Optional Windows agent and plugins

For a model run, replace the Oracle entry with the commented [WindowsAgent](src/agents_last_exam/runtime/agents/windows.py) example in the job YAML. Use Harbor's `model_name`, `base_url` and `model_api_key_name` fields, not a nested `kwargs.model`. Set `ALE_AGENT_API_KEY` on the host; put **only the variable name** in YAML. Harbor uses this name to redact trial text. Use an HTTPS Responses endpoint for `codex` or Messages endpoint for `claude-code`. For another provider specify its HTTPS endpoint explicitly. Check the [guest CLI and MCP paths](src/agents_last_exam/runtime/agents/image.py) on the image. ALE refreshes the CUA bridge at launch, but this agent uses the installed copy. Match the pinned source, dependency lock, coordinates and tool list on both desktops before comparing models.

[Agent hooks](src/agents_last_exam/runtime/plugins/base.py) are instantiated per agent under `agents[].kwargs.plugins`. Setup and start run in order; stop runs in reverse, even after partial startup. A trusted hook can use `plugin: module:Class` or `plugin: /path/to/file.py:Class` and optional `plugin_params`. The built-in `egress` hook only logs proxy-aware HTTPS CONNECT requests on port 443. It does **not** enforce isolation. Its [default policy](src/agents_last_exam/runtime/plugins/egress.default.yaml) covers the two model API domains; set `plugin_params: {policy: policy.yaml}` for another endpoint.

Use Harbor's own `--plugin` for trial events, including Nop and Oracle. For example, the [board receipt](examples/board_receipt.py) hashes the collected PCB without changing the score. From the repository root, add it to a configured job with `PYTHONPATH=src/agents-last-exam/examples harbor run -c job.local.yaml --plugin board_receipt:BoardReceipt -y`. This is a live run.

## Generated Task Structure

```text
ale-engineering-pcb-layout-kicad-1/
  task.toml       # Windows, separate verifier, output artifact
  instruction.md  # ALE runtime prompt
  environment/    # input/, software/, preflight.py, CLI replay Dockerfile
  solution/       # solve.bat and independent builder or supplied output/
  tests/          # test.bat, verify.py, pinned tasks/
```

## Run Evaluation / Harness

**Registry:** not yet published. Generate the local task below first. For a real run, export with the provider's image ID. From the adapters repository root:

```bash
cd src/agents-last-exam
UV_PROJECT_ENVIRONMENT=../../tmp/ale-runtime uv sync --locked --extra runtime --python 3.12
source ../../tmp/ale-runtime/bin/activate
cd ../..
cp src/agents-last-exam/run_agents-last-exam.yaml job.local.yaml
# Configure provider, region, zone, subnet and security groups in the local copy.
harbor run -c job.local.yaml --dry-run -y
```

The dry run checks configuration only. The following command **provisions billable VMs**:

```bash
harbor run -c job.local.yaml -y
```

The example selects Oracle. For the negative control use `name: nop`. Check `result.json` (including `reward_valid` and `exception_info`), `verifier/reward.txt`, `verifier/scorer.json`, `artifacts/manifest.json`, `collection.json` and provider-side deletion for **both** instances. Do not publish secrets or unredacted guest logs.

## Usage: Create Task Directories

From the repository root:

```bash
cd src/agents-last-exam
uv run --locked agents-last-exam --output-dir ../../datasets/agents-last-exam
cd ../..
```

The default export uses ALE's `cpu-free` snapshot label. Add `--image "$WINDOWS_IMAGE"` for a specific provider. Use `--overwrite` to regenerate, `--task-ids engineering/pcb_layout_kicad_1` for explicit selection and `--limit 1` to cap the export.

The [Oracle](src/agents_last_exam/task-template/solution/build_mini_encabulator.py) builds and checks a board from the public schematic with KiCad's Python. To replay a local solution, pass `--oracle-dir DIR`. Only `DIR/engineering/pcb_layout_kicad_1/base/output/mini_encabulator.kicad_pcb` is copied to `solution/output/`. See [OFFLINE.md](OFFLINE.md) for a locked Linux runner bundle.

## Comparison with Original Benchmark (Parity)

No matched model runs yet. Oracle and Nop are controls, not parity results. See [validation.md](validation.md) and [adapter PR #150](https://github.com/harbor-index/adapters/pull/150).

| Agent | Model | Metric | Runs per side | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| Pending | Pending | Mean ALE score | 0 | Not selected | Not run | Not run |

Agree on the single-task preflight, agent, dated model and repetitions with maintainers first. Match tool versions, prompts, launch arguments, timeouts, image and retries. Starting points for the [pinned upstream runner](https://github.com/rdi-berkeley/agents-last-exam/blob/2e91edd3cd26baa35a38127c90c8e5241dfbe62f/docs/quickstart.md) and Harbor:

```bash
# Pinned ALE checkout with the agreed experiment
uv run python -m ale_run run my_experiment.yaml --dry-run
uv run python -m ale_run run my_experiment.yaml
# Adapters root with matched WindowsAgent settings
harbor run -c job.parity.yaml --dry-run -y
harbor run -c job.parity.yaml -y
```

Record both revisions and every attempt. Keep genuine submission failures. Investigate ambiguous CLI rejections; report confirmed infrastructure failures separately. Compare raw run ranges and report mean ± sample SEM. No dataset or parity PR yet.

## Notes & Caveats

- Only **1 of 122** ALE v1.1 tasks is included. Navswitch requires 36 gated files and lacks a bundled Oracle, so the converter does not accept it or `--reference-dir`. The other 120 workflows are outside this Windows PCB integration.
- The VM stages inputs under `C:/ale` rather than ALE's E: drive. The Windows Dockerfile supports CLI replay with `--build-arg KICAD_BASE=...`; `--container-base IMAGE` creates a container-only export. This is not equivalent to interactive desktop execution.
- The guest runs as the image's desktop user. VM IDs are not OCI digests. Record actual image identity, privileges and versions. Never grant the agent access to the host task tree or the verifier VM.
- Collection limits: 2 GiB per transfer, 4 GiB expanded, 50,000 entries, 16 MiB per small control file. Links, junctions and incomplete archives are rejected.

## Installation / Prerequisites

- Converter: Python 3.11+ and uv. Host: Python 3.12. The `runtime` extra accepts Harbor 0.30 and 0.31. Both the project and offline locks select 0.30.0. For Tencent add `--extra tencent`.
- Disposable Windows image with ALE's CUA server, PowerShell, Python 3.11+, KiCad 10 (CLI, Python bindings, official footprints and initialized library table). `guest_python` is a bare Python executable or absolute local executable path.
- Volcengine: `ve`, `image-…` ID, NAT or EIP. Tencent: `img-…` ID, VPC, NAT or public-IP networking. Match disk size to the image.
- **CUA uses unauthenticated HTTP**, including the launch envelope with the CLI credential. It is deleted before execution, but the transport still needs a trusted private network or authenticated tunnel restricted to the runner. Only private IPv4, IPv6 ULA and loopback literals are accepted. Public IP modes are for outbound traffic only.

## Troubleshooting

- Missing input: check VM workdir upload, image ID and KiCad installation.
- Missing reward: inspect collection and scorer status before retrying. For Oracle, also check `agent/oracle.txt` and `agent/exit-code.txt`; a completed Harbor process alone does not prove the board was built.
- Release error: use the reported provider and instance ID to verify deletion. On ambiguous creation failures check the instance name before retrying.

## Citation

```bibtex
@article{sun2026agentslastexam,
  title = {Agents' Last Exam},
  author = {Sun, Yiyou and Han, Xinyang and Zhang, Weichen and others},
  journal = {arXiv preprint arXiv:2606.05405},
  year = {2026}
}
```

See the [upstream software and data licenses](https://github.com/rdi-berkeley/agents-last-exam#license).

## Authors & Contributions

Benchmark: the Agents' Last Exam authors. Windows KiCad conversion and execution integration: 智能知识 ([@richer421](https://github.com/richer421)).
