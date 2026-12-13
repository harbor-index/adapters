# Vision2Web paired runs

## Scope

[All 193 projects](all-193.json) were generated and parsed as Harbor 0.28.0 tasks. We checked the visible inputs, the private workflows and prototypes, and the copied evaluator against their source hashes. These checks measure conversion coverage. They make no claim about oracle scores.

The generator checks a SHA-256 digest of each project's sorted JSON map from relative paths to file digests. Extract and generate on case-sensitive filesystems. The Home Instead project contains two different WebP files whose names differ only by case. Copying either tree onto a typical case-insensitive Mac volume can lose one.

Three different selections are available.

| Generator option | L1 / L2 / L3 | Purpose |
| --- | --- | --- |
| `--split references` | 1 / 1 / 1 | Replay public candidates with the oracle agent. This replaces the initial draft's three-site pilot selector. |
| `--split pilot` | 2 / 2 / 1 | Independent generation and grading on five of the selected projects to estimate costs. |
| `--split parity` | 10 / 6 / 3 | Three fresh, paired rounds of 19 projects each. Pilot runs are excluded. |

The [frozen selection](../src/vision2web/data/parity_subset.json) precedes model evaluation. L1 takes the ten lowest SHA-256 ranks across the level. L2 and L3 sort by number of scored cases, workflow count, prototype count and ID, then divide into three equal groups. Each group contributes its two lowest ranks for L2 and its lowest rank for L3. The rank hashes the UTF-8 string `vision2web-parity-v1|20261120|<level>/<task>`. The 19 projects contain 89 prototypes and 111 validated cases.

## Reference checks

[Recorded scores and screenshot hashes](reference-checks.json) cover two specific checks.

* On RecipeCloud, a public candidate scored 0.6125 in the original harness and 0.62083 in Harbor. The desktop, mobile and tablet PNGs matched byte for byte. The visual judge can return different scores on identical screenshots. The first original replay used the upstream deployment user. The matched runner now uses UID 1000 on both sides. A separate, successfully deployed blank HTML page scored zero on all three Harbor viewports.
* On Anomali, both GUI judges returned Pass for all five validated interactions in workflow 0. The initial 1920 by 8423 images differed at 314,203 of 16,172,160 pixels. This is a comparison of a single workflow. It does not certify the remaining pages or measure architecture effects.

The reference source is the [public leaderboard](https://huggingface.co/datasets/zai-org/Vision2Web-Leaderboard/tree/dd464e60b02f836e768fd9d21baa49c97a53edf6). These are generated submissions. Neither the public candidates nor this negative control are part of coding-agent parity.

## Running the comparison

Use the same Linux Docker image and host architecture for both harnesses. The local ARM64 runtime has Claude Code 2.1.221, Playwright CLI 0.1.24 and Python Playwright 1.65.2. Build once, verify those versions and record the actual image ID. Both jobs use two CPUs, 3072 MiB per container in the local pilot, a 600-second site readiness deadline and 36,000 seconds each for generation and grading. The 3072 MiB setting is a local pilot limit. Keep resource limits identical for a formal comparison.

Start in the adapter directory. Set `UPSTREAM` to the pinned upstream checkout and `DATA` to the extracted files. Use distinct Python environments because both packages import as `vision2web`. The original runner imports the upstream inference engine, evaluator and analyzer from the validated checkout. It configures the site user, readiness probes and resource limits at runtime. The Harbor verifier uses separate protected outputs and invokes the pinned GUI prompts, visual scorer and analyzer.

```bash
uv sync --frozen
uv tool install harbor==0.28.0
uv venv --python 3.12 /tmp/vision2web-native
uv pip install --python /tmp/vision2web-native/bin/python \
  'click>=8' pyyaml==6.0.3 openai==3.54.0 playwright==1.65.2 Pillow==12.3.0
IMAGE=vision2web-sandbox:d80a4a3-arm64-browser
docker build -t "$IMAGE" -f docker/Dockerfile docker
docker image inspect "$IMAGE" --format '{{.Id}} {{.Architecture}}'
docker run --rm "$IMAGE" sh -c 'claude --version && playwright-cli --version && playwright --version'
uv run vision2web --download --upstream-dir "$UPSTREAM" --dataset-dir "$DATA" \
  --split pilot --memory-mb 3072 --output-dir datasets/vision2web-parity
```

Inject the coding credential in `ANTHROPIC_AUTH_TOKEN`, the GUI credential in `VISION2WEB_FUNCTIONAL_API_KEY` and the visual credential in `VISION2WEB_VISUAL_API_KEY`. Set `ANTHROPIC_BASE_URL` and `VISION2WEB_FUNCTIONAL_BASE_URL` to the Anthropic-compatible gateway and `VISION2WEB_VISUAL_BASE_URL` to its OpenAI-compatible endpoint including `/v1`. The Docker containers must be able to reach the gateway. Keep credentials, raw transcripts and task assets private. Use scoped credentials for each process.

The following commands make paid requests. Start both jobs for each round together. Always use a fresh job name. For a task-by-task run, select one ID via `--task-id` in the original runner and point the Harbor config's `tasks` list to the corresponding single local task path in place of the `datasets` list.

```bash
export ANTHROPIC_MODEL=deepseek-v4.1-flash
export VISION2WEB_FUNCTIONAL_MODEL=claude-sonnet-4-6
export VISION2WEB_VISUAL_MODEL=gemini-3.1-pro-preview
export VISION2WEB_ENABLE_MODEL_GRADING=1
/tmp/vision2web-native/bin/python tools/run_original.py \
  --upstream-dir "$UPSTREAM" --dataset-dir "$DATA" --split pilot \
  --runtime-image "$IMAGE" --memory-mb 3072 --output-dir jobs/native-pilot &
native_pid=$!
harbor run -c run_vision2web_parity.yaml --jobs-dir jobs --job-name harbor-pilot
wait "$native_pid"
uv run python tools/parity_summary.py --split pilot \
  --original jobs/native-pilot --harbor jobs/harbor-pilot
```

For formal runs generate `--split parity` into an empty directory, point the YAML to that directory, and use `--split parity` on the native side. Supply one pair of paths per round, in order.

```bash
uv run python tools/parity_summary.py --split parity \
  --original jobs/native-1 --harbor jobs/harbor-1 \
  --original jobs/native-2 --harbor jobs/harbor-2 \
  --original jobs/native-3 --harbor jobs/harbor-3
```

Before aggregating, inspect each agent's terminal event, transport and artifact transfer logs. A genuine website deployment failure contributes zero. A broken agent session, unavailable judge or lost artifact needs investigation. Do not count those as low performance. Keep failed-attempt receipts separate. The report pools prototypes and functional cases by level, averages the three level scores, and records the individual runs, sample SEM, per-task mean squared error and overlap of the two overall run ranges.
