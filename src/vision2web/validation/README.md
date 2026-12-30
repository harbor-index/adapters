# Vision2Web validation

After [replacing incompatible submissions](paired-runs.md#obtaining-reference-implementations), all [193 selected reference sites](all-193.json) started in the separate Harbor verifier on ARM64. It captured 397 initial screenshots (300 L1, 69 L2 and 28 L3) without calling a model or assigning a reward.

This page covers generation and capture. See [reference selection](paired-runs.md#obtaining-reference-implementations) for substitutions, [paired replays](paired-runs.md#reference-checks) for judge variability and [the ten-site comparison](haiku-parity.md) for coding results.

## Generation and local controls

`uv run pytest -q` runs catalog, selection, path-safety, score aggregation and API opt-in controls.
Set `VISION2WEB_TEST_UPSTREAM` and `VISION2WEB_TEST_DATA` to enable the real-input tests. These cover prompt bytes, hidden workflows, stable names, repeat generation, resource limits, input hashes and upstream source hashes.

In [the scoring test](../tests/test_adapter.py), the pinned analyzer reads a temporary fixture for every project. Each fixture supplies one visual component of 0.2 and, where applicable, one passing GUI case. All other items must stay in the denominator at zero. A failed deployment must retain the same items at zero even if score files are present. This checks the scoring rules across the catalog without generating submissions or calling judges.

See the [source pins](../src/vision2web/pins.py) and [task manifests](../src/vision2web/data/).

## Reference sites in the initial pilot

Of the [four submissions tested](pilot.json), three started successfully and served 16 page and viewport captures. The first Film Movement submission lacked `src/data` and failed to seed its database. The alternate submission started successfully.

RecipeCloud added a CAPTCHA and cookie controls absent from the design. Anomali hid 14 blocks until the user scrolled. These direct page checks did not exercise the L2 and L3 workflows.

## Generated-task capture check

The [generated verifiers](generated-captures.json) run sites as UID 1000 without judge credentials. If the first screenshot requires an interaction, capture-only mode checks startup alone. A successful check records `benchmark_reward: null` and zero model calls.

From `src/vision2web`, [prepare the three references](../README.md#usage-create-task-directories) and [build the shared image](../README.md#run-evaluation--harness). Capture one project per level.

```bash
uv run python tools/capture.py datasets/vision2web/vision2web-webpage-recipecloud \
  --network none --output-dir jobs/capture-l1
uv run python tools/capture.py datasets/vision2web/vision2web-frontend-anomali \
  --output-dir jobs/capture-l2
uv run python tools/capture.py datasets/vision2web/vision2web-website-filmmovement \
  --output-dir jobs/capture-l3
```

Use a fresh output directory for each capture. The helper checks the task ID, checkpoint list and PNGs. To match the full-set startup checks, pass `--cpus 1 --memory-mb 1536`. Sites that install dependencies need the default bridge network.

To recheck saved results without Docker, add `--check-only` to the same command. A single-color image triggers a warning. Check for a browser error as in the [AFL example](paired-runs.md#obtaining-reference-implementations).
