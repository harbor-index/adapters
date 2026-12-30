# Vision2Web paired runs

## Scope

[All 193 projects](all-193.json) were generated and parsed as Harbor 0.28.0 tasks. We checked the visible inputs, the private workflows and prototypes, and the copied evaluator against their source hashes. These checks measure conversion coverage. They make no claim about oracle scores.

The generator checks a SHA-256 digest of each project's sorted JSON map from relative paths to file digests. Extract and generate on case-sensitive filesystems. The Home Instead project contains two different WebP files whose names differ only by case. Copying either tree onto a typical case-insensitive Mac volume can lose one.

### Framework compatibility

We kept Harbor 0.28.0 for the live experiment. In an isolated [Harbor 0.31.0](https://github.com/harbor-framework/harbor/releases/tag/v0.31.0) environment, we regenerated all 193 tasks and parsed them with `Task`. The relative paths, file hashes and executable bits matched the 0.28.0 audit across 41,007 files. Each task used a separate verifier. All ten live task digests matched the regenerated exports. Harbor 0.31.0 accepted the ten single-task job configurations through `JobConfig`. This compatibility check had no model calls or live trials on 0.31.0.

### Workflow checks

We compared the commands each harness prepared, stopping before model execution. After accounting for the result directory and prompt transport, all 615 GUI prompts matched. Of 304 screenshot-only commands, 303 matched. The remaining command in `frontend/fsb` uses a filename with a space. The upstream shell splits the argument. Harbor quotes it and saved `Climate-related Risks_actual.png` in a fresh offline capture.

The 919 requested screenshots correspond to 918 supplied designs. Workflow 6 in `frontend/1daycloud` opens Company but ships no `company.jpg`. In an offline browser check, the reference site opened `/company`. Given the screenshot, the [upstream scorer](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/vision2web/evaluation/visual_scorer.py#L190-L208) skipped the comparison. The [analyzer](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/vision2web/analyze/analyzer.py#L126-L145) counted six designs. Harbor preserves the Company action and screenshot request. This action has an empty `validations` list. The [upstream function scorer](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/vision2web/analyze/analyzer.py#L183-L192) excludes it from the 6 scored cases. A missing image at this checkpoint is recorded but leaves both denominators unchanged. The original parity tool is limited to the comparison and reference projects, which exclude `1daycloud`.

The [initial audit](all-193.json) records the verifier at `774d93b`. After revising deployment and scoring, we regenerated all 193 projects. Only the copies of `tests/verify.py` changed among 41,007 files. We repeated the full capture-only pass with the verifier used for the comparison. All 193 sites started again. Each pass produced 397 initial PNGs and no model grades.

After the ten-site comparison, we changed how both runners handle individual GUI verdicts. We regenerated and parsed all 193 tasks with references before and after the change. Only `tests/metrics.py` and `tests/verify.py` differed per task. An offline replay of the 60 recorded runs with the pinned analyzer reproduced every score. The 56 graded runs had one missing verdict, already counted as blocked, and no malformed or nonstandard verdicts. The other four sites failed to start. No models were called for this check.

### Sample

The ten-project selection predates the Haiku comparison. Five projects ran first. We retained their three paired rounds, then added the remaining five under the same settings. All ten projects contribute to each pooled round. The sample, revised models and phased schedule are subject to maintainer review.

| Selector | L1 / L2 / L3 | Purpose |
| --- | --- | --- |
| `--split references` | 1 / 1 / 1 | Replay fixed public implementations with the oracle agent. |
| `--split pilot` | 2 / 2 / 1 | Reproduce the five-project pilot separately. |
| `--split parity` or `--split historical-10` | 5 / 4 / 1 | Compare all ten projects across both harnesses. |

The generator, reference fetcher, native launcher and summary tool use the same IDs. The reporting release at `b6125d1` used `parity` as an alias for the five-project pilot. The frozen experiment snapshot and this release use it for ten. Run `uv run vision2web --list --split parity` before spending credits. The summary labels the ten-project set `parity` and the five-project set `pilot`.

The original 19-project pool was frozen before evaluation. L1 supplied the ten lowest hash ranks. L2 and L3 were each sorted by scored case count, workflow count, prototype count and task ID, then divided into three equal groups. The two lowest ranks per group entered for L2, and the lowest entered for L3. The rank is the SHA-256 of the UTF-8 string `vision2web-parity-v1|20261120|<level>/<task>`.

During the incomplete five-project pilot, we reduced the [comparison to ten projects](../src/vision2web/data/parity_subset.json) to fit a USD 200 budget. Allocating ten places proportionally to the full benchmark's 100/66/27 projects by largest remainder gives 5/4/1. We retained all five pilot IDs. Within each level we filled the remaining places using the shortest public coding times among the original pool, breaking ties by task ID and preserving the original manifest order. This added USGS, BackupAssist and MakeShift at L1, and Caplugs and Forum Vectorworks at L2. Scenario is the sole L3 project. Each round covers 47 prototypes and 56 scored GUI cases.

The [timing inputs](parity-build-times.json) identify the pinned leaderboard submission and individual source hashes. Each duration measures generation with `deepseek-v4-flash-vision-exp` in Claude Code. Our earlier attempts used `deepseek-v4.1-flash` and also include grading. No local scores, live timings or deployment outcomes entered the task ranking. The additions favor shorter public builds, so these ten projects do not estimate runtime or quality for all 193. To reproduce the selection offline from the adapter directory, run:

```bash
python3 tools/select_parity.py | diff - src/vision2web/data/parity_subset.json
```

### Counting trials

The first batch covers Classic Clashes, VoucherCodes, Foerster Group, Blackbelt AC and Electric, and Scenario. The second covers the five additions above. Each project has a fresh generation on both sides in every round. Pair round one with round one across batches, and likewise for rounds two and three. Pool the raw prototype and functional-case scores by level before computing Overall. Averaging the two batch scores would give the wrong weights and leave L3 undefined in the second batch. Do not replace a project, generation or model after seeing the scores.

Include all complete trials under the recorded configuration, including genuine deployment failures and low or zero scores. Keep incomplete runs and transport failures outside the score table and record why. A change affecting generation, execution or grading requires new trials for the affected comparison. Keep both sides on the same protocol. The fixed-candidate replays and blank-page control never enter these rounds.

## Reference checks

The historical Sonnet 4.6 controls below and the newer Haiku 5.5 controls used separate executions. On Haiku, the three original and Harbor reference scores were 0.5986 and 0.6121 for RecipeCloud, 0.8071 and 0.8157 for Anomali, and 0.6946 and 0.7316 for Film Movement. The GUI agents agreed on 24 of 25 checks. In Film Movement workflow 2, case 4, one agent stayed in the trailer tab while the other closed the overlay and opened a photo. Of 12 byte-identical image pairs, 11 received different visual scores. The Haiku controls predate a change to the website user's npm prefix. They are separate calibration runs.

### Earlier controls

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

The [packaging audit](all-193.json) covers 15,215 files from 193 public submissions. Adding a reference under `solution/reference` left the instructions, agent inputs, task settings and verifier byte-identical to the coding export.

| Level | Started | Initial PNGs | Alternate submissions |
| --- | ---: | ---: | ---: |
| L1 | 100/100 | 300 | 18 |
| L2 | 66/66 | 69 | 9 |
| L3 | 27/27 | 28 | 17 |

We ran the generated verifier with `--capture-only` on ARM64 Docker, with one CPU and 1,536 MiB per site. We disabled networking for 85 sites and used Docker bridge networking for 108. UK IXL and Scenario require an interaction before their first screenshot. The ten-project comparison subset accounts for 19 of the 397 initial captures. These checks use no models and award no reward. None of the final screenshots was a single color, and no two projects shared an identical PNG. These checks do not exercise the GUI workflows or establish a full oracle score.

Both passes used UID 1000 and the same submissions, network settings and checkpoint names. The current verifier adds a user-local npm prefix. Across the two passes, 327 of 397 PNG pairs were byte-identical. The other 70 pairs spanned 49 sites. A different file hash alone cannot establish a visible regression. Neither pass isolates the effect of the verifier change.

We also tested the launch user that upstream uses. We ran the same reference packages in fresh, disposable Docker containers with the current verifier, the same image, resources and per-site network settings. All 193 sites also started as UID 0 inside the container. Of 397 initial captures, 321 matched the UID 1000 pass byte for byte. The launcher changes the home directory and npm environment as well. Dynamic pages and timing can also affect PNG bytes. These unscored checks cover the selected public implementations. Independent agent outputs can still fail under one user, as the [deployment diagnostic](#deployment-diagnostic) shows.

The [fetcher](../tools/fetch_references.py) pins one complete submission per site. We started with Opus 5 for L1 and L2 and Codex with GPT-5.6-Sol for L3 because the Opus 5 Film Movement submission lacked seed data. We replaced references only for missing files, deployment issues or a confirmed client crash. We never used grades or combined submissions. Coding runs use independent agent outputs.

- **L1.** Five scripts required missing files. Thirteen other sites referenced absent images or fonts.
- **L2.** About GitLab bundled x86-64 dependencies. CaseFox tried to install a system package without the required permissions. Caplugs and CPR exited when their port checks found no listener. Community HPE and FSB referenced missing images. Gourmania and TeacherServer required missing lockfiles for dependency checks. AFL returned HTML but crashed in its carousel. Three captures were a single color and two independent browser checks found an empty React root. The replacement rendered 38 links and loaded all 54 page images.
- **L3.** Seventeen startup scripts required `npm ci` without a published lockfile. We confirmed the prerequisite in isolated offline checks and used complete Opus 4.8 submissions for these sites.

For L2 and L3 we considered Codex with GPT-5.6-Sol, Claude Code with Opus 4.8, then Claude Code with GLM-5.3-Flash, skipping the original submission and incompatible releases. Reused captures had to match the reference, inputs, verifier and image.

The audit hashes compact, key-sorted UTF-8 JSON. The submission map links each task ID to a public submission. Each startup receipt records its submission, network, candidate file-map digest, capture digest, verifier digest and screenshot hashes. The two older L1 checks overlap the 193-site audit. The download manifest hash covers the bytes of `candidate-sources.json`.

The original runner takes `--candidate-dir "$CANDIDATES" --split references`. For Harbor, use `harbor run -p "$REFERENCE_TASKS" -a oracle`. Both commands require the paid judge settings below. To check the archived replays offline, use `uv run python tools/reference_checks.py --evidence-dir "$REPLAY_ARCHIVE" --download-receipts "$CANDIDATES"`. The archive contains the generated reference tasks, raw native and Harbor job folders and an independent per-trial audit. Neither trial transcripts nor website source files are committed here.

## Model choices and recovery

| Role | [Paper](https://arxiv.org/html/2603.26648v1) | [Released configuration](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/vision2web/core/config.py) | Both local harnesses |
| --- | --- | --- | --- |
| GUI checks | GLM-4.6V | Claude Sonnet 4.5 | `claude-haiku-5-5` in the coding comparison, `claude-sonnet-4-6` in the earlier controls |
| Visual scoring | Gemini 3 Pro Preview | Gemini 3 Pro Preview | `gemini-3.1-pro-preview` |

The gateway returned `model_not_found` for both released judge IDs on December 4. The replacements use the pinned prompts and scoring rules. This comparison measures agreement under the selected judges. It cannot establish equivalence to the paper's leaderboard.

### Previous DeepSeek experiments

The first Classic Clashes coding attempt on each side ended in a connection error after long image histories. Neither attempt produced an eligible score. We then tried `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=25` for generation in both harnesses. Four sessions across Foerster Group and VoucherCodes stopped with `rapid_refill_breaker`. The token-count endpoint also returned HTTP 503 on these runs. We cannot isolate the effect of either factor from these observations.

The subsequent DeepSeek configuration removed that percentage override on both sides and keeps `API_TIMEOUT_MS=720000` for generation. It retains the upstream 200,000-token window, 64,000-token output budget, high effort and task deadline. The relay does not remove images or rewrite prompts. Both harnesses initially resolved `deepseek-v4.1-flash` to `deepseek-v4-1-flash-261017`. The native Blackbelt and Scenario sessions both edited files after the first automatic compaction. Final rewards require separate verification. Keep the early-compaction trials separate.

### VoucherCodes model versions

Both builders requested `deepseek-v4.1-flash`. Each session received two model versions. The table counts completed streams, including automatic context summaries. The UTC windows extend from the first matched request to the final reply.

| Harness | UTC window (2026) | `deepseek-v4-1-flash-261017` | `deepseek-v4-1-flash-260910` | Automatic summaries |
|---|---|---:|---:|---:|
| Original | Dec 14 16:09:45 to Dec 15 01:50:14 | 1,109 | 2 | 5 |
| Harbor | Dec 14 16:09:48 to Dec 15 01:36:01 | 791 | 1 | 4 |

All three replies from `260910` appear in the coding conversations. Both sessions ended normally. We retained both websites and their costs and held the pair out of the fixed-version comparison pending review.

We also started each submission separately under both launch procedures. For a given submission the desktop, tablet and mobile screenshots were byte-identical across harnesses. This test checked capture consistency only. VoucherCodes has no functional cases and its visual scores are pending.

### Docker resource limits

The [contribution page](https://www.harbor-index.org/contribute) describes the team’s Daytona environment and recommends DeepSeek 4.1 Flash. These measurements used local ARM64 Docker on both sides, the 2077ai gateway and Haiku. They do not establish results on Daytona. The revised scope, environment and models need maintainer confirmation.

Both coding containers use two CPUs and 3,072 MiB of RAM. The native runner disables swap. Harbor inherits Docker's swap allowance, which was 3,072 MiB on the pilot host. We observed some swap use on the Harbor side. Record memory peaks, out-of-memory events and timeouts when investigating deployment or grading differences. Use elapsed times for scheduling only. The resource difference limits any comparison of raw speed.

### Pilot memory incident

On December 13, 2026, the Docker VM exhausted its shared memory while six trials were active. The kernel killed Chrome during Scenario's original GUI evaluation and a helper process during the Harbor build of VoucherCodes. We marked both attempts ineligible before either had a final score. The Scenario evaluator still returned a score, so a successful exit alone cannot establish a valid trial.

Scenario's recorded visual mean was 0.4229. Of 24 scored GUI cases, 17 passed, three failed and four were blocked. The Chrome event fell between the setup receipt and the result for the “Use as Reference” action. That result reported an empty browser page. We cannot infer what would have happened in an uninterrupted browser. The observed reward of 0.565625 remains outside the comparison.

Retain each unaffected counterpart and all attempt costs. The VoucherCodes incident affected generation, so the affected side needs a fresh build. Scenario's original agent completed successfully before the incident. Its exported website matches a fingerprint recorded before the first score became available. We retained the observed score for inspection and put the proposed scoring recovery on hold. A valid zero or a score difference never triggers a replacement. Check Docker events and container memory counters before admitting scores. Limit concurrency according to available VM memory, host pressure and actual grading peaks.

### Auditing a native scoring recovery

The [upstream procedure](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/README.md#L156-L191) separates generation from evaluation. Our local reporting protocol allows a single, explicitly identified evaluation of a completed generation after a documented infrastructure incident. It requires independent review. Ordinary reference replays remain ineligible.

1. Record the affected scoring attempt before its final score is available. Preserve the generation receipt, successful agent transcript, exported website and prior evaluation record. Compare the full tree, including file modes and symbolic links. Exclude only the top-level `test_results`, `evaluation_result.json` and `.playwright-cli` from the submitted tree.
2. Before relaunch, bind the incident, immutable generation and reserved replacement label to `recovery/authorization.json`. Save its SHA-256. Run the same native command for that one project with `--candidate-dir` pointing to the retained submission and a new output directory. Capture the SHA-256 of the new evaluator's `run.json` before any judge requests. Verify that the evaluated tree matches the original export.
3. Keep the original generation's `run.json` and the fresh `metrics.json` unmodified beside the private `recovery/` records. The [evidence checks](../src/vision2web/evaluation_recovery.py) verify both UUIDs, task and round, workflow coverage, tree hashes, times and settings. Supply `--native-recovery-sha256 "$AUTH_SHA256:$EVAL_RUN_SHA256"` to the summary command only for cohorts containing this recovery. The report lists it under `generation.native_evaluation_recoveries`. Count the generation once. Never average the invalid and fresh scores.

#### When Docker has not released the generation container name

The pinned original harness assigns the same name to the generation and evaluation containers. Docker can still be removing the old container when the evaluator tries to create its replacement. Wait for Docker to release that exact name before evaluation. Do not remove another process's container.

The special recovery record `container_creation_failure` requires a successful single generation, a failed native container creation, zero prior judge requests, no metrics, a separate failure receipt, and Docker timestamps that place the failed creation between the old container's exit and removal. Record the incident after the failed evaluation finishes. Reserve one fresh evaluation and pin the full submission tree and both receipts before any grading call. The paired summary counts the generation once. A failed website launch after the container starts is a deployment outcome, ineligible for this recovery.

### Auditing a Harbor verifier retry

On December 14, the Harbor agent completed Scenario. The visual judge rejected the first request for insufficient quota. The verifier recorded an infrastructure failure and no reward. We used a separate capture-only copy to check that Harbor could restore the website. All 7,242 files matched their original contents, including 21 package executable links that Harbor materialized as files. The site served a nonempty HTTP response. All eight designs need a GUI action before capture, so this check provides no screenshots or benchmark scores.

For a completed build with this failure, preserve the source trial directory and its entire exported website. Reserve a single new verifier trial before scoring. Use the same generated task, environment and two judges. Harbor 0.28 can run just the verifier with the original agent artifacts.

```bash
harbor trials regrade "$SOURCE_TRIAL" -p "$SAME_TASK" --env docker \
  --trial-name "$RESERVED_NAME" --trials-dir "$REGRADES" \
  --verifier-env VISION2WEB_FUNCTIONAL_MODEL=claude-haiku-5-5 \
  --verifier-env VISION2WEB_VISUAL_MODEL=gemini-3.1-pro-preview
```

Keep this trial separate from the failed run. Discard partial verdicts from scoring, retain both attempts in the cost record and use the entire new evaluation. A completed low score or a deployment failure never qualifies. The summary rejects regrades by default.

To audit a recovery, retain the following evidence privately.

1. Record the task, round, both trial identities, original result and lock hashes, transcript hash, website fingerprint, judge IDs and incident hash in `authorization.json`. Pin its SHA-256 and the expected Harbor regrade `lock.json` SHA-256 before grading. The lock must match the source lock plus Harbor's local `source_trial` link.
2. Keep the regrade trial's `result.json`, `lock.json`, `task.toml`, agent transcript and verifier metrics together. Under `<trial>/grading-recovery/`, keep `authorization.json`, `incident.json`, `source-result.json`, `source-lock.json`, `source-failure.json`, `source-files.json` and `restored-files.json`. Use a separate analysis directory so the original files remain untouched.
3. Pass `--harbor-recovery-sha256 AUTH:REGRADE_LOCK` to the summary. The [validator](../src/vision2web/harbor_recovery.py) checks the failed verification, source UUID, build transcript, file hashes and renewed judge configuration. The [test fixture](../tests/test_parity_summary.py) shows the manifest format. Report the recovery alongside the result. Never count the verifier retry as an additional generation.

### Historical DeepSeek request cap

An early local request cap interrupted the native VoucherCodes and Blackbelt builds before verification. Their logs and charges remain outside the current comparison. The earlier runs used a 36,000-second phase budget. The Haiku pilot used 86,400 seconds on each side.

### Interrupted builds and valid zeros

The earlier DeepSeek five-project pilot under the restored context settings produced four sites that started, five interrupted builds and one valid deployment failure. No project in this earlier cohort had two eligible scores at that checkpoint.

| Project | Original | Harbor | Historical decision for DeepSeek |
| --- | --- | --- | --- |
| Classic Clashes | API error after 25 replies | API error after 17 replies | Retry both builds. |
| VoucherCodes | Site started | Site started | Hold both for [model version review](#vouchercodes-model-versions). Visual scores were pending at that checkpoint. |
| Foerster Group | API error | API error after 66 replies | Retry both builds. |
| Blackbelt | API error | No `start.sh` at the 36,000-second deadline | Retain the Harbor zero. Retry only the original. |
| Scenario | Site started. Score held after a [browser incident](#pilot-memory-incident). | Site started. The GUI judge completed 2 of 24 checks. | Retain both sites. Exclude the partial evaluation. |

Three Harbor verifiers returned zero for a missing `start.sh`. In Blackbelt, `result.json` recorded `AgentTimeoutError` and `reward_valid=true`. In Classic Clashes and Foerster Group, it recorded `NetworkConnectionError` and `reward_valid=false`. The agent transcripts ended with `api_error` in both cases. We excluded both fallback zeros and kept every attempt in the cost ledger.

For Classic Clashes, each agent made 11 attempts at its final step without a complete reply. The original waited about 58 minutes and Harbor about 57 minutes at this step. Both failures occurred during generation, before either judge ran. These incomplete DeepSeek runs remain excluded from the Haiku pilot.

### First-request alignment

The upstream coding agent maps Haiku, Sonnet and Opus to the selected model. Harbor 0.28.0 also sets Fable and subagent aliases for custom endpoints. With the coding model assigned to Fable, Claude Code 2.1.221 changed its system instructions and Bash tool description. On Blackbelt AC and Electric and Scenario this added 706 bytes. The session directory path accounted for another seven bytes. Both live Harbor requests used 155 more input tokens than the corresponding original.

Before grading, we recorded both affected Harbor attempts as diagnostics and stopped them. We retained the two native runs and started one corrected Harbor attempt per project. The parity YAML sets `ANTHROPIC_DEFAULT_FABLE_MODEL` and `CLAUDE_CODE_SUBAGENT_MODEL` to empty strings. The formal comparison rejects Harbor receipts that omit these overrides.

We checked all ten project workspaces offline. For each one, we ran Claude Code 2.1.221 under each harness's CLI settings in separate containers with external networking disabled. An in-container stub recorded the first request and returned an error before any generation. For comparison only, we removed session `metadata` and mapped Harbor's `/logs/agent/sessions` path to the native `/root/.claude`. The canonical JSON matched on all ten pairs, including all 24 tool definitions. Harbor's requests were seven bytes longer before normalization.

For Blackbelt and Scenario, the actual Harbor launcher had also been tested against a local stub. Its normalized request hashes matched the offline checks. The live relay forwarded each request unchanged. Each of those two live Harbor requests used one extra input token. These checks cover the initial request only. Later steps depend on the agent's own outputs.

For the Haiku comparison, we replayed both launch profiles offline for all ten workspaces. Claude Code includes the UTC date in its first message. The accepted original MakeShift run in round one began a day after its Harbor counterpart. Substituting only the date in the offline request reproduced the two live hashes. We kept each recorded digest and checked it against the replay for its launch day. The evidence includes the replay script and checksums.

One streamed response in that original MakeShift run ended early. The same CLI session continued with a non-streaming request. We reproduced this automatic fallback on both sides with an offline stub that closed the stream after the first event. In the simulation the CLI omitted only the stream setting. Both live requests and their charges remain in the record.

### Live coding settings

For the first VoucherCodes pair, both processes ran in `/workspace` with the same Claude Code 2.1.221 executable (SHA-256 `d3c59d6bcc4adcf4cd85abca3bc13fa1131a34cb32f982bdf030d83a3b11e700`). Both used the installation baked into the shared image. We sampled the live processes and removed prompt text, credentials and session identifiers.

| Setting | Original | Harbor |
| --- | --- | --- |
| Output | `--print --verbose --output-format stream-json` | `--verbose --output-format stream-json --print` |
| Permissions | `--dangerously-skip-permissions` | `--permission-mode bypassPermissions` |
| Coding effort | `CLAUDE_CODE_EFFORT_LEVEL=low` | Same environment and `--effort low` |
| Model and Haiku, Sonnet, Opus aliases | `claude-haiku-5-5` | Same |
| Fable and subagent aliases | Unset | Cleared |
| Output and context limits | 64,000 output, 200,000 context and compaction | Same |
| Timeouts | API 720,000 ms, stream idle 3,600,000 ms | Same |
| Sandbox and traffic flags | `IS_SANDBOX=1`, `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1`, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` | Same |

After the same normalization as above, the first live coding requests had the same SHA-256 digest, `8b640cecb9012692fb5d575a6a384fcdbc3f913f165e966d63d19145f4dd94d5`. They contained 24 tool definitions, adaptive thinking at low effort and no temperature override. The gateway reported the requested aliases on successful responses. An immutable backend revision was unavailable. The experiment archive retains per-request role, model, response status, token counts and timings.

### Site and judge failures

Both runners retain deployment failures at zero. A failed screenshot after the browser opens and resizes leaves the design at zero. A finite component score within [0, 1] counts as returned, including values such as 0.2. Browser launch failures, judge interruptions and invalid visual scores require [separate investigation](#infrastructure-exclusions). We retain the original evidence and use the same submission for a grading retry.

After a successful GUI run, both runners record missing, unreadable and nonstandard verdicts by case index in `workflow_events`. The [collector](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/vision2web/evaluation/functional_tester.py#L281-L307) treats missing or malformed JSON as `Blocked`. The [analyzer](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/vision2web/analyze/analyzer.py#L184-L211) scores only cases with validations. They default to zero and pass when the result contains the case-sensitive string `Pass`, including `Passed`. A malformed setup verdict has no effect on the score.

The round-one native Forum Vectorworks agent ended normally after 81 turns but omitted `start.sh`. The original runner recorded `missing_start_script`, with no judge calls. The upstream analyzer returns zero when the evaluator skips such a project. Both the raw and redacted replays leave its evaluation file absent and count all six designs and seven functional cases in the denominators.

### Navigation after a dropdown click

In round one the Caplugs GUI judges passed 0/8 cases on the original and 4/8 on Harbor. Both reported a blank page after Back. The original judge marked the next five checks blocked. The Harbor judge reopened the homepage and passed the next check. An offline replay of the first two clicks on both exports reproduced the blank page and showed that the materials page was reachable after reopening home. This helps explain one difference. It does not attribute the entire gap to the judge.

For each frozen submission, two fresh 1920 × 1080 Chromium pages reproduced the sequence. Clicking “Product Line” opened a control without navigating. Back reached `about:blank`. With the homepage open again, clicking “Material Specifications” reached a heading and two tables on both sites. These offline checks used UID 1000, no network and no judge credentials. They did not change a score.

### Infrastructure exclusions

We apply the same rule to both sides. After a confirmed terminal generation infrastructure error, keep the failed attempt and its costs and launch one replacement under identical settings for that slot. If the replacement fails, investigate the cause before another launch. An internal CLI retry of a single request is part of the same session. A grading infrastructure interruption after a valid generation calls for one [frozen native recovery](#auditing-a-native-scoring-recovery) or [Harbor verifier retry](#auditing-a-harbor-verifier-retry), with the evidence checks above. Zeros for deployment failures and ordinary model errors in the generated site stay in the denominator.

The first Harbor BackupAssist build stopped on HTTP 400 after 499 successful coding responses. Harbor recorded `UnknownApiError` at 01:55:14 UTC on December 28, before the verifier started at 01:55:18. Its policy called for a retry and marked the reward invalid. The verifier still returned 0.704861. We reviewed the failure after seeing that diagnostic and kept its three visual scores, cost and event times outside the comparison. The replacement used the same task and settings.

In round two, the first two original BackupAssist sessions ended on HTTP 400 after 218 and 84 successful coding responses. The second session recovered from a 503 and a thinking-block signature error after context compaction, received another valid response, then stopped. Neither final error specified a cause. Both sessions ended before grading. We logged each interruption and checked the model, effort, CLI and task hashes before reserving a new session.

The first original Caplugs generation ended with an HTTP 400 after 51 successful responses. The gateway reported that the model was unsupported, although the requested model ID had stayed the same. The attempt incurred a charge and never reached grading.

The first original Classic Clashes generation terminated with an HTTP 400. The first two Harbor Scenario generations each stopped after eleven HTTP 503 responses to the same request within that session. All three interrupted generations stopped on the first request after automatic compaction. The original run had no grade. Both Harbor fallback rewards were invalid. We compared the CLI, task input and normalized initial request hashes across both Harbor attempts and the native Scenario session. They agreed. The failing payloads differed between sessions, and the native agent received successful replies following its own compactions. The gateway did not disclose the cause. The replacements kept the same model and coding configuration.

In round two, Harbor recorded an `UnknownApiError` for Classic Clashes after the last coding request returned HTTP 400. The CLI reported `is_error=true`. The exclusion was recorded before a grade appeared. The verifier later produced 0.804630, with `reward_valid=false`. The incident record includes the three visual components, telemetry and the exclusion decision. This grade does not enter the comparison.

The first round-three Harbor Classic Clashes agent ended with HTTP 400. After the history decreased from 106 messages to four, the CLI recovered from one HTTP 400, received a successful response, then stopped on a second HTTP 400. Harbor recorded an invalid fallback zero. All Classic Clashes launches had the same project and initial request digests. Other sessions received successful replies for this model during the preceding minute. The gateway did not establish a cause. The same-configuration replacement followed the rule above.

### Overlapping requests

The relay logs status `0` when it receives no HTTP response. In the third original USGS build, the CLI repeated two requests after 253 and 261 seconds. Each repeated payload had the same digest as the first attempt. The repeats completed 324 and 336 seconds after the initial requests started, before the original connections timed out. Adding up request durations would overstate elapsed time. We report wall time for the trial and retain the individual request records.

### MakeShift image transport

The gateway rejected the first original MakeShift session in round one. Eleven HTTP 500 responses identified the same image during token counting. The CLI stopped before any grading. The affected JPEG, `resources/images/Choose Shifts to Offer.jpg`, uses different sampling factors for Cb and Cr. Go 1.23.1 rejected its header locally. We kept the failed attempt and its cost.

Before restarting the original slot and launching Harbor, we fixed one transport rule for all six MakeShift builds. If the coding CLI sends an image block with the exact bytes of that JPEG, the relay sends a PNG of the same 138 × 246 RGB pixels. The source files, instructions, text and judge calls are unchanged. The relay checks that reversing the image fields reconstructs the request. Equal decoded pixels do not guarantee identical provider preprocessing.

The next original session did not trigger the image conversion. The CLI terminated on an HTTP 400 after 80 successful coding responses. Its final message gave no further cause. We retained the incomplete attempt and its charge, checked that other sessions were receiving successful responses, and launched a fresh generation with the same settings. Neither interruption reached grading.

In round two the first two original sessions and the first Harbor session ended on HTTP 400. The first original request failure cited a thinking block. The next original session stopped after seven 503s and a 400 on the same request. Harbor stopped just after context compaction and marked the fallback zero invalid. None of the three final requests used the image conversion. The same transport rule and model settings apply to all replacements. The audit retains the calls and costs.

### MakeShift screenshot check

The round-three Harbor site received 1.0 on all 20 visual components. We replayed all six MakeShift submissions in fresh containers with and without the original design folders, keeping the supplied assets. On an isolated Docker bridge, all 18 screenshots matched their scored PNGs byte for byte in both conditions. The sites rendered without the design files. A perfect judge score still allows visible differences. For example, the desktop render was 6,094 pixels tall and the design was 6,071.

With loopback alone, removing the designs still made no difference, but only the three round-three Harbor captures reproduced the scored PNGs. The five other builds used lazy loading. The replay cannot establish why their pixels changed. Both controls ran without external access or model calls and left the original grades intact.

### Round three interruption

The next Harbor Classic Clashes build and the original Scenario evaluation both stopped around a host wake. The relay recorded automatic holds, including a local 402 on the coding request. The service still reported credit. The logs do not identify which local check caused the hold. In Classic Clashes the CLI recorded an API error and Harbor marked the reward invalid. Neither a final score nor a successful agent handoff exists. We compared the generated task, CLI digest, visible inputs and first request against the other runs before reserving a fresh launch with the same settings. We preserved both interruptions.

The Scenario agent had finished. Its first evaluation saved six of eight visual results and 27 workflow files, including setup steps. The local relay recorded one unanswered GUI request and two subsequent holds. The upstream outer status was success. The native wrapper correctly returned a nonzero exit with `failure.json` and no metrics. All 3,995 entries matched an export inventory saved before the interruption.

The [recovery procedure](#auditing-a-native-scoring-recovery) uses the first automatic hold event as the incident time. The incident summary also records its later compilation time. We reserved a single fresh evaluation of the exact same website. Only a complete new assessment supplies metrics. All previous observations stay separate. The recorded costs and elapsed time include the interrupted assessment and the wait to resume.

The next Harbor Classic Clashes generation stopped on HTTP 403 after 153 successful coding responses. The provider cited frequent disconnects or model risk controls without specifying which applied. The same model continued serving GUI requests. We recorded the exclusion before a grading result, checked the CLI, input and first-request hashes against the paired original run, and paused new coding launches. The relay refused 15 visual calls locally. Harbor returned `UnknownApiError` with `reward_valid=false` and no metrics. The next independent generation completed normally. All 123 exported entries matched the inventory taken during grading. Its three visual checks yielded a mean reward of 0.892857.

### Blackbelt navigation check

In the first Blackbelt pair the original passed 12 of 12 GUI cases and Harbor passed 9. The Harbor site linked to Blog from the header but omitted it from the footer. The next two cases were blocked. We replayed the four footer links starting at Services on each frozen site with Chromium in network-isolated Docker, calling no models. After the absent Blog link, the next Back action reached a blank tab. Contact Us and AC Repair worked from a fresh homepage on the same site. The original site reached all four targets in sequence. This partial replay identifies a possible cascade and leaves the recorded judge verdicts unchanged.

### Scenario navigation check

The replacement assessment completed on the frozen original export, scoring 14/24 functional cases. Harbor scored 12/24. The interrupted and complete original evaluations shared 21 non-setup cases. All 21 had identical scores. The verdicts agreed on 20, with a single change from Fail to Blocked. Four screenshot pairs were byte-identical and all four visual scores changed. The mean absolute difference was 0.059375. Only the completed evaluation counts.

The initial observations in the third pair showed two sources of GUI disagreement. In the [interrupted native assessment](#round-three-interruption) the original judge used the visible email form and selected Model Hub. The Harbor judge stopped at the absent Sign In button during the Models setup. The four scored steps that depended on that setup were blocked. In Explore the same search returned cards on the original site and an empty list on the Harbor site. Both agents built a Create menu that required a second click, so both failed the immediate redirect test.

We checked the three paths in fresh Chromium contexts using isolated copies of the submissions, with external networking disabled. We kept the installed dependencies, reset the databases and rebuilt the front ends. Both sites reached the hub using the email form and submenu. Only the original site retained visible cards after the Explore query. This diagnostic made no model calls. It gives no credit for skipped steps and does not change the scores.

### Deployment diagnostic

In round one, the native Foerster Group agent finished successfully and exported a Vite site. Its evaluation container could not be created while Docker was releasing the build container name. Docker recorded removal 17.85 ms after the failed creation ended. We pinned the generation, tree and new evaluation receipt before grading. All 3,229 recorded paths, modes and file digests matched. No judge had run.

The native site called `sudo apt-get update` unconditionally. The script exited when authentication was required. It never passed the 600-second readiness check and received a deployment zero. An initial root launch on one CPU with 1 GiB of RAM returned HTTP 200 in 9.41 seconds.

We then ran both unchanged sites with each launcher in fresh containers at the pilot limit of two CPUs and 3,072 MiB. Both launchers ran as UID 1000. A fifth check used the upstream root user with the same resources. These deployment checks omitted model calls and retained the original scores.

| Round-one submission | Native launcher | Harbor launcher | Upstream root |
| --- | --- | --- | --- |
| Foerster Group, original | Password required by `sudo` | Password required by `sudo` | HTTP 200 in 8.87 s |
| Foerster Group, Harbor | HTTP 200 in 2.47 s | HTTP 200 in 2.49 s | Untested |

The Harbor site's index had the same SHA-256 digest in both launchers. Changing the launch user affected the original site. Startup alone cannot establish the score that a root-based evaluation would have awarded. This comparison measures parity under the shared website user.

In the first Scenario pair, the original site served the same index in both launchers. The Harbor submission invoked `sudo` during startup, before the GUI or visual judge could run. Each unprivileged launcher reported a missing password. The unchanged script ran as root in a fresh, disposable container without a host mount or model credentials. That control received HTTP 200 in 13.27 seconds.

| Round-one submission | Native launcher | Harbor launcher | Upstream root |
| --- | --- | --- | --- |
| Scenario, original | HTTP 200 in 2.47 s | HTTP 200 in 4.69 s | Untested |
| Scenario, Harbor | Password required by `sudo` | Password required by `sudo` | HTTP 200 in 13.27 s |

The deployment instructions ask agents to install required system packages. This common launch restriction can change the result even when both launchers agree. In the ten-site comparison, Foerster Group accounts for six of 24 L2 designs and five of 32 L2 checks. Its maximum contribution to one round's Overall is `(6/24 + 5/32) / 6 = 0.067708`. In the five-site pilot the corresponding weight was `(6/12 + 5/17) / 6 = 0.132353`. Scenario is the sole L3 project in both samples and can contribute up to one third. The failures affect opposite sides with different weights. We keep all observed scores and estimate no missing grades.

### Missing startup scripts

In round one, the original Forum Vectorworks generation ended without a top-level `start.sh`. It received a deployment zero. Both second-round submissions started and reached both judges.

In round two the Harbor Scenario session recovered from earlier request errors and ended normally with `end_turn`. Its final message described the frontend as a next step. A builder snapshot recorded 10.4 seconds before that message contained no root-level `start.sh`, and the transcript shows no later tool calls. All 17 regular files compared with the export matched byte for byte. The verifier received the backend, documentation and eight unchanged designs without a launch script and recorded `missing_start_script`. The original scored 0.631362. This one project accounts for 0.210454 of the 0.224233 gap in the second round's Overall. We retained both scores.

## Running the comparison

Both entry points verify the selected projects against the same pinned file inventories, including the workflow, before launching an agent. The native evaluation wrapper starts the GUI judge and Playwright in `/logs/verifier/qa`, matching the separate Harbor verifier. This keeps project-local instructions in the submitted website out of the judge's working directory. It preserves the upstream prompt, absolute result paths and copy-back command. The earlier reference checks used the original native working directory, `/workspace`. Keep those receipts separate from runs with the new setting.

Use the same Linux Docker image and host architecture for both harnesses. The local ARM64 runtime has Claude Code 2.1.221, Playwright CLI 0.1.24 and Python Playwright 1.65.2. Build once, verify those versions and record the actual image ID. Both jobs use two CPUs, 3072 MiB per container, a 600-second site readiness deadline and 86,400 seconds each for generation and grading in this comparison. Use the same limits for all three rounds.

Start in the adapter directory. Set `UPSTREAM` to the pinned upstream checkout and `DATA` to the extracted files. Use distinct Python environments because both packages import as `vision2web`. The original runner imports the upstream inference engine, evaluator and analyzer from the validated checkout. It configures the site user, readiness probes and resource limits at runtime. The Harbor verifier uses separate protected outputs and invokes the pinned GUI prompts, visual scorer and analyzer.

```bash
uv sync --frozen
uv venv --python 3.12 /tmp/vision2web-harbor
uv pip install --python /tmp/vision2web-harbor/bin/python harbor==0.28.0
uv venv --python 3.12 /tmp/vision2web-native
uv pip install --python /tmp/vision2web-native/bin/python \
  click==8.5.1 pyyaml==6.0.3 openai==3.54.0 playwright==1.65.2 Pillow==13.0.0
IMAGE=vision2web-sandbox:d80a4a3-arm64-browser
docker build -t "$IMAGE" -f docker/Dockerfile docker
docker image inspect "$IMAGE" --format '{{.Id}} {{.Architecture}}'
docker run --rm "$IMAGE" sh -c 'claude --version && playwright-cli --version && playwright --version'
uv run vision2web --download --upstream-dir "$UPSTREAM" --dataset-dir "$DATA" \
  --split parity --memory-mb 3072 --timeout 86400 --output-dir datasets/vision2web-parity
```

Inject the coding credential in `ANTHROPIC_AUTH_TOKEN`, the GUI credential in `VISION2WEB_FUNCTIONAL_API_KEY` and the visual credential in `VISION2WEB_VISUAL_API_KEY`. Set `ANTHROPIC_BASE_URL` and `VISION2WEB_FUNCTIONAL_BASE_URL` to the Anthropic-compatible gateway and `VISION2WEB_VISUAL_BASE_URL` to its OpenAI-compatible endpoint including `/v1`. The Docker containers must be able to reach the gateway. Keep credentials, raw transcripts and task assets private. Use scoped credentials for each process.

These commands make paid requests. Explicitly set all three model IDs. For a new comparison, set `ROUND=1`, then `2` and `3`. Follow the [run order](https://github.com/harbor-index/adapters/blob/14a4abbc33abcbb2eb39609e03a99eeff6565a9c/docs/adapters.mdx#L391-L408) and inspect the first five pairs and their cost before starting the other five. The block runs one pair at a time. In round one, run it first with `BATCH=pilot` and then with `BATCH=additional`. For subsequent rounds, set `BATCH=all`. If a process stops, preserve its entire working directory and investigate before continuing. Use a distinct upstream checkout per concurrent native worker.

```bash
set -euo pipefail
umask 077
export ANTHROPIC_MODEL=claude-haiku-5-5
export VISION2WEB_FUNCTIONAL_MODEL=claude-haiku-5-5
export VISION2WEB_VISUAL_MODEL=gemini-3.1-pro-preview
export VISION2WEB_ENABLE_MODEL_GRADING=1
case "${ROUND-}" in 1|2|3) ;; *) echo 'Set ROUND to 1, 2 or 3' >&2; exit 2 ;; esac
case "$ROUND-${BATCH-}" in
  1-pilot|1-additional|2-all|3-all) ;;
  *) echo 'Select pilot then additional for round 1, or all for rounds 2 and 3' >&2; exit 2 ;;
esac
mkdir -p jobs/docker-cli "jobs/native-$ROUND/metrics" "jobs/harbor-$ROUND"
mkdir "jobs/run-$ROUND-$BATCH"
cp tools/native-docker.sh jobs/docker-cli/docker
chmod 0700 jobs/docker-cli/docker
uv run python - "$BATCH" <<'PY' > "jobs/run-$ROUND-$BATCH/tasks.txt"
import json, sys
from vision2web.adapter import slug
from vision2web.sources import PACKAGE_DIR
plan = json.loads((PACKAGE_DIR / "data/parity_subset.json").read_text())
rows = {row["id"]: row for row in plan["tasks"]}
pilot = plan["pilot_ids"]
extra = [key for key in rows if key not in pilot]
assert len(pilot) == len(extra) == 5 and len(set(pilot + extra)) == 10
for task_id in {"pilot": pilot, "additional": extra, "all": pilot + extra}[sys.argv[1]]:
    print(task_id, slug(rows[task_id]))
PY
while read -r id task; do
  native="jobs/native-$ROUND-$task"
  harbor_job="harbor-$ROUND-$task"
  config="jobs/$ROUND-$task.yaml"
  /tmp/vision2web-harbor/bin/python - "$config" "datasets/vision2web-parity/$task" <<'PY'
from pathlib import Path
import sys, yaml
target, task = map(Path, sys.argv[1:])
cfg = yaml.safe_load(Path("run_vision2web_parity.yaml").read_text())
del cfg["datasets"]
cfg["tasks"] = [{"path": str(task.resolve(strict=True))}]
target.write_text(yaml.safe_dump(cfg, sort_keys=False))
PY
  V2W_DOCKER_CLI="$(command -v docker)" \
  V2W_EXPECTED_NAME="$(printf '%s' "$id" | tr / _)_claude_code_$ANTHROPIC_MODEL" \
  PATH="$PWD/jobs/docker-cli:$PATH" /tmp/vision2web-native/bin/python tools/run_original.py \
    --upstream-dir "$UPSTREAM" --dataset-dir "$DATA" --split parity --task-id "$id" \
    --runtime-image "$IMAGE" --memory-mb 3072 --cpus 2 --timeout 86400 --output-dir "$native" </dev/null &
  native_pid=$!
  harbor_code=0
  /tmp/vision2web-harbor/bin/harbor run -c "$config" --jobs-dir "$PWD/jobs" \
    --job-name "$harbor_job" --yes </dev/null || harbor_code=$?
  wait "$native_pid"
  test "$harbor_code" = 0
  dest="jobs/native-$ROUND/metrics/$id"
  mkdir -p "$dest"
  cp "$native/run.json" "$native/metrics/$id/metrics.json" "$dest/"
  for result in jobs/"$harbor_job"/*/result.json; do
    trial=$(dirname "$result")
    out="jobs/harbor-$ROUND/$(basename "$trial")"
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
    cp "$result" "$trial/lock.json" "$out/"
    cp "$trial/agent/claude-code.txt" "$out/agent/"
    if test -f "$trial/exception.txt"; then cp "$trial/exception.txt" "$out/"; fi
    cp "$trial/verifier/metrics.json" "$trial/verifier/reward.txt" "$out/verifier/"
  done
done < "jobs/run-$ROUND-$BATCH/tasks.txt"
```

### Comparing three rounds

Preserve genuine timeouts, failed deployments and low rewards. Separate transport interruptions from model outcomes. Never use a resumed agent conversation as an independent repetition. Verify the returned model IDs before admitting trials. A shared alias alone cannot establish immutable provider revisions.

Run the summary below after collecting all three rounds. To check the first round, supply only the first pair of paths. The archived [pilot](haiku-pilot.md) uses `--split pilot` with only its own records, 26 designs and 41 functional cases per side per round. It leaves the formal decision unset.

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

At the configured generation deadline, keep the exported site and do not restart the agent. The [native engine](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/vision2web/inference/engine.py#L214-L236) stops after the timed-out attempt. Its [evaluator](https://github.com/zai-org/Vision2Web/blob/d80a4a3d0ea7326541ad87314294269a633789e4/vision2web/evaluation/engine.py#L48-L97) discovers exported sites by their files. Harbor 0.28.0 also permits grading after an `AgentTimeoutError`. Record `agent_timeout` separately, verify the elapsed time, and require the same deployment and grading evidence as for other submissions. A transport error or verifier timeout never establishes a coding deadline.

Read `grading_coverage` alongside the scores. For each level it counts how many paired trials reached grading in both harnesses, one side only or neither side, and how many involved an early agent stop. All valid zeros remain in MSE and `overall.ranges_overlap`. As a local reporting precaution, `formal_range_match` stays null until all three rounds are complete and each level has at least one pair graded on both sides without an early stop. That minimum alone cannot establish parity. The diagnostic breakdown of MSE uses the same full task denominator for both groups.
