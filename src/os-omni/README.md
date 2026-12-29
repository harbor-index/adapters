# OS-Omni v1 Linux → Harbor

## Overview

This adapter covers the **48 Linux desktop tasks** in
[the v1 Linux execution list](https://github.com/OS-Copilot/OS-Omni/blob/7dbf4b63a8bc1ea6c68f154caceb3ace5aa5ade1/executions/v1/linux.yaml).
The full v1 inventory has 300 tasks. The generator selects `track == "linux"` from
`tasks/v1/manifest.json`, reads the pinned Git objects, and preserves the English
instructions. Report scores as **OS-Omni v1 Linux**, not full OS-Omni.

## What is OS-Omni?

[OS-Omni](https://github.com/OS-Copilot/OS-Omni) evaluates computer-use agents
on real applications. Tasks range from editing a document to transferring data
between applications. The original evaluator checks the final state. A genuine
`PASS` earns 1; a genuine `FAIL` earns 0. Setup and evaluator errors do not
measure task success and must be resolved before comparing scores.

## Adapter Features

- Each Docker trial boots a fresh QEMU overlay over a read-only, checksum-verified
  Linux disk. KVM is the default. TCG is opt-in.
- The [host-side agent](src/os_omni/agent.py) uses the pinned Linux prompt builder
  and reflection planner with `screenshot_only`, `code_adapter`, history 3 and
  at most 300 steps. It waits for a rendered 1920×1080 desktop. Only GUI commands
  reach the guest; the helper checks direct PyAutoGUI calls and `time.sleep`.
  This is an action contract, not a sandbox.
- The task agent runs as `osomni-agent`. The verifier runs as root in the same
  controller so it can observe the same VM. The agent does not own the runtime,
  disk, QMP socket or verifier files. The verifier clears both reward formats
  before loading the original evaluators with isolated Python.
- All 48 tasks include reference scripts. Some use application APIs or write
  files directly. Oracle coverage measures solvability and grading, not GUI-agent
  performance.

## Generated Task Structure

```text
datasets/os-omni/<task>/
  task.toml                    # name, upstream revision, limits and execution roles
  instruction.md               # original task text
  environment/                 # Docker, QEMU, guest initialization and GUI helper
  solution/solve.sh            # runs the bundled reference.py
  tests/test.sh                # verifier entry point
  tests/task.yaml              # pinned original specification
  tests/upstream-evaluators.tar.gz
  tests/LICENSE                # upstream Apache-2.0 license
  tests/provenance.json
```

Office comparison files, where required, are under `tests/`, outside the image
build context. `generation_report.json` at the dataset root records the selected
IDs and reference availability, not runtime results.

## Run Evaluation / Harness

The proposed registry command is `harbor run -d os-copilot/os-omni-linux -a oracle`.
The dataset is **not registered**. Use local paths until publication.
Commands below start at the adapters repository root. First follow
[VM setup](VM_SETUP.md) to prepare the guest and export `OS_OMNI_VM_DIR` and
`OS_OMNI_VM_SHA256`. Generate tasks as described below.

```bash
harbor run -a oracle -n 1 -p datasets/os-omni/linux-vscode-update-heading
harbor run -c src/os-omni/run_os-omni.yaml
```

The job defaults to one local Docker trial at a time. For a CLI agent,
`/workspace` is the controller, not the desktop. Read `/workspace/AGENTS.md`;
use `os-omni-computer screenshot --output /workspace/screen.png` and
`os-omni-computer action '{"type":"tap","target":[500,300]}'`.
Generic CLI runs are not comparable to the dedicated GUI agent.

## Usage: Create Task Directories

```bash
uv run --project src/os-omni --locked os-omni \
  --output-dir datasets/os-omni --require-oracles
```

`--output-dir` defaults to `datasets/os-omni` in an editable checkout.
`--source-dir` accepts an existing upstream Git repository containing the pin.
Otherwise the generator fetches it. `--split linux` selects the full desktop
track; `--split parity` selects a deterministic five-task development subset,
not the scope of the results below. `--task-ids` accepts upstream IDs and
`--limit` caps the selection. `--oracle-dir` supplies extra `<slug>.py` scripts;
`--require-oracles` rejects incomplete coverage. `--overwrite` replaces
selected directories and refuses an output containing unrelated tasks.
Use a separate directory for a subset.

### Optional setup cache

When guest downloads are unreliable, pass `--setup-cache-dir /absolute/path/to/inputs`.
Use a flat directory with the original URL basenames, preserving percent escapes.
The generator checks the SHA-256 of each requested file against the
[setup manifest](src/os_omni/setup_cache.py) and fails on missing or altered
inputs. Only listed setup files enter the build context. The guest receives
the same inputs at the original paths. Other downloads are unchanged.
The selected hashes and revision are recorded in `tests/provenance.json`.
Use identical files on the original benchmark side. The optional cache also
covers the two Calc seed workbooks and the JPEG shared by four GIMP tasks.
For GIMP, only the exact pinned download script is replaced with a file upload.
All other shell steps run unchanged.

To populate the directory from the pinned public dataset, run this from the repository root.

```bash
uv run --project src/os-omni --locked python - <<'PYTHON'
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen
from os_omni.setup_cache import SETUP_DIGESTS, SETUP_REPO, SETUP_REVISION

cache = Path("os-omni-inputs")
cache.mkdir(exist_ok=True)
for path, expected in SETUP_DIGESTS.items():
    with urlopen(f"{SETUP_REPO}{SETUP_REVISION}/{path}", timeout=180) as response:
        data = response.read()
    if sha256(data).hexdigest() != expected:
        raise ValueError(path)
    (cache / Path(path).name).write_bytes(data)
PYTHON
```

## Comparison with Original Benchmark (Parity)

These are **development results** for [the adapter PR](https://github.com/harbor-index/adapters/pull/79).
The table covers runs 1 and 2. Each percentage is passes divided by
48, multiplied by 100. Uncertainty is the sample standard deviation of the run
percentages divided by √2, in percentage points.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---:|---:|---:|---:|
| os-omni-gui@7dbf4b63a8bc | gpt-6.2-sol | pass@1 (%) | 2 | 48 | 75.0000 ± 2.0833 | 77.0833 ± 2.0833 |

Native passed 37 and 35 tasks; Harbor passed 38 and 36. The ranges overlap.
Harbor alone passed 2 and 3 tasks; native alone passed 1 and 2. No task
favored the same side exclusively in both runs. See
[metrics](parity_experiment.json) and [episode records](evidence/gui-results.csv).
The [dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/422)
uses the default network downloads. The [parity tracking PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/412)
links to the [result files on Harbor Index](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/15)
because the primary repository reached its file limit.
The two reported runs used an existing subscription with $0 in additional
model charges. This excludes the subscription and computing infrastructure.

For a new comparison, agree on the provider, model, cost and run order first.
Use the same registered model key, endpoint, generation settings and history
on both sides. The recorded model is the requested ID, not a dated provider
snapshot. Historical runs used a private screenshot relay; the following
commands use an upstream provider instead and cannot recreate that service.

```bash
git clone https://github.com/OS-Copilot/OS-Omni.git ../OS-Omni
git -C ../OS-Omni switch --detach 7dbf4b63a8bc1ea6c68f154caceb3ace5aa5ade1
export PYTHONPATH="$PWD/src/os-omni/src:$PWD/../OS-Omni"
export HELLOWORLD_IMAGE_HISTORY_WINDOW=3
# Set OS_OMNI_MODEL to a key in configs/models.yaml, and set its provider
# variables on the host. Do not copy credentials into the generated tasks.
: "${OS_OMNI_MODEL:?Choose an approved registry key}"
uv run --no-project --python 3.12 --with harbor==0.31.0 --with pillow \
  --with python-dotenv --with openai --with requests --with pyyaml \
  --with anthropic --with google-genai \
  harbor run -p datasets/os-omni --agent os_omni.agent:OSOmniAgent \
  -m "$OS_OMNI_MODEL" -n 1
```

For native execution, follow the [upstream Linux guide](https://github.com/OS-Copilot/OS-Omni/blob/7dbf4b63a8bc1ea6c68f154caceb3ace5aa5ade1/docs/linux_headless.md)
in a separate upstream environment. Prepare a clean `baseline` snapshot without
a Delta Chat cache, a loopback runtime port and the QMP socket. Set
`OS_OMNI_LINUX_RUNTIME_TOKEN`. Use a fresh output directory per run. Copy the
same offline initializer helper used by the generated tasks:

```bash
cp src/os-omni/src/os_omni/oracle_support/deltachat_guest_seed.py \
   ../OS-Omni/initializers/linux/deltachat_guest_seed.py
cd ../OS-Omni
python scripts/run_linux_qemu_batch.py --execution executions/v1/linux.yaml \
  --model "$OS_OMNI_MODEL" --output-dir runs/linux-1 \
  --qmp-socket "$QMP_SOCKET" --snapshot baseline --runtime-port "$RUNTIME_PORT"
```

The stock batch command is a baseline, not the historical wrapper. The measured
native side used `EpisodeRunner` with Docker transport to a fresh KVM guest,
the GUI code check, a rendered-screen gate and network disconnection after
setup. Both sides used the same planner modes, Office startup allowance, music
staging and Delta Chat helper. The agent supports an alternate registry via
`OS_OMNI_MODELS_YAML`; the stock native CLI reads its own `configs/models.yaml`.
Check that both point to the same model configuration before a paired run.

## Notes & Caveats

### Known differences from upstream

- The adapter covers the 48 Linux desktop tasks. Each trial boots a fresh QEMU overlay.
- Delta Chat uses offline messages. Historical GUI trials used cached profiles.
- The controller can stage verified public inputs and synthesizes music fixtures.
  Office startup allows at least 45 seconds.
- The verifier reads expected Office files outside the guest and grades the live desktop.

### Verifier isolation

The agent and verifier share the container to preserve unsaved desktop state.
Before grading, `osomni-agent` can write to `/workspace`, its home
`/home/osomni-agent`, and temporary directories such as `/tmp` and `/var/tmp`.
It can also change guest files through the desktop. None of these locations
is a verifier import root. The agent can create its own modules there.

The health check prepares root-only `/tests` and root-owned `/logs/verifier`
(mode 0755). Harbor provisions the tests after the agent finishes.
The root verifier clears both reward formats and uses `/run/os-omni-private`
for temporary files. Python starts with `-I`, excluding the working directory,
user site and `PYTHONPATH`. The verifier prepends only `/tests`,
`/opt/os-omni-adapter` and `/opt/os-omni` to the image interpreter's paths.
The image code and installed packages are root-owned. This assumes the
provided image and mounts with no additional writable import paths.
See the [import regression test](tests/test_verifier_imports.py).

### Run history and setup details

- **Run 3 (supplemental): Harbor 38/48, native 36/48.** Both sides passed
  35 tasks, Harbor alone passed three, native alone passed one, and both
  failed nine. We exclude this run from the mean and SEM because the inference
  client and the history available to the model changed during recovery.
  The original client supplied 57 scores and Cursor ACP supplied 20.
  After quota exhaustion, 19 ACP attempts returned subscription notices
  instead of actions. We reran only those episodes with `gpt-6.2-sol-low`
  in separate conversations that retained context throughout each episode.
  Of the 19 retries, 17 passed; the Calc demographic pivots task failed on
  both sides. For the native GIMP-to-Writer retry, we staged the same upstream
  JPEG after two download timeouts before the first action.
  To reconstruct all 48 pairs, fill only the blank scores in the
  [original ledger](evidence/gui-results.csv) using the
  [retry records](evidence/gui-run3-retries.csv) keyed by `run`, `task` and
  `side`. `replaced_unscored_sha256` identifies the original unscored result.
- Historical KVM runs used Harbor 0.31.0 and prepared disk SHA-256
  `4816cb75c3e053e5b27c3c1f5360132f8ae8e6a68ec029e7d101fc4caf2018f4`.
  [Oracle attempts](evidence/oracle-kvm.csv) include errors and retries:
  45 tasks passed in the main set and three Delta Chat tasks passed separately
  with offline setup. The [earlier TCG job](evidence/oracle-tcg.json) reports
  48/48 after reference corrections and resume. Neither is a clean verification
  of the revised template.
- The pinned release lacks `deltachat_guest_seed.py`. For new runs, both
  sides use an [offline adaptation](src/os_omni/oracle_support/deltachat_guest_seed.py)
  of the [earlier helper](https://github.com/OS-Copilot/OS-Omni/blob/a83222a1298936362d0714f21f7a6877ce7e3912/initializers/linux/deltachat_guest_seed.py).
  The guest's Delta Chat RPC creates six contacts and one group using
  non-routable `.invalid` addresses. The helper inserts the initializer's
  incoming messages before the app opens. The original group messages and
  Oracle replies go through the app's send API. The evaluator reads the
  latest visible messages, not delivery receipts. No live mail relay or
  account archive is required. The historical GUI runs used a cached
  profile, not this new seeder.
- LibreOffice gets at least 45 seconds at startup. The Rhythmbox tasks use
  the upstream music synthesis script on the controller, then transfer files
  to the guest. This avoids slow synthesis under emulation.
- Harbor's Docker network policy blocks external access during the agent and
  verifier phases. Use host-side inference. Plain `docker compose up` does not
  apply Harbor's phase policies.
- Harbor 0.31.0 lint flags `shared-verifier` and `compose-external-bind-mount`.
  Use an unprivileged agent and mount only the dedicated read-only disk
  directory. Privileged shell agents are outside this profile.
- Web tasks use the same guest but are a separate execution track. Browser
  setup and grading were not validated here. Other platforms require different
  runtimes. None of those tasks contribute to the Linux scores.

## Installation / Prerequisites

Use Python 3.12, `uv`, Git, Docker Compose v2 and an x86-64 Linux Docker host.
Install the CLI with `uv tool install harbor==0.31.0`. See [VM setup](VM_SETUP.md)
for disk provisioning, resource requirements, the archive checksum and the
explicit `OS_OMNI_ACCEL=tcg` option. Generation downloads pinned Office
comparison files and the Zotero BibTeX translator even with `--source-dir`.
Container builds and some guest initializers also require network access.

## Troubleshooting

If a disk hash differs, verify the trusted preparation manifest. Do not skip
the check. If the desktop does not start, check KVM access and the guest
runtime, display resolution and `/var/log/os-omni/qemu.log`. For scoring,
inspect `verifier/evaluation.json` and `verifier/error.txt` in the trial.
An ordinary `FAIL` writes `0` and the test script exits 1. Harbor 0.31.0
reads the reward file and counts a valid zero. Both stale reward formats
are removed because Harbor reads JSON first.
Command-check failures with return code 126 or 127 are evaluation errors.
Do not replace an infrastructure failure with zero or retry a genuine failure.

## Citation

Credit [OS-Copilot/OS-Omni](https://github.com/OS-Copilot/OS-Omni/tree/7dbf4b63a8bc1ea6c68f154caceb3ace5aa5ade1)
([Apache-2.0](https://github.com/OS-Copilot/OS-Omni/blob/7dbf4b63a8bc1ea6c68f154caceb3ace5aa5ade1/LICENSE)).
Each task redistributes the original YAML as `tests/task.yaml` and the pinned
`evaluators/` tree as `tests/upstream-evaluators.tar.gz`. `tests/provenance.json`
records the revision, source paths and any external comparison file's URL and
SHA-256. Four Office tasks include references from the
[OSWorld file cache](https://huggingface.co/datasets/xlangai/ubuntu_osworld_file_cache).
The three Zotero references include the unmodified
[BibTeX translator](https://github.com/zotero/translators/blob/6d4490de0544787693fe849b5215181bf19bda5c/BibTeX.js)
and its separate AGPL-3.0-or-later license in `solution/`. The VM is not
redistributed.

```bibtex
@misc{osomni-v1-linux,
  author = {{OS-Copilot}},
  title = {{OS-Omni} v1: Linux desktop execution inventory},
  year = {2026},
  howpublished = {\url{https://github.com/OS-Copilot/OS-Omni/tree/7dbf4b63a8bc1ea6c68f154caceb3ace5aa5ade1}}
}
```

## Authors & Contributions

Adapter: Jing Xiong. Original benchmark authors are credited in each
`task.toml`. Code, documentation and result checks were prepared with AI
assistance. Please report the task ID, versions and sanitized verifier output
when filing an issue.
