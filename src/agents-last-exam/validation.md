# Windows KiCad validation record

## 2026-12-26 — separate-verifier revision

Code under test: `ea05d7b`, Harbor 0.30.0, Python 3.12. The [source manifest](src/agents_last_exam/sources.json) pins ALE v1.1, public data and reference identities. This run used **no cloud accounts, licensed reference contents or model calls**. No current Windows end-to-end score or matched parity result is claimed.

| Check | Result | What was exercised |
| --- | --- | --- |
| Adapter suite | 67 passed, 0 skipped | Public downloads enabled; real conversion, mock cloud, transfer and scorer cases |
| Public PCB | Pass | Generated from the CLI; default Harbor lint and Oracle dry run (one trial) |
| Model config | Pass | Dry run with WindowsAgent, model override, egress and the external receipt plugin; no authentication or CLI launch |
| Local KiCad | Pass | KiCad 10.0.9 on Linux x86-64 built a 174,835-byte board from the public schematic. Zero DRC violations, unconnected items or schematic parity errors |
| Harbor trial sequencing | Pass in simulation | Real Harbor trial and artifact handler with simulated Windows guests, replaying the Linux board and DRC report. Separate agent and verifier acquisitions/releases. Nop 0, Oracle 1, failed transfer **no score** |
| Navswitch scoring | Pass in simulation | Pinned upstream evaluator, synthetic reference markers and mocked nested scorer. Valid 0 and 0.5 retained. Exit 9 and non-JSON output produced error records without rewards |
| Packaging | Pass | Installed the bundle with networking disabled on Linux x86-64 / Python 3.12. Wheel and exported source imports, `pip check`, task lint and dry run passed |
| Static checks | Pass | Ruff 0.17.8 check and format, plus 12 repository script tests. PowerShell 7 parsed the guest scripts; cross-platform checks covered process metadata and file manifests |

A clean-checkout repeat encountered a GitHub Raw outage and an anonymous Contents API rate limit. The converter now streams the pinned GitHub archive on a Raw 502–504 and still checks each selected SHA-256. With that change, all 67 tests passed in a fresh environment; the PCB export was byte-identical to the original verified export.

### Reproduce the public checks

From the repository root, use a fresh environment outside the scanned adapter source. The public tests download only pinned public files. Navswitch staging uses synthetic fixtures and cannot validate an actual submission.

```bash
cd src/agents-last-exam
UV_PROJECT_ENVIRONMENT=../../tmp/ale-runtime uv sync --locked --extra runtime --python 3.12
source ../../tmp/ale-runtime/bin/activate
ALE_PUBLIC_TESTS=1 python -m unittest discover -s tests -v
agents-last-exam --output-dir ../../datasets/agents-last-exam
cd ../..
uvx ruff@0.17.8 check src/agents-last-exam
uvx ruff@0.17.8 format --check src/agents-last-exam
python -m unittest discover -s scripts/tests
harbor lint datasets/agents-last-exam/ale-engineering-pcb-layout-kicad-1
harbor run -c src/agents-last-exam/run_agents-last-exam.yaml --dry-run -y
```

To reproduce the independent build, use KiCad 10's Python bindings, the matching CLI on PATH, official footprints and an initialized global footprint table. The builder fails if the board does not pass DRC and schematic checks. Board UUIDs can vary between builds.

```bash
TASK=datasets/agents-last-exam/ale-engineering-pcb-layout-kicad-1
/usr/bin/python3 "$TASK/solution/build_mini_encabulator.py" \
  --schematic "$TASK/environment/input/mini_encabulator.kicad_sch" \
  --output-dir /tmp/ale-pcb-oracle
```

### Open checks

- `python scripts/validate_adapter.py src/agents-last-exam`: **28 passed, 1 error**, missing `parity_experiment.json`. Both matched runs and publication are pending.
- `harbor lint --extend-select ALL` additionally flags `root-agent` and `unpinned-image`. The provider runs under the prepared desktop account and takes a VM snapshot ID, not an OCI digest. No user switching or immutable image attestations are claimed.
- Re-run on fresh Windows VMs with a documented provider and image. Check the native KiCad Python launch, the actual CUA and PowerShell paths, verifier transfer, scores, collection records and deletion of both instances. The previous live runs below predate the isolation and lifecycle changes.
- Do not count a scorer error as a model failure. For ambiguous KiCad rejection, inspect the submitted board and CLI exit status; retain invalid-submission scores. Do not redistribute any private Navswitch export.

