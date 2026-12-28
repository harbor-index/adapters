# Local validation of the Vision2Web draft

This page records the original capture-only checks. See [paired runs](paired-runs.md) for the later model-graded reference replays and the coding pilot protocol.
The receipts are compact summaries; generated data, public website code and screenshots are not committed here.

The pilot below covers one site per level. We subsequently [checked all 193 reference sites](all-193.json) using the generated verifier in capture-only mode on ARM64. All started successfully. L1, L2 and L3 produced 300, 69 and 28 initial screenshots respectively. These checks made no model calls. See [reference selection and limits](paired-runs.md#obtaining-reference-implementations) for deployment issues, substitutions and the distinction between startup and grading.

## Generation and local controls

`uv run pytest -q` runs catalog, selection, path-safety, score aggregation and API opt-in controls.
Set `VISION2WEB_TEST_UPSTREAM` and `VISION2WEB_TEST_DATA` to enable the real-input tests. These cover prompt bytes, hidden workflows, stable names, repeat generation, resource limits, input hashes and upstream source hashes.

In [the scoring test](../tests/test_adapter.py), the pinned analyzer reads a temporary fixture for every project. Each fixture supplies one visual component of 0.2 and, where applicable, one passing GUI case. All other items must stay in the denominator at zero. A failed deployment must retain the same items at zero even if score files are present. This checks the scoring rules across the catalog without generating submissions or calling judges.

The task data and source pins are in `src/vision2web/pins.py` and `data/`.

## Original public-candidate deployment pilot

See [pilot.json](pilot.json). Three tasks were attempted using four public implementations:
the Claude Film Movement submission lacks `src/data` and fails database seeding;
the alternative Codex submission deployed. The three successful sites returned HTTP 200 over 16 direct page/viewport captures.

These direct page checks did not execute the L2/L3 GUI-agent workflow.
RecipeCloud adds CAPTCHA/cookie UI absent from the prototype. Anomali initially hides 14 reveal blocks until scrolling. No numerical visual quality score is assigned.

## Generated-task capture check

See [generated-captures.json](generated-captures.json).
The generated verifier images deploy each reference as UID 1000 without judge credentials.
The capture-only entrypoint checks L1's three viewports and the initial L2/L3 checkpoints.
Some projects require an interaction before the first screenshot. For these projects the check establishes startup only. Every successful diagnostic reports `benchmark_reward: null` and zero model calls.

Reproduction from `src/vision2web/`:

```bash
uv run vision2web --download --output-dir /tmp/v2w-all
uv run python tools/fetch_references.py --output-dir /tmp/v2w-references
uv run vision2web --split references --reference-dir /tmp/v2w-references --output-dir /tmp/v2w-pilot
uv run python tools/capture.py /tmp/v2w-pilot/vision2web-webpage-recipecloud --output-dir /tmp/v2w-capture-l1
uv run python tools/capture.py /tmp/v2w-pilot/vision2web-frontend-anomali --output-dir /tmp/v2w-capture-l2
uv run python tools/capture.py /tmp/v2w-pilot/vision2web-website-filmmovement --output-dir /tmp/v2w-capture-l3
```

Build the runtime as documented in the main README first. The download step is the complete approximately 4.11 GB archive transfer; existing extracted inputs can be supplied with `--dataset-dir` instead.
The reference fetcher uses the fixed leaderboard revision and does not infer oracle quality.

Use a new or empty output directory for each capture. The helper checks the task ID, initial checkpoint list and PNGs before reporting success. To use the resource limits from the full-set startup checks, pass `--cpus 1 --memory-mb 1536`. Sites that install dependencies need `--network bridge` (the default). For a self-contained site such as USGS, generate the `parity` or `full` split with reference files and run

```bash
uv run python tools/capture.py /tmp/v2w-with-references/vision2web-webpage-usgs \
  --network none --cpus 1 --memory-mb 1536 --output-dir /tmp/v2w-usgs
```

To recheck saved results without Docker, add `--check-only` to the same command. The tool reads the receipt and PNGs without modifying them. A single-color image triggers a warning on stderr. Check the browser console for a rendering error, as in the [AFL example](paired-runs.md#obtaining-reference-implementations). This diagnostic never assigns a score.
