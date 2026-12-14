# Vision2Web paired runs

## Scope

[All 193 projects](all-193.json) were generated and parsed as Harbor 0.28.0 tasks. We checked the visible inputs, the private workflows and prototypes, and the copied evaluator against their source hashes. These checks measure conversion coverage. They make no claim about oracle scores.

The generator checks a SHA-256 digest of each project's sorted JSON map from relative paths to file digests. Extract and generate on case-sensitive filesystems. The Home Instead project contains two different WebP files whose names differ only by case. Copying either tree onto a typical case-insensitive Mac volume can lose one.

Three different selections are available.

| Generator option | L1 / L2 / L3 | Purpose |
| --- | --- | --- |
| `--split references` | 1 / 1 / 1 | Replay public candidates with the oracle agent. This replaces the initial draft's three-site pilot selector. |
| `--split pilot` | 2 / 2 / 1 | The first five pairs of round one. Inspect cost, transport and scoring before continuing. |
| `--split parity` | 5 / 4 / 1 | Complete round one with the remaining five pairs. Run all ten projects twice more on both sides. |

The original 19-project pool was frozen before evaluation. L1 supplied the ten lowest hash ranks. L2 and L3 were each sorted by scored case count, workflow count, prototype count and task ID, then divided into three equal groups. The two lowest ranks per group entered for L2, and the lowest entered for L3. The rank is the SHA-256 of the UTF-8 string `vision2web-parity-v1|20261120|<level>/<task>`.

During the incomplete five-project pilot, we reduced the [comparison to ten projects](../src/vision2web/data/parity_subset.json) to fit a USD 200 budget. Allocating ten places proportionally to the full benchmark's 100/66/27 projects by largest remainder gives 5/4/1. We retained all five pilot IDs. Within each level we filled the remaining places using the shortest public coding times among the original pool, breaking ties by task ID and preserving the original manifest order. This added USGS, BackupAssist and Makeshift at L1, and Caplugs and Forum Vectorworks at L2. Scenario is the sole L3 project. Each round covers 47 prototypes and 56 scored GUI cases.

The [timing inputs](parity-build-times.json) identify the pinned leaderboard submission and individual source hashes. Each duration measures generation with `deepseek-v4-flash-vision-exp` in Claude Code. Our parity runs use `deepseek-v4.1-flash` and also include grading. No local scores, live timings or deployment outcomes entered the task ranking. The additions favor shorter public builds, so these ten projects do not estimate runtime or quality for all 193. To reproduce the selection offline from the adapter directory, run:

```bash
python3 tools/select_parity.py | diff - src/vision2web/data/parity_subset.json
```

### Counting trials

Before the first paired coding score, we designated the five preselected pilot tasks as the start of round one. The three rounds together contain 30 pairs (60 independent coding trials). The five-task report is an interim view of round one and adds no observations to the final statistics. Each round uses exactly one original and one Harbor result for each of the same ten IDs.

Include all complete trials under the agreed configuration, including genuine deployment failures and low or zero scores. Keep incomplete runs and transport failures outside the score table and record why. A change affecting generation, execution or grading requires new trials for the affected comparison. Keep both sides on the same protocol. The fixed-candidate replays and blank-page control never enter these rounds.

## Reference checks

