# Agents' Last Exam: Windows KiCad tasks

## Overview

Convert the public PCB layout task from [Agents' Last Exam v1.1](https://github.com/rdi-berkeley/agents-last-exam/tree/2e91edd3cd26baa35a38127c90c8e5241dfbe62f) to Harbor. The task asks an agent to design a board from a schematic. Harbor collects the submission, stops the agent VM and runs the original ALE evaluator on a **fresh Windows VM**.

**Windows is the first guest environment.** The [VM provider interface](#pluggable-vm-providers) is independent of the guest OS: the provider supplies the machine, and the environment runs the task on it.

This is a work in progress, not a registry release. Conversion needs no credentials. Running a trial requires a prepared Windows image and a VM provider. A second, private task (Navswitch) requires authorized reference files. No model parity is claimed.

## What is Agents' Last Exam?

[ALE](https://agents-last-exam.org/) evaluates agents doing professional work in real applications. The two KiCad tasks cover PCB layout and repairing a project for fabrication. Both use the upstream base variant.

## Adapter Features

- Select the public files pinned in [sources.json](src/agents_last_exam/sources.json). If GitHub Raw returns 502–504, stream the same commit's source archive once and keep only the listed code files. Verify every SHA-256 before importing task code. Render the prompt with ALE's `load()`, not a shortened task card.
- Run unmodified ALE `evaluate()` on a second desktop. Only the verifier receives `tests/`. Harbor restores the declared output to its original path. Collection failure prevents grading; an empty submission is still gradable.
- Keep valid fractional scores and zeros. Write `verifier/scorer.json` to distinguish a scorer error from a scored submission. A missing tool or broken scorer protocol leaves **no reward**.
- Build an independent Oracle board from the public schematic using KiCad 10. Alternatively, replay a locally supplied solution. Neither path uses gated answers.

### Pluggable VM providers

To move the PCB task from Volcengine to Tencent Cloud or a private VM pool, change the provider settings and export with the corresponding `--image` ID. The schematic, prompt, Oracle and ALE evaluator stay the same.

```mermaid
flowchart TB
    accTitle: Pluggable VM providers and agent hooks in a Harbor trial
    accDescr: The agent and verifier each use WindowsVmEnvironment on a separate VM acquired from the selected provider. Plugins receive agent lifecycle hooks and the Harbor trial-end event.

    job([Harbor job]) -.->|Trial end| plugins["Plugins<br/>egress · BoardReceipt"]
    job -->|1 · Run| agent["WindowsAgent<br/>Codex or Claude Code"]
    job -->|2 · Grade| verifier["ALE verifier<br/>KiCad evaluator"]
    agent -.->|Setup, start, stop| plugins
    agent -->|Agent VM| env["WindowsVmEnvironment<br/>Commands and file transfer"]
    verifier -->|Fresh verifier VM| env
    env -->|Acquire and release VMs| provider["VmProvider<br/>Volcengine · Tencent<br/>or a private VM pool"]

    classDef runtime fill:#eaf2ff,stroke:#3667ac,color:#142e53
    classDef resource fill:#dcf6ed,stroke:#188164,color:#124f40
    classDef optional fill:#fff3da,stroke:#b27924,color:#66410a
    class agent,env runtime
    class provider resource
    class plugins optional
```

**Solid arrows** show the execution path. The agent and verifier use the same environment class but run on **separate VMs**. **Dotted arrows** show optional plugin hooks. Only the trial-end hook also fires for Oracle and Nop.

| Component | Responsibility |
| --- | --- |
| [`VmProvider`](src/agents_last_exam/runtime/cloud/base.py) | Validate the image and resource request (`VmSpec`), acquire a machine, return its ID and address, report its state and release it. The interface has no Windows commands or KiCad dependencies. |
| [`WindowsVmEnvironment`](src/agents_last_exam/runtime/environments/windows_vm.py) | Wait for CUA, stage inputs, run commands through the Windows guest tools and collect artifacts. Harbor uses a fresh instance for grading. |
| [Agent and lifecycle plugins](#optional-windows-agent-and-plugins) | Choose how the agent runs and what to do before or after execution, independently of the VM provider. |

The [example job](run_agents-last-exam.yaml) uses `volcengine`. The [provider loader](src/agents_last_exam/runtime/cloud/__init__.py) accepts two built-in names (`volcengine` and `tencent`) and trusted external classes (`module:Class` or `/path/to/file.py:Class`). For example, if your lab supplies `DesktopPool`, replace the two provider fields under `environment.kwargs`:

```yaml
provider: my_lab.pool:DesktopPool
provider_params:
  pool: kicad-desktops
```

The runner constructs `DesktopPool(pool="kicad-desktops")`. No adapter changes are required. The pool must supply a clean Windows VM with a reachable private CUA endpoint for each phase and reclaim it on release.

**Adding another operating system is a different change.** A Linux environment could reuse the provider contract, but would need its own guest execution, file handling and task scripts. This adapter currently runs Windows guests only.

### Optional Windows agent and plugins

The [WindowsAgent](src/agents_last_exam/runtime/agents/windows.py) launches a preinstalled Codex or Claude Code CLI. In a local job config, replace the Oracle block with the commented model example. Use an HTTPS Responses endpoint for `codex` or Messages endpoint for `claude-code`. Supply `ALE_AGENT_API_KEY` through the runner environment. Harbor's `-m` overrides `kwargs.model.name`. Match the [guest CLI and MCP paths](src/agents_last_exam/runtime/agents/image.py) to the image.

Register one [job plugin](src/agents_last_exam/runtime/plugins/base.py) with a list of trusted extensions. Setup and start run in order, stop in reverse order, including partial startup failures. Those hooks apply to WindowsAgent; trial-end also runs for Nop and Oracle. File plugins may use relative imports. From the repository root, with the job prepared below:

```bash
harbor run -c job.local.yaml -y \
  --plugin agents_last_exam.runtime.plugins:Plugins \
  --plugin-kwarg 'plugins=[{"plugin":"./src/agents-last-exam/examples/board_receipt.py:BoardReceipt"}]'
```

The [receipt example](examples/board_receipt.py) records the returned board's hash without changing the score. The optional `egress` plugin provides **best-effort logging**, not isolation. It sets process-local proxy variables for clients that honor them. It does not change the Windows firewall or system proxy. It accepts HTTPS CONNECT to public destinations on port 443, logs the host and decision, and does not inspect tunnel payloads. The [default policy](src/agents_last_exam/runtime/plugins/egress.default.yaml) covers only the two model API domains and their subdomains. To use a different endpoint, pass `{"plugin":"egress","plugin_params":{"policy":"policy.yaml"}}`. Enforce any required isolation outside the guest.

## Generated Task Structure

```text
ale-engineering-pcb-layout-kicad-1/
  task.toml                  # Windows, separate verifier, output artifact
  instruction.md             # upstream runtime prompt
  environment/               # input/, software/, preflight.py, CLI replay Dockerfile
  solution/                  # solve.bat and independent builder or supplied output/
  tests/                     # test.bat, verify.py, provenance.py, case.json, tasks/
```

## Run Evaluation / Harness

**Registry:** not yet published. There is no working registry name or dataset tag. Use the local path below until publication.

From the adapters repository root, create the task as described in the next section, then:

```bash
cd src/agents-last-exam
UV_PROJECT_ENVIRONMENT=../../tmp/ale-runtime uv sync --locked --extra runtime --python 3.12
source ../../tmp/ale-runtime/bin/activate
cd ../..
cp src/agents-last-exam/run_agents-last-exam.yaml job.local.yaml
# Edit the local copy: provider, region, zone, subnet, security groups.
harbor run -c job.local.yaml --dry-run -y
```

The dry run checks job configuration only. The following command **provisions billable VMs**. Use a fresh one for each phase, not a static machine shared between phases.

```bash
harbor run -c job.local.yaml -y
```

The example selects Oracle. For the negative control change its name to `nop` in a separate copy. Check `result.json`, `verifier/reward.txt`, `verifier/scorer.json`, `artifacts/manifest.json`, `collection.json` and provider-side deletion for **both** instances. Do not publish job secrets or unredacted guest logs.

## Usage: Create Task Directories

From the repository root:

```bash
cd src/agents-last-exam
uv run --locked agents-last-exam --output-dir ../../datasets/agents-last-exam
cd ../..
```

This exports `engineering/pcb_layout_kicad_1` with ALE's snapshot label `cpu-free`. For a built-in provider, add `--image "$WINDOWS_IMAGE"` to the conversion command and use the appropriate provider image ID. Add `--overwrite` to regenerate an existing export. Use `--task-ids` to specify an ordered selection and `--limit N` to cap it.

**Oracle.** By default the [PCB builder](src/agents_last_exam/task-template/solution/build_mini_encabulator.py) runs under KiCad's Python on the agent VM. It checks the board against the schematic before submission. To replay an existing independent solution instead, provide `--oracle-dir DIR` containing `DIR/<task-id>/base/output/` for each selected task. Solutions are staged in `solution/`, not in the agent workdir.

**Navswitch (private only).** With approval for the [reference revision](https://huggingface.co/datasets/agents-last-exam/agents-last-exam-reference/tree/e6a990308d79da249d596871c2cc9a40396e4e22), from `src/agents-last-exam/`:

```bash
uv run --locked agents-last-exam --output-dir /path/to/private-tasks \
  --task-ids engineering/kicad_navswitch_library_integration_release_002 \
  --reference-dir /path/to/kicad_navswitch_library_integration_release_002/base/reference
```

The 36 files under `gold_project/` and `expected_outputs/` are checked against published Git blob IDs or LFS SHA-256 values, both before conversion and in the verifier. The converter never fetches gated files. Passing a reference directory without explicit task IDs selects both tasks. Keep this export private; do not upload it to the registry. Navswitch has no bundled Oracle: use an authorized independent solution for Oracle runs.

**Offline use.** See [OFFLINE.md](OFFLINE.md) for the locked Linux runner and public task bundle.

## Comparison with Original Benchmark (Parity)

No matched runs have been performed. Oracle, Nop and simulated transports are controls, not model scores. See the [validation record](validation.md).

| Agent | Model | Metric | Runs per side | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| Pending | Pending | Mean ALE score | 0 | Not selected | Not run | Not run |

After agreement on tasks, agent, model and run count, prepare matching configs using the [upstream guide](https://github.com/rdi-berkeley/agents-last-exam/blob/2e91edd3cd26baa35a38127c90c8e5241dfbe62f/docs/quickstart.md) and the local harness above. These are entry points, not a completed experiment:

```bash
# From the pinned ALE checkout, with the agreed Windows experiment
uv run python -m ale_run run my_experiment.yaml --dry-run
uv run python -m ale_run run my_experiment.yaml

# From the adapters root, with the matched WindowsAgent job
harbor run -c job.parity.yaml --dry-run -y
harbor run -c job.parity.yaml -y
```

Record the Harbor upstream revision used for parity separately from the local compatibility pin. Keep original attempts, exclude confirmed infrastructure failures from the valid-score denominator on both sides, and retain genuine agent failures. Inspect ambiguous CLI rejections before aggregating. Report raw run ranges and mean ± sample SEM. No parity or dataset PR exists yet.

## Notes & Caveats

- This converter covers 2 of the 122 ALE v1.1 tasks. The other 120 are excluded because this adapter implements only the two Windows KiCad workflows. Only PCB layout is publicly reproducible.
- The workdir is under `C:/ale` rather than ALE's E: drive. `WindowsVmEnvironment` stages the inputs directly. A Windows Dockerfile is also emitted for CLI replay with an operator-supplied KiCad base (`--build-arg KICAD_BASE=...`); `--container-base IMAGE` selects a container-only export. A container is not an interactive Windows parity run.
- The guest runs as the image's desktop user, not a Harbor-selected user. VM IDs are not OCI digests. Record the actual image identity, account privileges, tool versions and provider before interpreting results. Never grant the agent access to the host task tree or to the verifier VM.
- The collector limits each transfer to 2 GiB, extracted data to 4 GiB and 50,000 entries, and small control files to 16 MiB. It rejects links, junctions and incomplete archives.

## Installation / Prerequisites

- Converter: Python 3.11+ and uv. Runtime: Python 3.12, Harbor 0.30.0 via the `runtime` extra. For Tencent also select `--extra tencent`.
- Disposable Windows image with ALE's CUA server, PowerShell, Python 3.11+, KiCad 10 (including CLI, Python bindings, official footprints and initialized library table). Navswitch's upstream launcher requires the per-user KiCad 10 installation. Set `guest_python` to a bare Python executable or absolute local executable path.
- Volcengine requires `ve`, an `image-…` ID and NAT or EIP networking. Tencent requires an `img-…` ID, VPC and NAT or public-IP networking. Match disk size to the image. External [providers](src/agents_last_exam/runtime/cloud/base.py) must allocate fresh machines.
- **CUA is unauthenticated HTTP.** Use a trusted private network or authenticated tunnel and restrict inbound rules to the runner. Only private IPv4, IPv6 ULA and loopback literals are accepted. Public IP modes are for outbound traffic only. Do not expose the service publicly.

## Troubleshooting

- Missing input: confirm VM workdir upload, image ID and KiCad installation.
- Missing reward: check collection and `scorer.json` before retrying. Never convert a verifier error into a zero.
- Release error: use the reported provider and instance ID to verify deletion. On ambiguous creation failures check the provider by instance name before retrying.

## Citation

```bibtex
@article{sun2026agentslastexam,
  title = {Agents' Last Exam},
  author = {Sun, Yiyou and Han, Xinyang and Zhang, Weichen and others},
  journal = {arXiv preprint arXiv:2606.05405},
  year = {2026}
}
```

See the [upstream software and data licenses](https://github.com/rdi-berkeley/agents-last-exam#license) and separate reference access conditions.

## Authors & Contributions

Benchmark: the Agents' Last Exam authors. Windows KiCad conversion and execution integration: 智能知识 ([@richer421](https://github.com/richer421)).
