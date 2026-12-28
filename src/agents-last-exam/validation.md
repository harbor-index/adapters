# Public PCB validation — 2026-12-28

Code under test: `e19c250`. Adapter contract v1 at `harbor-index/adapters@7affaea`; Harbor 0.30.0 on Python 3.12.13. The [manifest](src/agents_last_exam/sources.json) pins ALE v1.1 and its public data. **No live Windows VM, cloud API or model was used for this revision.**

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

69 adapter tests (public downloads enabled), 12 repository tests, Ruff, default lint and one-trial dry run passed. The prompt, pinned upstream sources and public inputs matched the previous PCB export byte for byte. Both guest packing tests also passed on Python 3.11.15, where the previous streaming compression argument caused a TypeError.

The model example passed Harbor preflight and dry run with a dummy credential. A separate check confirmed Harbor scrubbed the dummy key from a text log. This does not guarantee redaction of arbitrary or binary outputs. The [offline bundle](OFFLINE.md) installed on Linux x86-64 / Python 3.12 without networking; `pip check`, wheel and plugin imports, task lint and Oracle dry run passed.

## Independent board build

On Linux x86-64, with KiCad 10.0.9, its Python bindings, a matching CLI on PATH, official footprints and an initialized global footprint table:

```bash
TASK=datasets/agents-last-exam/ale-engineering-pcb-layout-kicad-1
/usr/bin/python3 "$TASK/solution/build_mini_encabulator.py" \
  --schematic "$TASK/environment/input/mini_encabulator.kicad_sch" \
  --output-dir /tmp/ale-pcb-oracle
```

The board had **0 violations, 0 unconnected items and 0 schematic parity issues**. Its 174,835 bytes matched the board transferred in the simulation below (SHA-256 `0e87a1e7a90f06ee1c5bc4d446b523b337acf6aab9f7f1b3d44dff289db23dfc`). UUIDs can differ across builds.

## Additional local controls (simulated desktops)

These were separate diagnostic runs, not the unit tests above. Real Harbor trials exercised artifact handling, the adapter's job runner, packing, collection, the exported verifier and ALE's `evaluate()`. A fake provider and HTTP endpoint stood in for Windows guests. The Oracle replayed the Linux board; PowerShell 7.7.1 on macOS ran the ALE scripts with a replay of that board's DRC report. Each case acquired and released two distinct **simulated** instances in sequence.

| Case | Result |
| --- | --- |
| Nop, including a stale board pre-placed on the verifier | 0; the stale file was removed |
| Oracle | 1 |
| First transfer corrupted | 1 after retry; original bytes recovered |
| Both transfers corrupted | Failed manifest, no grading or reward |
| Missing KiCad CLI | Scorer error, no reward |
| CLI exits 0 without a report | Scorer error, no reward |

PowerShell also parsed the guest scripts and exercised launch-envelope deletion, duplicate startup, cancellation, directory creation and file manifests. This did not exercise native Windows process handling.

## Outstanding

- Run Nop and Oracle on fresh Windows desktops using the [documented procedure](README.md#run-evaluation--harness). Record the revision, provider, image, account privileges and tool versions. Retain sanitized `result.json`, `collection.json`, manifest, scorer output, terminal screenshot and provider-side confirmation that both instances were deleted. [Earlier live controls](https://github.com/richer421/adapters/blob/23f1cb0764acf574e931ca99780f0cf238669e95/src/agents-last-exam/validation.md#historical-windows-controls--previous-shared-vm-implementation) used Harbor 0.27.0 and a shared verifier; they do not validate this code.
- `harbor lint --extend-select ALL` flags `root-agent` (the image selects the desktop user) and `unpinned-image` (a VM ID is not an OCI digest).
- `python scripts/validate_adapter.py src/agents-last-exam`: 28 passed, 1 error, missing `parity_experiment.json`. The experiment plan, matched model runs, results upload and dataset PR are pending.
