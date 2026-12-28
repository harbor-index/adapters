# Public PCB validation: 2026-12-28

## Live Windows controls

Harbor 0.30.0, CPython 3.12.13 on macOS, [ALE v1.1 and data pins](src/agents_last_exam/sources.json), `engineering/pcb_layout_kicad_1`, base variant. This checks task execution and scoring, **not model parity**.

| Control | Revision | Trial suffix | UTC | Reward |
| --- | --- | --- | --- | --- |
| nop | `e39c1e4` | `eaMk6dg` | 06:39:13–06:48:23 | 0 |
| oracle-first-attempt | `e39c1e4` | `iA9HRdJ` | 06:43:29–06:51:08 | No reward |
| oracle-fill-error | `7fc28f3` | `EzZHYXp` | 06:58:26–07:05:59 | No reward |
| oracle-corrected | `9b4ffc9` | `UX3Yi3n` | 07:13:00–07:25:54 | 1 |

Nop returned an empty directory and scored **0**. The corrected Oracle generated a board **on Windows from the public schematic** (no `--oracle-dir`) and scored **1** on a second desktop. Agent and host copies of the 181,231-byte PCB had identical SHA-256:

```text
8c6dba147401966dc5c467de9d0e1c26c1c2ce37a3b21071c8bac8752e943330
```

The agent-side DRC and a separate Linux check of the collected board found no violations or unconnected items. The verifier received the submission through the hash-checked upload path. Its KiCad command exited 0 with a report and the ALE evaluator returned 1. An optional second read after scoring failed, so there is no additional verifier-side hash receipt.

A standalone preflight built a separate board in a temporary directory on the Oracle desktop before Harbor ran. It was deleted, not replayed. The exports used by Nop and the final Oracle differed only in `solution/build_mini_encabulator.py`, which Nop never receives.

**Failed attempts retained.** The first Oracle run referenced a missing `VIATYPE_THROUGH` Python constant. Its verifier also failed the desktop readiness check. KiCad 10.0.0 [already constructs a through via](https://github.com/KiCad/kicad-source-mirror/blob/10.0.0/pcbnew/pcb_track.cpp#L102-L109). After removing the redundant setter, `pcbnew.ZONE_FILLER.Fill` crashed with `0xC0000005`. The external provider did not provision a verifier for that failed build. The builder now uses [`kicad-cli pcb drc --refill-zones --save-board`](https://docs.kicad.org/10.0/en/cli/cli.html) to persist the fill. Neither failure counted as a score. No changes to ALE's evaluator or the reward formula.

**Environment and teardown.** An out-of-tree `VmProvider` used on-demand Alibaba Cloud ECS in Singapore, Windows 10 build 19045, guest Python 3.12.7, KiCad CLI and pcbnew 10.0.0. The private image ID's SHA-256 prefix was `7a8c30c804553f1b`. CUA ran behind an authenticated Session Manager tunnel, with no public VM address or DNAT rule. The desktop account had administrator privileges. The provider waited for VM and system disk deletion before allocating the next phase. One Nop cleanup needed a retry. A separate audit at 07:26:34 UTC found no remaining instances or disks across 7 allocations and no active tunnels. These runs do not validate either built-in cloud API.

For the [live procedure](README.md#run-evaluation--harness), generate with the provider image ID and use `nop` or `oracle`, separate grading, one trial per job and no retries. See [PR #150](https://github.com/harbor-index/adapters/pull/150) for sanitized records.

The screenshot shows an offline check of the saved Harbor records and release audit, not the guest grader or a model run.

![Terminal verification of recorded Harbor results and cleanup](validation/windows-controls.png)

## Parity preflight

- [Pinned ALE](https://github.com/rdi-berkeley/agents-last-exam/tree/2e91edd3cd26baa35a38127c90c8e5241dfbe62f): the Linux host check passed (29 Python dependencies, 5 tools and PCB import). ALE and Harbor each enumerated one trial with placeholder credentials and no model call.
- The image has `codex-cli 0.0.0-agenthle-20260614` and Node 24.12.0. Its preinstalled CUA MCP source and lock differ from ALE's. In an isolated Windows scratch directory, the pinned bridge passed 14 tests. Explicit and default normalized modes listed the same 15 tools. No tool actions were invoked; this did not replace the installed bridge.
- Before measured runs, match the bridge and effective settings on two clean desktops. Confirm the agent, dated model and single-task pilot with maintainers. Account for the differing paths, CLI working directories, Git setup and verifier isolation.

## Reproduce from the adapters root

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

Both the locked version and [Harbor main 40e9424](https://github.com/harbor-framework/harbor/commit/40e942491c849dadf9316b6e8ea66e7735ab33ad) passed 69 adapter tests, default lint and a one-trial dry run. The follow-up checks used cached public inputs with all digests verified. The 12 repository tests, Ruff check and format passed. Only the locked Harbor version was used for live controls. The extended lint and structural results are below.

## Independent board build

On Linux x86-64, with KiCad 10.0.9, its Python bindings, a matching CLI on PATH, official footprints and an initialized global footprint table:

```bash
TASK=datasets/agents-last-exam/ale-engineering-pcb-layout-kicad-1
/usr/bin/python3 "$TASK/solution/build_mini_encabulator.py" \
  --schematic "$TASK/environment/input/mini_encabulator.kicad_sch" \
  --output-dir /tmp/ale-pcb-oracle
```

The Linux board passed DRC and schematic checks with no violations or unconnected items. UUIDs can differ between builds. In additional **simulated** desktop tests, a damaged first transfer recovered on retry. Persistent corruption, missing KiCad and a missing DRC report after a successful command each yielded no reward.

## Outstanding

- `harbor lint --extend-select ALL` flags `root-agent` (the image selects the desktop user) and `unpinned-image` (a VM ID is not an OCI digest).
- `python scripts/validate_adapter.py src/agents-last-exam`: 28 passed, 1 error, missing `parity_experiment.json`. The experiment plan, matched model runs, results upload and dataset PR are pending.
