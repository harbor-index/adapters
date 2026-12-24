# Agents' Last Exam: Windows KiCad tasks and the ALE 2.0 VM runtime

## Overview

This adapter converts two [ALE v1.1](https://github.com/rdi-berkeley/agents-last-exam/tree/2e91edd3cd26baa35a38127c90c8e5241dfbe62f) tasks. Start with PCB layout: it needs only public files. Navswitch also needs approved verifier references. The converter and Windows runtime ship together. [Plugins](#write-the-task-once-change-the-experiment-with-plugins) let you change execution policy without rewriting the benchmark. No gated answers, credentials, cloud accounts or VM images are included.

## What is Agents' Last Exam?

[Agents' Last Exam](https://agents-last-exam.org/) evaluates agents on professional work in real applications. These two tasks use KiCad on a Windows desktop. One asks for a routed circuit board; the other asks for a repaired project and fabrication outputs.

## Adapter Features

- Fetch a fixed set of files from the pinned ALE code and [public data](https://huggingface.co/datasets/agents-last-exam/agents-last-exam-data) revisions. Check SHA-256 before importing any task code.
- Render the instruction using upstream `load()`. For example, the runtime Navswitch prompt includes a library-qualified footprint constraint missing from the shorter task card.
- Run upstream `evaluate()` on the guest through a small file and command session. Use the same evaluator and KiCad DRC logic, not a reimplementation of the score. Preserve fractional rewards.
- Upload only inputs, launcher and preflight to the workdir. Harbor stages verifier files after the agent phase.

The wheel includes a [composable agent lifecycle](#write-the-task-once-change-the-experiment-with-plugins) in `agents_last_exam.runtime`:

- `WindowsVmEnvironment` acquires one machine per trial, waits for the guest CUA service, uploads inputs and executes Windows commands. A `VmProvider` supplies and releases the machine.
- `WindowsAgent` can launch a preinstalled Codex or Claude Code CLI in that guest. It records the CLI exit status and retrieves the session for Harbor's trajectory converter. Oracle and Nop need neither a model nor this agent.
- The collector packs directories in the VM, transfers ranges, retries interrupted reads and checks SHA-256 before extraction. Inspect `collection.json` for skipped files and failed downloads: a successful process exit alone is not a completeness check.

### Write the task once. Change the experiment with plugins.

**Same schematic. Same KiCad grader. Different execution policies.** Register one Harbor job plugin and select the extensions you want to run. A team can supply its own model gateway, resource monitor or artifact archive as a Python module or file on the runner. It does not have to patch Harbor, fork this adapter or rebuild the task image to load a new hook.

| [Hook](src/agents_last_exam/runtime/plugins/base.py) | When it runs | Example use |
| --- | --- | --- |
| `on_agent_setup` | Before the harness configuration is written | Select a gateway or stage a file in the guest. |
| `on_agent_start` | Immediately before the CLI starts | Start monitoring or set environment variables. |
| `on_agent_stop` | After the CLI, before grading | Stop monitoring or undo agent-only network settings. |
| `on_trial_end` | When Harbor emits the trial-end event | Inspect the result and collected artifacts, even for Oracle or Nop. |

The first three hooks belong to [WindowsAgent](src/agents_last_exam/runtime/agents/windows.py). Plugins start in list order and stop in reverse order:

```text
start A → start B → run agent → stop B → stop A → grade → trial-end B → trial-end A
```

If B fails during startup, both B and A get a cleanup attempt. The same reverse-order cleanup runs on agent timeout. This is not a guarantee that an external action (e.g. restoring a firewall rule) succeeds. Check plugin logs. One plugin instance can serve concurrent trials, so keep per-trial state on the session or in the trial directory.

**Try the [BoardReceipt example](examples/board_receipt.py).** From the adapters repository root, use the job configuration described below. This example is a standalone file outside the package. It writes `board-receipt.json` next to `result.json` after collection, without changing the score. A missing board produces a null digest.

```bash
harbor run -c job.local.yaml -y \
  --plugin agents_last_exam.runtime.plugins:Plugins \
  --plugin-kwarg 'plugins=[{"plugin":"./src/agents-last-exam/examples/board_receipt.py:BoardReceipt"}]'
```

Use `package.module:Class` or `./file.py:Class` for your own subclass of `agents_last_exam.runtime.plugins.Plugin`. Each entry accepts `enabled` and `plugin_params`. Only load trusted plugins: they execute on the runner and can access the VM and model configuration. The bundled plugin is [egress](src/agents_last_exam/runtime/plugins/egress.py); monitoring, gateway routing and archiving are extension examples, not bundled services.

## Generated Task Structure

```text
ale-engineering-pcb-layout-kicad-1/
  task.toml                  # Windows workdir, timeout, source revisions, output artifact
  instruction.md
  environment/               # input/, software/, preflight.py
  tests/                     # test.bat, verify.py, case.json, upstream tasks/
  solution/                  # optional, only with --oracle-dir
```

## Run Evaluation / Harness

Run these commands from `src/agents-last-exam/`. Generate one task (next section), then install the plugin and Harbor **in the same environment**. Keep the runtime separate from the converter's uv environment.

```bash
python3.12 -m venv /tmp/ale-harbor-env
source /tmp/ale-harbor-env/bin/activate
python -m pip install 'harbor==0.27.0' .
cp run_agents-last-exam.yaml ../../job.local.yaml
cd ../..
# Configure the provider and the requested agent before running.
harbor run -c job.local.yaml --dry-run -y
harbor run -c job.local.yaml -y
```

The first command checks configuration, not guest readiness. The second creates a billable machine. Use `nop` for the empty-output control. For `oracle`, first supply a known-good submission using `--oracle-dir`. The verifier writes `C:/logs/verifier/reward.txt` and Harbor retrieves `artifacts/output/`.

**Choosing a VM.** The example uses a private subnet with existing NAT. Set region, zone, subnet and security groups in `environment.kwargs.provider_params`. The image must be large enough for the installed tools; adjust `storage_mb` in the local task config to match the image's minimum disk size.

| Provider | Operator supplies |
| --- | --- |
| `volcengine` | A configured `ve` CLI, an `image-…` ID and network type `nat` or `eip`. |
| `tencent` | `tencentcloud-sdk-python-cvm` installed in the runner environment, SDK credentials, an `img-…` ID, `network.vpc_id` and type `nat` or `public_ip`. |
| `my_module:Provider` or `/path/provider.py:Provider` | An implementation of [VmProvider](src/agents_last_exam/runtime/cloud/base.py). Replace `provider_params` with its constructor arguments. It can resolve an ALE snapshot itself. |

**Model trials.** Replace Oracle with the commented `WindowsAgent` entry. Use a Responses endpoint for `codex` or a Messages endpoint for `claude-code`. Supply the API key through the referenced environment variable, never in YAML. Match the [guest paths](src/agents_last_exam/runtime/agents/image.py) and the selected CLI installation. The host reaches the guest at `cua.port`; the in-guest MCP bridge expects localhost port 5000.

To limit outbound traffic during the model phase, copy the [policy](src/agents_last_exam/runtime/plugins/egress.default.yaml), review its domains and include the model endpoint. With Harbor 0.27, register plugins on the command line rather than under a top-level YAML key:

```bash
harbor run -c job.local.yaml -y \
  --plugin agents_last_exam.runtime.plugins:Plugins \
  --plugin-kwarg 'plugins=[{"plugin":"egress","plugin_params":{"policy":"policy.yaml"}}]'
```

The guest firewall policy is not a substitute for network isolation. It does not cover Oracle, Nop or verification. Use disposable, isolated VMs; never expose the unauthenticated CUA service publicly. Store provider configuration outside the source tree.

## Usage: Create Task Directories

From `src/agents-last-exam/`, set `WINDOWS_IMAGE` to a prepared VM image ID. Omit the image flag to use the upstream label with your own provider:

```bash
uv sync --locked
uv run agents-last-exam --output-dir ../../datasets/agents-last-exam --image "$WINDOWS_IMAGE"
```

| ALE task ID | Selection | Verifier inputs |
| --- | --- | --- |
| `engineering/pcb_layout_kicad_1` | Default | Public schematic, KiCad CLI on the guest |
| `engineering/kicad_navswitch_library_integration_release_002` | Added when passing `--reference-dir` | Approved local `gold_project/` and `expected_outputs/` |

Use `--task-ids` with one or more IDs to restrict selection, `--limit N` to take the first N, and `--overwrite` to regenerate matching tasks. For providers that take an image ID use `--image IMAGE_ID`; by default `docker_image` carries the ALE snapshot label `cpu-free`.

```bash
# Optional Navswitch export for authorized operators. Keep this destination private.
uv run agents-last-exam --output-dir /path/to/private-tasks \
  --task-ids engineering/kicad_navswitch_library_integration_release_002 \
  --reference-dir /path/to/kicad_navswitch_library_integration_release_002/base/reference
```

Use the [ALE v1.1 reference revision](https://huggingface.co/datasets/agents-last-exam/agents-last-exam-reference/tree/e6a990308d79da249d596871c2cc9a40396e4e22) only with approval. This option copies locally supplied reference files into **tests/reference/**. Do not publish that export, mount it in the solver, or give an agent access to the host task tree.

To replay independent known-good submissions, pass `--oracle-dir DIR` where each solution lives under `DIR/<ALE task ID>/base/output/`. The generated Oracle copies those files into the same output directory the agent uses. No solution is synthesized or taken from verifier references.

**Reproducing the PCB oracle.** The independent generator uses the public schematic and standard KiCad libraries. Run it with KiCad 10's Python bindings, matching CLI on PATH, installed footprints and initialized global footprint table. Set `--footprints` if necessary. This is a reference replay, not a model submission.

```bash
DATASET=../../datasets/agents-last-exam
TASK=$DATASET/ale-engineering-pcb-layout-kicad-1
/usr/bin/python3 scripts/build_mini_encabulator.py \
  --schematic "$TASK/environment/input/mini_encabulator.kicad_sch" \
  --output-dir ./oracle/engineering/pcb_layout_kicad_1/base/output
uv run agents-last-exam --output-dir "$DATASET" --overwrite \
  --image "$WINDOWS_IMAGE" --oracle-dir ./oracle
```

**Optional offline bundle.** On Linux x86-64 with Python 3.12, download the locked wheels once. The builder checks their hashes, adds the locally built adapter wheel, and writes an installable ZIP. It rejects gated tasks. Keep bundles with non-public configuration or solutions private.

```bash
python3.12 -m pip download --only-binary=:all: --no-deps --require-hashes \
  -r harbor-runtime.lock -d /tmp/ale-wheels
python3.12 scripts/build_bundle.py --task "$TASK" \
  --wheelhouse /tmp/ale-wheels --output /tmp/ale-pcb.zip
```

The ZIP includes `tasks/`, `plugin/agents_last_exam/runtime/`, `wheels/`, `harbor-runtime.lock`, `VERSION.json` and `job.example.yaml`. See the enclosed offline instructions. Cloud tools and the actual Windows desktop remain external.

## Comparison with Original Benchmark (Parity)

Native Windows checks on the public PCB task: **Oracle 1.0; Nop 0.0**. Both used Harbor 0.27.0 and the bundled VM environment. The board returned from Windows matched the submitted file byte for byte. See [validation details](validation.md). These controls are not matched agent/model parity runs. No registry release or parity result is claimed.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| Pending | Pending | Mean ALE score | 0 | 2 tasks | Not run | Not run |

To check conversion from this directory:

```bash
uv run python -m unittest discover -s tests -v
# In the Harbor environment above, from src/agents-last-exam/:
ALE_PUBLIC_TESTS=1 PYTHONPATH=src python -m unittest discover -s tests -v
```

The second command downloads public files. Its synthetic markers check staging and missing-reference errors, not answers or scores.

## Notes & Caveats

- This slice covers only the two KiCad tasks, not the other 120 selected tasks. It assumes the upstream base variant. Both use the default setup without required credentials.
- The guest uses `C:/ale` instead of ALE's default E: drive. A local guest session supplies just the calls these evaluators need. A Harbor backend must stage the environment directory in the configured workdir and use a fresh desktop per trial.
- The default export is image-only: including a Dockerfile would suppress Harbor's workdir upload. For **non-interactive verifier replay only**, `--container-base IMAGE` instead generates a Windows Dockerfile using your preconfigured KiCad CLI image. A container does not stand in for an interactive desktop evaluation.
- No benchmark or Harbor core modifications are needed. The two exports are experimental; a dry run does not establish that the desktop, CLI or oracle works.

## Installation / Prerequisites

Python 3.11+ and uv for conversion; Harbor 0.27.0 for the local checks. For execution, use a Windows desktop with Python 3.11+ on PATH, PowerShell, KiCad 10.0.0 (including `kicad-cli`), a configured KiCad user profile and ALE's CUA server. Set `guest_python` to the Python executable used for file collection. The model agent additionally needs its CLI and the CUA MCP bridge.

## Troubleshooting

- Missing input at preflight: check environment-directory upload and the configured workdir.
- Missing verifier file: check the authorized reference root. Missing references are configuration failures, not zero-scoring submissions.
- No solution: use `nop` for a smoke test or supply your own known-good outputs before selecting `oracle`.

## Citation

```bibtex
@article{sun2026agentslastexam,
  title = {Agents' Last Exam},
  author = {Sun, Yiyou and Han, Xinyang and Zhang, Weichen and others},
  journal = {arXiv preprint arXiv:2606.05405},
  year = {2026}
}
```

See the [upstream software and data licenses](https://github.com/rdi-berkeley/agents-last-exam#license) and the separate reference access conditions.

## Authors & Contributions

Benchmark: the Agents' Last Exam authors. Windows KiCad adapter and ALE 2.0 execution runtime: 智能知识 ([@richer421](https://github.com/richer421)).