---

## Historical Windows controls — previous shared-VM implementation

**Task:** `engineering/pcb_layout_kicad_1`, base variant, ALE v1.1. These are execution controls, not model scores. The second task (Navswitch) was not run against the gated references.

**Runtime:** Harbor 0.27.0 on Linux x86-64, two fresh Windows 10 VMs (build 19045, Python 3.12.7). The adapter wheel supplied `WindowsVmEnvironment`. These cloud trials preceded the Python namespace cleanup. The current entry point is `agents_last_exam.runtime.environments:WindowsVmEnvironment`. An out-of-tree provider allocated and released each machine via our cloud account. It also supplied the runner-side CUA port. No Harbor source patch or public CUA Cloud pool was used. The built-in Tencent and Volcengine providers were not used in these trials.

### Results on 2026-12-24 (UTC)

| Check | Nop | Oracle |
| --- | --- | --- |
| Start | 04:43:16 | 04:47:46 |
| End | 04:46:49 | 04:51:41 |
| Harbor process exit | 0 | 0 |
| Upstream evaluator reward | 0.0 | 1.0 |
| PCB files collected | 0 | 1 |
| Failed collections or skipped files | 0 | 0 |
| VMs and temporary forwarding rules left after teardown | 0 | 0 |

The negative control produced an empty output directory. The oracle replayed an independent board created with [build_mini_encabulator.py](src/agents_last_exam/task-template/solution/build_mini_encabulator.py) from the **public schematic**, not an ALE answer. The board generator used KiCad 10.0.9 on Linux. The Windows verifier ran ALE's original `evaluate()` and KiCad 10.0.0. A second DRC check on the guest reported 0 errors, 0 warnings and 0 unconnected items.

The replay produced `artifacts/output/mini_encabulator.kicad_pcb` (174,835 bytes). Its SHA-256 matched the submitted board. Fresh builds can generate different KiCad object UUIDs; compare each retrieved board with its own input.

```text
Submitted  be2a9892253e79b94f7933c82253afa6dd5295304d3b8c350c9c077065af3aee
Retrieved  be2a9892253e79b94f7933c82253afa6dd5295304d3b8c350c9c077065af3aee
```

### Reproduction and limits

For the current, two-VM procedure see [task generation and oracle instructions](README.md#usage-create-task-directories). Run a fresh trial for each agent and compare `verifier/reward.txt` with `result.json`. Check `collection.json`, compare file bytes, and confirm VM release with your provider. Do not publish account-specific configuration, raw guest logs or model credentials.

These two controls cover VM startup, CUA transport, task staging, scoring, artifact transfer and cleanup. They are not evidence of autonomous PCB design or matched ALE/Harbor model performance.

### Separate WindowsAgent integration check

On a third disposable VM, we ran a short, **non-benchmark** task using the bundled `WindowsAgent` and a live Codex CLI. The task asked for a KiCad XML netlist from the same public schematic. It did not provide the PCB oracle, ask the model to perform the full layout, or use any gated material.

- The CLI exited with code 0. This separate netlist check passed; the VM and the temporary forwarding rule were released. The runner retrieved a five-step ATIF v1.7 trajectory.
- The XML contained 17 components and 12 nets. The 31,847-byte file had the same SHA-256 on the guest and the runner: `34c58d5f51ae39e389bc97811080cf0c9d14b9fec422ec1d9f9f357e0b58c52a`.
- The egress plugin ran and recorded teardown, but it detected an enabled outbound allow rule and a missing saved rule. **This run does not establish continuous network isolation.** Do not treat it as an offline benchmark result.

For reproducibility, the Nop and Oracle checks preceded a change to scratch-file cleanup in the guest runner. This live agent check used the updated code that removes the launch file before invoking the CLI and handles cleanup on errors.
