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

[Recorded scores, screenshot hashes and individual case verdicts](reference-checks.json) cover one replay per website on each harness. The [leaderboard snapshot](https://huggingface.co/datasets/zai-org/Vision2Web-Leaderboard/tree/dd464e60b02f836e768fd9d21baa49c97a53edf6) supplies public submissions without certified scores.

| Candidate | Original | Harbor | Byte-identical PNG pairs | Validated GUI checks |
| --- | ---: | ---: | ---: | --- |
| RecipeCloud | 0.6125 | 0.6208 | 3/3 | None at L1 |
| Anomali | 0.8243 | 0.8023 | 3/6 | Both passed 5/5 |
| Film Movement | 0.6952 | 0.7328 | 6/7 | Both passed 18/20 |

All 25 scored verdicts agree, including two failed trailer checks on Film Movement. RecipeCloud received different visual scores on identical images. Its first native replay used the upstream deployment user. Later runs use UID 1000 on both sides. A blank page that deployed on Harbor scored zero on all three viewports. These results cover three of 193 tasks and do not estimate judge variance. All fixed candidates and negative controls are excluded from coding-agent parity.

To stage the three candidates, run the following commands in the adapter directory. For all 193 tasks, change both split arguments to `full` and use fresh paths on a case-sensitive volume. The fetcher verifies Git or LFS object IDs, omits prior grades and logs, and writes SHA-256 receipts. It selects Claude Code with Opus 5 for L1 and L2 and Codex with GPT-5.6-Sol for L3. The first Opus 5 L3 deployment lacked seed data. Downloading a site does not certify that it deploys or earns full reward.

```bash
uv run python tools/fetch_references.py --split references --output-dir "$CANDIDATES"
uv run vision2web --split references --dataset-dir "$DATA" --upstream-dir "$UPSTREAM" \
  --reference-dir "$CANDIDATES" --output-dir "$REFERENCE_TASKS" --memory-mb 3072
```

The original runner takes `--candidate-dir "$CANDIDATES" --split references`. For Harbor, use `harbor run -p "$REFERENCE_TASKS" -a oracle`. Both commands require the paid judge settings below. To check the archived replays offline, use `uv run python tools/reference_checks.py --evidence-dir "$REPLAY_ARCHIVE" --download-receipts "$CANDIDATES"`. The archive contains the generated reference tasks, raw native and Harbor job folders and an independent per-trial audit. Neither trial transcripts nor website source files are committed here.

## Model choices and recovery

| Role | [Paper](https://arxiv.org/html/2603.26648v1) | [Released configuration](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/vision2web/core/config.py) | Both local harnesses |
| --- | --- | --- | --- |
| GUI checks | GLM-4.6V | Claude Sonnet 4.5 | `claude-sonnet-4-6` |
| Visual scoring | Gemini 3 Pro Preview | Gemini 3 Pro Preview | `gemini-3.1-pro-preview` |

The gateway returned `model_not_found` for both released judge IDs on December 4. The replacements use the pinned prompts and scoring rules. This comparison measures agreement under the selected judges. It cannot establish equivalence to the paper's leaderboard.

The first Classic Clashes coding attempt on each side ended in a connection error after long image histories. Neither attempt produced an eligible score. The recovery starts both agents from clean workspaces on the same task. The CLI now uses `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=25` and `API_TIMEOUT_MS=720000` for generation only. It retains the 200,000-token window, 64,000-token output budget, high effort and upstream task deadline. Claude Code handles context compaction. The relay does not remove images or rewrite prompts. The coding ID is `deepseek-v4.1-flash`, which the gateway reported as `deepseek-v4-1-flash-261017` on both sides. Preserve the reported snapshot and check it before pooling results.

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

For a collection of single-task launches, keep each native `run.json` next to its corresponding `metrics/<level>/<name>/metrics.json`. A single launch of the entire split uses the root `run.json` instead. Keep each Harbor `<trial>/result.json` alongside `<trial>/verifier/metrics.json`. Never combine a partial launch and a full-split receipt. Store private credentials and unreleased traces outside shared evidence.

Before aggregating, inspect each agent's terminal event, transport and artifact transfer logs. A genuine website deployment failure contributes zero. A broken agent session, unavailable judge or lost artifact needs investigation. Do not count those as low performance. Keep failed-attempt receipts separate. The report pools prototypes and functional cases by level, averages the three level scores, and records the individual runs, sample SEM, per-task mean squared error and overlap of the two overall run ranges.