[Recorded scores, screenshot hashes and individual case verdicts](reference-checks.json) cover one replay per website on each harness. The [leaderboard snapshot](https://huggingface.co/datasets/zai-org/Vision2Web-Leaderboard/tree/dd464e60b02f836e768fd9d21baa49c97a53edf6) supplies public submissions without certified scores.

| Candidate | Original | Harbor | Byte-identical PNG pairs | Validated GUI checks |
| --- | ---: | ---: | ---: | --- |
| RecipeCloud | 0.6125 | 0.6208 | 3/3 | None at L1 |
| Anomali | 0.8243 | 0.8023 | 3/6 | Both passed 5/5 |
| Film Movement | 0.6952 | 0.7328 | 6/7 | Both passed 18/20 |

The two harnesses agreed on all 25 scored GUI verdicts. Each passed 23 and failed the same two trailer checks on Film Movement. A blank page that deployed on Harbor scored zero on all three viewports.

All 16 design images matched their pinned SHA-256 digests. Of the 12 pairs with identical screenshot bytes, 10 received different visual scores (2/3 on RecipeCloud, 3/3 on Anomali and 5/6 on Film Movement). For example, the same RecipeCloud tablet screenshot scored 0.65 and 0.70. We exclude the four pairs with different screenshots from this diagnostic. All 16 pairs contribute to the reference scores above.

RecipeCloud's first native replay used the upstream deployment user. Later runs use UID 1000 on both sides. One replay per harness on three of 193 projects cannot establish a tolerance for visual scoring or full oracle coverage. All fixed candidates and negative controls are excluded from coding-agent parity.

### Obtaining reference implementations

To stage the three candidates, run these commands in the adapter directory. For all 193 tasks, change both split arguments to `full` and use fresh paths on a case-sensitive volume. The fetcher verifies Git or LFS object IDs, omits prior grades and logs, and writes SHA-256 receipts. If you supply `--reference-dir`, every selected task must have a `start.sh`. When a download receipt is present, the generator checks the complete file list and hashes before replacing any task.

```bash
uv run python tools/fetch_references.py --split references --output-dir "$CANDIDATES"
uv run vision2web --split references --dataset-dir "$DATA" --upstream-dir "$UPSTREAM" \
  --reference-dir "$CANDIDATES" --output-dir "$REFERENCE_TASKS" --memory-mb 3072
```

The [packaging audit](all-193.json) covers 14,741 candidate files. Adding these files under `solution/reference` left the instructions, agent inputs, task settings and verifier byte-identical to the original export. The manifest digest covers the bytes of `candidate-sources.json`.

The [source selection](../tools/fetch_references.py) uses Opus 5 for 82 static pages and all 66 frontends. The first Opus 5 full-stack candidate lacked the seed data for Film Movement, so all 27 full-stack candidates use Codex with GPT-5.6-Sol. Eighteen static pages needed different submissions. Five startup scripts required missing files. The other thirteen linked images or fonts that were absent from both the task and submission. We chose complete submissions from the same snapshot based on available files, without consulting grades. No files were mixed across submissions.

All 100 static references started and produced desktop, tablet and mobile screenshots (300 PNGs). The generated verifier ran with `--capture-only`, one CPU and 1,536 MiB per site. Of these sites, 85 ran with networking disabled, including the 18 replacements. The other 15 ran with Docker bridge networking. We reused earlier captures only after checking that the reference files, task inputs, verifier and image matched. These checks establish startup and capture only. They do not measure visual quality, validate interactive workflows or award oracle credit.

The [audit](all-193.json) uses SHA-256 over compact, key-sorted UTF-8 JSON. For the 18 replacements the manifest maps task IDs to screenshot filenames and hashes. For all 100 sites each task ID maps to `submission`, `network`, `candidate_sha256` (the path-to-file-hash map digest), `capture_sha256` (the capture receipt digest), `verifier_sha256` and `screenshots` (the filename-to-hash map).

The original runner takes `--candidate-dir "$CANDIDATES" --split references`. For Harbor, use `harbor run -p "$REFERENCE_TASKS" -a oracle`. Both commands require the paid judge settings below. To check the archived replays offline, use `uv run python tools/reference_checks.py --evidence-dir "$REPLAY_ARCHIVE" --download-receipts "$CANDIDATES"`. The archive contains the generated reference tasks, raw native and Harbor job folders and an independent per-trial audit. Neither trial transcripts nor website source files are committed here.

## Model choices and recovery

| Role | [Paper](https://arxiv.org/html/2603.26648v1) | [Released configuration](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/vision2web/core/config.py) | Both local harnesses |
| --- | --- | --- | --- |
| GUI checks | GLM-4.6V | Claude Sonnet 4.5 | `claude-sonnet-4-6` |
| Visual scoring | Gemini 3 Pro Preview | Gemini 3 Pro Preview | `gemini-3.1-pro-preview` |

The gateway returned `model_not_found` for both released judge IDs on December 4. The replacements use the pinned prompts and scoring rules. This comparison measures agreement under the selected judges. It cannot establish equivalence to the paper's leaderboard.

The first Classic Clashes coding attempt on each side ended in a connection error after long image histories. Neither attempt produced an eligible score. We then tried `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=25` for generation in both harnesses. Four sessions across Foerster Group and VoucherCodes stopped with `rapid_refill_breaker`. The token-count endpoint also returned HTTP 503 on these runs. We cannot isolate the effect of either factor from these observations.

The current configuration removes that percentage override on both sides and keeps `API_TIMEOUT_MS=720000` for generation. It retains the upstream 200,000-token window, 64,000-token output budget, high effort and task deadline. The relay does not remove images or rewrite prompts. In the aligned pilot, both harnesses resolved `deepseek-v4.1-flash` to `deepseek-v4-1-flash-261017` on VoucherCodes, Blackbelt AC and Electric, and Scenario. The native Blackbelt and Scenario sessions both edited files after the first automatic compaction. These observations establish that generation resumed. Final rewards require separate verification. Keep the early-compaction trials separate.

### Docker resource limits

Both coding containers use two CPUs and 3,072 MiB of RAM. The native runner disables swap. Harbor inherits Docker's swap allowance, which was 3,072 MiB on the pilot host. We observed some swap use on the Harbor side. Record memory peaks, out-of-memory events and timeouts when investigating deployment or grading differences. Use elapsed times for scheduling only. The resource difference limits any comparison of raw speed.

### Pilot memory incident

On December 13, 2026, the Docker VM exhausted its shared memory while six trials were active. The kernel killed Chrome during Scenario's original GUI evaluation and a helper process during the Harbor build of VoucherCodes. We marked both attempts ineligible before either had a final score. The Scenario evaluator still returned a score, so a successful exit alone cannot establish a valid trial.

Retain each unaffected counterpart and all attempt costs. The VoucherCodes incident affected generation, so the affected side needs a fresh build. Scenario's original agent completed successfully before the incident. Its exported website matches a fingerprint recorded before the first score became available. We retained the observed score for inspection and put the proposed scoring recovery on hold. A valid zero or a score difference never triggers a replacement. Check Docker events and container memory counters before admitting scores. Limit concurrency according to available VM memory, host pressure and actual grading peaks.

### Auditing a native scoring recovery

The [upstream procedure](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/README.md#L156-L191) separates generation from evaluation. Our local reporting protocol allows a single, explicitly identified evaluation of a completed generation after a documented infrastructure incident. It requires independent review. Ordinary reference replays remain ineligible.

1. Record the affected scoring attempt before its final score is available. Preserve the generation receipt, successful agent transcript, exported website and prior evaluation record. Compare the full tree, including file modes and symbolic links. Exclude only the top-level `test_results`, `evaluation_result.json` and `.playwright-cli` from the submitted tree.
2. Before relaunch, bind the incident, immutable generation and reserved replacement label to `recovery/authorization.json`. Save its SHA-256. Run the same native command for that one project with `--candidate-dir` pointing to the retained submission and a new output directory. Capture the SHA-256 of the new evaluator's `run.json` before any judge requests. Verify that the evaluated tree matches the original export.
3. Keep the original generation's `run.json` and the fresh `metrics.json` unmodified beside the private `recovery/` records. The [evidence checks](../src/vision2web/evaluation_recovery.py) verify both UUIDs, task and round, workflow coverage, tree hashes, times and settings. Supply `--native-recovery-sha256 "$AUTH_SHA256:$EVAL_RUN_SHA256"` to the summary command only for cohorts containing this recovery. The report lists it under `generation.native_evaluation_recoveries`. Count the generation once. Never average the invalid and fresh scores.

### Auditing a Harbor verifier retry

On December 14, the Harbor agent completed Scenario. The visual judge rejected the first request for insufficient quota. The verifier recorded an infrastructure failure and no reward. We used a separate capture-only copy to check that Harbor could restore the website. All 7,242 files matched their original contents, including 21 package executable links that Harbor materialized as files. The site served a nonempty HTTP response. All eight designs need a GUI action before capture, so this check provides no screenshots or benchmark scores.

For a completed build with this failure, preserve the source trial directory and its entire exported website. Reserve a single new verifier trial before scoring. Use the same generated task, environment and two judges. Harbor 0.28 can run just the verifier with the original agent artifacts.

```bash
harbor trials regrade "$SOURCE_TRIAL" -p "$SAME_TASK" --env docker \
  --trial-name "$RESERVED_NAME" --trials-dir "$REGRADES" \
  --verifier-env VISION2WEB_FUNCTIONAL_MODEL=claude-sonnet-4-6 \
  --verifier-env VISION2WEB_VISUAL_MODEL=gemini-3.1-pro-preview
```

Keep this trial separate from the failed run. Discard partial verdicts from scoring, retain both attempts in the cost record and use the entire new evaluation. A completed low score or a deployment failure never qualifies. The summary rejects regrades by default.

To audit a recovery, retain the following evidence privately.

1. Record the task, round, both trial identities, original result and lock hashes, transcript hash, website fingerprint, judge IDs and incident hash in `authorization.json`. Pin its SHA-256 and the expected Harbor regrade `lock.json` SHA-256 before grading. The lock must match the source lock plus Harbor's local `source_trial` link.
2. Keep the regrade trial's `result.json`, `lock.json`, `task.toml`, agent transcript and verifier metrics together. Under `<trial>/grading-recovery/`, keep `authorization.json`, `incident.json`, `source-result.json`, `source-lock.json`, `source-failure.json`, `source-files.json` and `restored-files.json`. Use a separate analysis directory so the original files remain untouched.
3. Pass `--harbor-recovery-sha256 AUTH:REGRADE_LOCK` to the summary. The [validator](../src/vision2web/harbor_recovery.py) checks the failed verification, source UUID, build transcript, file hashes and renewed judge configuration. The [test fixture](../tests/test_parity_summary.py) shows the manifest format. Report the recovery alongside the result. Never count the verifier retry as an additional generation.

### Local request cap

An early local request cap interrupted the native VoucherCodes and Blackbelt builds before verification. Keep their logs and costs outside the score table. Replace only interrupted builds on their original task and round. The project budget guard applies to subsequent launches. The 36,000-second benchmark deadline is unchanged.

### First-request alignment

The upstream coding agent maps Haiku, Sonnet and Opus to the selected model. Harbor 0.28.0 also sets Fable and subagent aliases for custom endpoints. With the coding model assigned to Fable, Claude Code 2.1.221 changed its system instructions and Bash tool description. On Blackbelt AC and Electric and Scenario this added 706 bytes. The session directory path accounted for another seven bytes. Both live Harbor requests used 155 more input tokens than the corresponding original.

Before grading, we recorded both affected Harbor attempts as diagnostics and stopped them. We retained the two native runs and started one corrected Harbor attempt per project. The parity YAML sets `ANTHROPIC_DEFAULT_FABLE_MODEL` and `CLAUDE_CODE_SUBAGENT_MODEL` to empty strings. The formal comparison rejects Harbor receipts that omit these overrides.

We replayed the initial requests for both projects against a local stub. We removed the per-session `metadata` field and normalized Harbor's `/logs/agent/sessions` path to the native `/root/.claude` for comparison only. The resulting JSON hashes matched, including all 24 tool definitions. We also checked the real Harbor launcher against the stub. The live relay forwarded each request unchanged and retained size and usage counters. The remaining difference was seven bytes and one input token on each project. These checks concern the initial request only. Subsequent steps depend on each agent's own outputs.

## Running the comparison

Both entry points verify the selected projects against the same pinned file inventories, including the workflow, before launching an agent. The native evaluation wrapper starts the GUI judge and Playwright in `/logs/verifier/qa`, matching the separate Harbor verifier. This keeps project-local instructions in the submitted website out of the judge's working directory. It preserves the upstream prompt, absolute result paths and copy-back command. The earlier reference checks used the original native working directory, `/workspace`. Keep those receipts separate from runs with the new setting.

Use the same Linux Docker image and host architecture for both harnesses. The local ARM64 runtime has Claude Code 2.1.221, Playwright CLI 0.1.24 and Python Playwright 1.65.2. Build once, verify those versions and record the actual image ID. Both jobs use two CPUs, 3072 MiB per container, a 600-second site readiness deadline and 36,000 seconds each for generation and grading. Use the same limits for all three rounds.

Start in the adapter directory. Set `UPSTREAM` to the pinned upstream checkout and `DATA` to the extracted files. Use distinct Python environments because both packages import as `vision2web`. The original runner imports the upstream inference engine, evaluator and analyzer from the validated checkout. It configures the site user, readiness probes and resource limits at runtime. The Harbor verifier uses separate protected outputs and invokes the pinned GUI prompts, visual scorer and analyzer.

```bash
uv sync --frozen
uv venv --python 3.12 /tmp/vision2web-harbor
uv pip install --python /tmp/vision2web-harbor/bin/python harbor==0.28.0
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

The commands below make paid requests. Launch one pair per project. This example runs the first five pairs sequentially, with both sides of each pair running together. To overlap different pairs, use a separate pinned checkout per native worker and distinct task IDs because the upstream container names include the project name. All commands assume a fresh job directory.

```bash
set -euo pipefail
umask 077
export ANTHROPIC_MODEL=deepseek-v4.1-flash
export VISION2WEB_FUNCTIONAL_MODEL=claude-sonnet-4-6
export VISION2WEB_VISUAL_MODEL=gemini-3.1-pro-preview
export VISION2WEB_ENABLE_MODEL_GRADING=1
mkdir -p jobs/native-1/metrics jobs/harbor-1
uv run python - <<'PY' > jobs/pilot-tasks.txt
import json
from vision2web.adapter import slug
from vision2web.sources import PACKAGE_DIR
plan = json.loads((PACKAGE_DIR / "data/parity_subset.json").read_text())
rows = {row["id"]: row for row in plan["tasks"]}
for task_id in plan["pilot_ids"]:
    print(task_id, slug(rows[task_id]))
PY
while read -r id task; do
  native="jobs/native-$task"
  harbor_job="harbor-$task"
  config="jobs/$task.yaml"
  sed "s/^datasets:/tasks:/;s#datasets/vision2web-parity#$PWD/datasets/vision2web-parity/$task#" \
    run_vision2web_parity.yaml > "$config"
  /tmp/vision2web-native/bin/python tools/run_original.py \
    --upstream-dir "$UPSTREAM" --dataset-dir "$DATA" --split pilot --task-id "$id" \
    --runtime-image "$IMAGE" --memory-mb 3072 --output-dir "$native" &
  native_pid=$!
  /tmp/vision2web-harbor/bin/harbor run -c "$config" --jobs-dir jobs --job-name "$harbor_job" --yes </dev/null
  wait "$native_pid"
  dest="jobs/native-1/metrics/$id"
  mkdir -p "$dest"
  cp "$native/run.json" "$native/metrics/$id/metrics.json" "$dest/"
  for result in jobs/"$harbor_job"/*/result.json; do
    trial=$(dirname "$result")
    out="jobs/harbor-1/$(basename "$trial")"
    mkdir "$out"
    mkdir "$out/verifier" "$out/agent"
    /tmp/vision2web-harbor/bin/python - "$trial" "datasets/vision2web-parity/$task" <<'PY'
import json, sys
from pathlib import Path
from harbor.models.job.lock import Packager
trial, task = map(Path, sys.argv[1:])
lock = json.loads((trial / "lock.json").read_text())["task"]
digest, _ = Packager.compute_content_hash(task)
if lock["name"] != task.name or lock["digest"] != "sha256:" + digest:
    raise SystemExit("The generated task differs from the trial lock")
PY
    cp "datasets/vision2web-parity/$task/task.toml" "$out/"
    cp "$result" "$out/"
    cp "$trial/agent/claude-code.txt" "$out/agent/"
    if test -f "$trial/exception.txt"; then cp "$trial/exception.txt" "$out/"; fi
    cp "$trial/verifier/metrics.json" "$out/verifier/"
  done
done < jobs/pilot-tasks.txt
uv run python tools/parity_summary.py --split pilot \
  --original jobs/native-1 --harbor jobs/harbor-1
```

Follow the [required order](https://github.com/harbor-index/adapters/blob/14a4abbc33abcbb2eb39609e03a99eeff6565a9c/docs/adapters.mdx#L391-L408). After checking the five pilot pairs, generate `--split parity` in a fresh directory. Update the task path in the example and use `--split parity` on the native side. For round one, select only `[key for key in rows if key not in plan["pilot_ids"]]` and add these five results to the pilot results on each side.

Complete round one on both sides before expanding to rounds two and three. Select all ten IDs in `rows` for each of those rounds. Different projects may run concurrently. Finish both sides of a project before starting its next round. Give each job and configuration a fresh name and collect the results under `jobs/native-2`, `jobs/harbor-2`, `jobs/native-3` and `jobs/harbor-3`. Supply the three pairs of paths in round order.

```bash
uv run python tools/parity_summary.py --split parity \
  --original jobs/native-1 --harbor jobs/harbor-1 \
  --original jobs/native-2 --harbor jobs/harbor-2 \
  --original jobs/native-3 --harbor jobs/harbor-3
```

For a collection of single-task launches, keep each native `run.json` next to its corresponding `metrics/<level>/<name>/metrics.json`. A single launch of the entire split uses the root `run.json` instead. Keep each Harbor `<trial>/result.json` alongside `<trial>/task.toml` and `<trial>/verifier/metrics.json`. The example checks the complete generated task against the launch digest before copying the configuration. The summary checks inherited resources, overrides, time limits and multipliers for both phases. Never combine a partial launch and a full-split receipt. Keep the entire jobs directory private.

Each new native launch records a run UUID in its receipt and in each task's metrics. Formal aggregation requires those IDs to match, rejects reused runs or Harbor trial IDs across rounds, and checks that the native image digest stays fixed. Pilot reporting lists tasks from older receipts without IDs separately. The first two native launches predate this field. For those single-task pilot jobs we recorded the actual Claude Code session UUID from each running container before either trial had a score. The first round can use a separate `native-session.json` beside the unchanged per-task `run.json` and `metrics.json`. Its five fields are `source` (set to `claude-code`), `task_id`, `session_id` (the observed UUIDv4), `run_sha256` and `metrics_sha256` (lowercase hexadecimal SHA-256 of each original file's bytes). These hashes bind the files to the observation. They cannot independently verify who recorded the ID. The report lists the affected tasks. Later rounds require fresh run IDs.

Before aggregating, inspect each agent's terminal event, transport and artifact transfer logs. A genuine website deployment failure contributes zero. A broken agent session, unavailable judge or lost artifact needs investigation. Do not count those as low performance. Keep failed-attempt receipts separate. The report pools prototypes and functional cases by level, averages the three level scores, and records the individual runs, sample SEM, per-task mean squared error and overlap of the two overall run ranges.

### Interpreting early stops

If Claude Code reports `rapid_refill_breaker`, inspect the completed model requests and the exported workspace. A confirmed stop can leave a deployable site. The native runner sends that site through the same evaluator as other submissions. A confirmed export without `start.sh` receives the upstream deployment-failure score. A missing export or an unavailable judge remains an error. Preserve the original private agent log and the Harbor exception and reward policy with the trial.

At the 36,000-second generation deadline, keep the exported site and do not restart the agent. The [native engine](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/vision2web/inference/engine.py#L214-L236) stops after the timed-out attempt. Its [evaluator](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/vision2web/evaluation/engine.py#L48-L97) discovers exported sites by their files. Harbor 0.28.0 also permits grading after an `AgentTimeoutError`. Record `agent_timeout` separately, verify the elapsed time, and require the same deployment and grading evidence as for other submissions. A transport error or verifier timeout never establishes a coding deadline.

Read `grading_coverage` alongside the scores. For each level it counts how many paired trials reached grading in both harnesses, one side only or neither side, and how many involved an early agent stop. All valid zeros remain in MSE and `overall.ranges_overlap`. As a local reporting precaution, `formal_range_match` stays null until all three rounds are complete and each level has at least one pair graded on both sides without an early stop. That minimum alone cannot establish parity. The diagnostic breakdown of MSE uses the same full task denominator for both groups.
