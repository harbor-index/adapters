# ALE 2.0 Windows VM checks

**Task:** `engineering/pcb_layout_kicad_1`, base variant, ALE v1.1. These are execution controls, not model scores. The second task (Navswitch) was not run against the gated references.

**Runtime:** Harbor 0.27.0 on Linux x86-64, two fresh Windows 10 VMs (build 19045, Python 3.12.7). The adapter wheel provided `ale2harbor_v2.environments:WindowsVmEnvironment`. An out-of-tree provider allocated and released each machine via our cloud account. It also supplied the runner-side CUA port. No Harbor source patch or public CUA Cloud pool was used. The built-in Tencent and Volcengine providers were not used in these trials.

## Results on 2026-12-24 (UTC)

| Check | Nop | Oracle |
| --- | --- | --- |
| Start | 04:43:16 | 04:47:46 |
| End | 04:46:49 | 04:51:41 |
| Harbor process exit | 0 | 0 |
| Upstream evaluator reward | 0.0 | 1.0 |
| PCB files collected | 0 | 1 |
| Failed collections or skipped files | 0 | 0 |
| VMs and temporary forwarding rules left after teardown | 0 | 0 |

The negative control produced an empty output directory. The oracle replayed an independent board created with [build_mini_encabulator.py](scripts/build_mini_encabulator.py) from the **public schematic**, not an ALE answer. The board generator used KiCad 10.0.9 on Linux. The Windows verifier ran ALE's original `evaluate()` and KiCad 10.0.0. A second DRC check on the guest reported 0 errors, 0 warnings and 0 unconnected items.

The replay produced `artifacts/output/mini_encabulator.kicad_pcb` (174,835 bytes). Its SHA-256 matched the submitted board. Fresh builds can generate different KiCad object UUIDs; compare each retrieved board with its own input.

```text
Submitted  be2a9892253e79b94f7933c82253afa6dd5295304d3b8c350c9c077065af3aee
Retrieved  be2a9892253e79b94f7933c82253afa6dd5295304d3b8c350c9c077065af3aee
```

## Reproduction and limits

Follow the [task generation and oracle instructions](README.md#usage-create-task-directories). Run a fresh trial for each agent and compare `verifier/reward.txt` with `result.json`. Check `collection.json`, compare file bytes, and confirm VM release with your provider. Do not publish account-specific configuration, raw guest logs or model credentials.

These two controls cover VM startup, CUA transport, task staging, scoring, artifact transfer and cleanup. They are not evidence of autonomous PCB design or matched ALE/Harbor model performance.
