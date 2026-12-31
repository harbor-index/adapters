# GeoProbe → Harbor Adapter

## Overview

This adapter converts all 168 GeoProbe queries from Embodied Agent Arena into Harbor tasks. Each task presents fixed RGB evidence and requests a structured geometric answer. Scoring is deterministic and offline; no robot simulator, GPU, or LLM judge is required by the task environment or verifier.

All 168 tasks passed native oracle checks. Three paired model rounds are complete. Overall parity remains inconclusive because seven primary metrics have missing run scores. Asset redistribution remains pending.

Source locks:

- Arena code: `ce298e7952b9138fd05796e33a2b8de63a0e404c`.
- [Task data](https://huggingface.co/datasets/uuu-Quant/Embodied-Agent-Arena/tree/5f729375eb35163a024625dd8ea72ac57a427a24/assets/w1_geoprobe): `5f729375eb35163a024625dd8ea72ac57a427a24`.
- Harbor runtime: `99218a4611e3bd76e49ce3b5f977e8c8134ad3ac`, the adapter contract v1 compatibility reference. The evaluation extra installs this source revision rather than the system Harbor checkout.
- Python image: `python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c`.

## What is GeoProbe?

[GeoProbe](https://embodied-agent-arena.github.io/embodied-agent-arena/geoprobe.html) measures visual estimation of object motion, size, camera intrinsics, relative pose, sparse depth, and controlled reference geometry. The release has 168 queries sharing 130 source images. Questions are retained in their original Chinese, including coordinate conventions and units.

| Native protocol | Tasks | Primary metric |
| --- | ---: | --- |
| vlm_motion_fixed | 12 | absolute_error_cm |
| vlm_motion_camera | 12 | absolute_error_cm |
| vlm_motion_camera_large | 12 | absolute_error_cm |
| vlm_motion_real | 4 | absolute_error_cm |
| vlm_size | 12 | mape_pct |
| vlm_intrinsics | 24 | focal_mape_pct |
| vlm_focal | 12 | focal_ape_pct |
| vlm_pose | 24 | rotation_error_deg |
| vlm_depth | 12 | abs_rel |
| vlm_reference | 44 | mape_pct or exact_match |

The source scorer calls these local diagnostics and leaves `official_score` unset. This adapter preserves that distinction.

## Adapter Features

- Stable task names derived from upstream sample IDs, with strict selection and collision checks.
- Pinned catalog, receipt, and individual image checksum validation before generation.
- Unchanged upstream parsing and scoring, with source hashes and MIT notices under `src/geoprobe/upstream/`.
- Independent verifier containers. Ground truth and oracle answers are absent from the agent build context.
- Original image order, roles, and dimensions; JPEG transport uses the upstream 1280-pixel limit, bilinear resizing, and quality 85.
- Per-protocol native metrics and explicit coverage. There is no cross-unit aggregate or invented pass threshold.

`geoprobe.agent:GeoProbeNativeAgent` runs the pinned upstream W1 persistent Python loop with its OpenAI-compatible completion transport. It preserves the upstream prompts, initial observe/yield requirement, bounded code execution, single submission, 12 code turns, 120,000-token episode budget, no automatic model retries, and native 900-second episode deadline (inside Harbor's 960-second agent limit).

The sole runtime hook defers `score_case` until Harbor verification. It runs only after the last submitted action; it does not change model inputs, actions, or feedback. The public catalog has no `gt` or provenance. The intermediate native report is a submission receipt, not a grading result. Private scoring then uses the unchanged source function in a fresh container.

The initial native agent supports the existing upstream OpenAI-compatible backend. Codex CLI login/install integration and standard-agent experiments have not been validated. An unrestricted Harbor Codex run is a different experimental condition and must not be labeled native parity.

## Generated Task Structure

```text
datasets/geoprobe/
├── metric.py
└── <sanitized-sample-id>/
    ├── task.toml
    ├── instruction.md
    ├── geoprobe-source.json
    ├── environment/
    │   ├── Dockerfile
    │   ├── public-task.json
    │   ├── run_public.py
    │   ├── data/                # public single-row catalog and source RGB only
    │   └── frames/              # native JPEG attachments
    ├── solution/
    │   ├── solve.sh
    │   └── answer.json
    └── tests/
        ├── Dockerfile
        ├── docker-compose.yaml  # verifier has no network
        ├── test.sh
        ├── case.json            # private reference annotation
        └── geoprobe/            # isolated native scorer
```

Only `/workspace/answer.json` is transferred from the agent into the verifier.

## Run Evaluation / Harness

The dataset is not registered yet. After publication, its intended registry name is `embodied-agent-arena/geoprobe`; registry commands must wait for the Harbor team's publication.

Before publication, use local tasks and the explicit custom metric:

```bash
uv sync --extra evaluation
uv run geoprobe --download --output-dir datasets/geoprobe
uv run --extra evaluation harbor run -c run_geoprobe.yaml
```

The config defaults to oracle annotation replay and performs no model calls. The native primary errors should be zero (rotation has floating-point tolerance `2e-6` degrees), and categorical exact matches should be one. This is not a binary success score for all 168 tasks.

Audit a full oracle job:

```bash
uv run python scripts/check_oracle.py \
  --job-dir jobs/JOB_NAME \
  --data-root .cache/geoprobe/5f729375 \
  --output oracle-validation.json
```

If an infrastructure failure required a separate recovery job, add `--recovery-job jobs/RECOVERY_JOB`. The audit retains the failed attempt, rejects duplicate scored attempts, and requires complete coverage across the original and recovery jobs. It does not replace genuine scored failures with later successes.
An exceptional trial that already has a recorded reward requires explicit disposition. The audit reports it as a failure even if a recovery produced a successful result.

For each completed trial, the audit first matches its recorded Harbor task name to the sample ID in the private verifier's native metrics. It then reconstructs the expected Harbor reward from those metrics. It requires identical reward keys and matching numerical values (relative tolerance `1e-9`, absolute tolerance `1e-12`), reports discrepancies as audit failures, and excludes inconsistent rewards from the aggregate.

The pinned Harbor baseline requires the explicit `uv-script` metric in `run_geoprobe.yaml`. Running with only `-p` uses Harbor's default averages; those raw sufficient-statistic averages are not GeoProbe scores.

For any standalone Harbor evaluation, audit the complete trial records before using the aggregate as benchmark evidence. The reward-only metric hook cannot see trial exceptions. The job audit reports exceptional or missing rewards individually, excludes them from the diagnostic aggregate, and exits nonzero until all attempts are scored and complete. Normal invalid predictions with a completed verifier result remain in the denominator.

```bash
uv run python -m geoprobe.metric --job-dir jobs/JOB_NAME --output job-audit.json
```

## Usage: Create Task Directories

From `src/geoprobe/` in the adapters repository:

```bash
uv run geoprobe --download --output-dir datasets/geoprobe
uv run geoprobe --data-root /path/to/frozen/data --output-dir datasets/geoprobe --limit 10
uv run geoprobe --data-root /path/to/frozen/data --output-dir datasets/geoprobe \
  --task-ids vlm_motion_fixed__pair0000
uv run geoprobe --data-root /path/to/frozen/data --output-dir datasets/geoprobe --overwrite
uv run geoprobe --data-root /path/to/frozen/data --split parity --output-dir datasets/geoprobe-parity
uv run geoprobe --data-root /path/to/frozen/data --split sanity --output-dir datasets/geoprobe-sanity
```

`--task-ids` accepts upstream sample IDs or sanitized directory names within the selected split. Unknown/out-of-split IDs and corrupt assets fail before tasks are written. Existing directories are refused unless `--overwrite` is supplied and they contain this adapter's source marker. `full` is the default split (168 tasks); the frozen `parity` and `sanity` splits contain 17 and 5 tasks.

## Comparison with Original Benchmark (Parity)

### Native results · 2026-12-29

**Overall parity remains inconclusive.** Four of eleven primary metrics have three scores on each side and overlapping ranges. Seven have at least one undefined score. All ten protocol-level submission rates have overlapping ranges, including zero valid intrinsics submissions on both sides. Coverage alone cannot establish score parity.

| Round | Original valid | Harbor valid |
| --- | ---: | ---: |
| 1 | 12/17 | 9/17 |
| 2 | 10/17 | 9/17 |
| 3 | 9/17 | 7/17 |
| Total | 31/51 | 25/51 |

The 102 episodes used 702 model requests. The billing delta was $4.447944, excluding the pilot. All 46 missing submissions exhausted an episode budget and encountered output format errors. An additional 22 episodes recovered from format errors and submitted answers. The native loop expects executable Python calling `p.submit()`. Direct answers often failed this requirement. We retained all attempts.

In 24 pairs both sides submitted valid answers. Only the original submitted in seven pairs, only Harbor in one, and neither in 19. Initial request hashes matched in all 51 pairs. Every episode included images with the expected JPEG hashes and order. Replaying the 56 predictions and 46 missing submissions through both scorers reproduced all 102 reward records. The original side ran first in every pair, so order effects remain possible.

[Episode ledger](validation/native-trials.csv) · [All per-run metrics, denominators and configuration](validation/native-summary.json) · [Numeric comparisons](parity_experiment.json)

The first four rows below are primary scores. The remaining rows are submission fractions per protocol. Each aggregate uses its own valid-field denominator, so the contributing tasks can differ between runs. SEM uses the sample standard deviation of three run scores divided by √3.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_depth__abs_rel` | 3 | 17/168 (10.12%) | 0.228182 ± 0.057429 | 0.218914 ± 0.063496 |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_pose__rotation_error_deg` | 3 | 17/168 (10.12%) | 5.514941 ± 1.219435 | 4.972369 ± 1.232635 |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_reference__mape_pct` | 3 | 17/168 (10.12%) | 1.435237 ± 0.800502 | 1.611952 ± 0.979377 |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_size__mape_pct` | 3 | 17/168 (10.12%) | 11.524972 ± 0.000000 | 11.524972 ± 0.000000 |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_depth__valid_fraction` | 3 | 17/168 (10.12%) | 1.000000 ± 0.000000 | 1.000000 ± 0.000000 |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_focal__valid_fraction` | 3 | 17/168 (10.12%) | 1.000000 ± 0.000000 | 0.666667 ± 0.333333 |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_intrinsics__valid_fraction` | 3 | 17/168 (10.12%) | 0.000000 ± 0.000000 | 0.000000 ± 0.000000 |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_motion_camera__valid_fraction` | 3 | 17/168 (10.12%) | 0.666667 ± 0.333333 | 0.333333 ± 0.333333 |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_motion_camera_large__valid_fraction` | 3 | 17/168 (10.12%) | 1.000000 ± 0.000000 | 0.666667 ± 0.333333 |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_motion_fixed__valid_fraction` | 3 | 17/168 (10.12%) | 0.333333 ± 0.333333 | 0.000000 ± 0.000000 |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_motion_real__valid_fraction` | 3 | 17/168 (10.12%) | 0.333333 ± 0.333333 | 0.000000 ± 0.000000 |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_pose__valid_fraction` | 3 | 17/168 (10.12%) | 0.583333 ± 0.083333 | 0.500000 ± 0.000000 |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_reference__valid_fraction` | 3 | 17/168 (10.12%) | 0.533333 ± 0.066667 | 0.533333 ± 0.066667 |
| arena-native@ce298e7 | claude-haiku-4-5 | `vlm_size__valid_fraction` | 3 | 17/168 (10.12%) | 1.000000 ± 0.000000 | 1.000000 ± 0.000000 |

### Primary metrics with incomplete coverage

Each cell lists rounds 1, 2 and 3. A dash indicates no valid field for that run. These metrics remain in the full summary with nulls and are excluded from the numeric comparison table. No missing error was counted as zero.

| Metric | Original runs | Harbor runs |
| --- | --- | --- |
| `vlm_focal__focal_ape_pct` | 1.4286 / 25.9429 / 1.4286 | 14.2857 / 28.5714 / — |
| `vlm_intrinsics__focal_mape_pct` | — / — / — | — / — / — |
| `vlm_motion_camera__absolute_error_cm` | 1.0000 / 1.0000 / — | — / 1.0000 / — |
| `vlm_motion_camera_large__absolute_error_cm` | 3.0000 / 3.0000 / 3.0000 | 5.0000 / — / 5.0000 |
| `vlm_motion_fixed__absolute_error_cm` | 1.0000 / — / — | — / — / — |
| `vlm_motion_real__absolute_error_cm` | 4.0000 / — / — | — / — / — |
| `vlm_reference__exact_match` | 1.0000 / — / — | 1.0000 / — / — |

### Diagnosing missing submissions

Each of the seven metrics above has one sampled task. A single missed submission leaves that round without a score. For intrinsics, the upstream parser rejected all 68 replies across six episodes (62 `no_python`, 6 `ambiguous_python`). For large camera motion, the available errors were about 3 cm on the original side and 5 cm on Harbor. The agent is listed under `parity_unmatching_agents` because the primary comparisons are incomplete.

In a separate [offline replay](validation/native-replay.json), the original Arena runner consumed the saved Harbor replies in order, with their recorded token usage. All 380 request hashes matched before the corresponding replies were supplied. All 51 episodes reproduced the recorded reward fields, including 25 valid submissions and 26 missing ones. This checks how the runners handle identical replies. It adds no independent model runs and does not resolve the coverage gap. Join the replay records to the Harbor rows of the [trial ledger](validation/native-trials.csv) by task and round (`round-1` corresponds to `1`).

### Cohort and reproduction

The [frozen selection](src/geoprobe/parity-selection.json) takes the lowest SHA-256 of `geoprobe-parity-v1:sample_id` within each (benchmark, task family) stratum. The 17 tasks cover ten protocols, four pose families and five reference families. Selection used no outcomes. The [plan](parity_plan.json) separates the five-task pilot from all formal rounds.

The [adapter under test](https://github.com/Yizhao111/harbor-index-adapters/tree/908180cb9835e24c37a8cd8b236fc754c0d5c192/src/geoprobe) used the pinned Arena Python loop on both sides with unchanged prompts and images. Both sides ran serially on Linux Docker as a non-root user with required bubblewrap isolation. A per-episode TLS relay sent requests to 2077AI. The service returned `claude-haiku-4-5` without a dated snapshot. Temperature was 0 with limits of 4,096 output tokens per response, 120,000 total tokens, 12 turns and 900 seconds per episode. Each episode had a single attempt with no model retries. Harbor deferred grading to its private verifier.

[Adapter PR #63](https://github.com/harbor-index/adapters/pull/63) supersedes [framework PR #145](https://github.com/harbor-framework/adapters/pull/145). The standard CLI generalization check remains open. The dataset and Hugging Face artifact PRs are pending.

The configs `run_geoprobe_sanity.yaml` and `run_geoprobe_parity.yaml` target the frozen subsets and default to the no-cost oracle agent. [Original-side reproduction notes](https://github.com/Yizhao111/geoprobe-parity/blob/harbor-geoprobe-parity/docs/harbor-geoprobe-parity.md) accompany the upstream fork; its benchmark code remains pinned and unchanged.

The original-side command, from the pinned Arena checkout with the complete GeoProbe data:

```bash
python scripts/run_w1_native_case.py \
  --benchmark vlm_motion_fixed --sample-id vlm_motion_fixed__pair0000 \
  --data-root /path/to/frozen/data \
  --executor openai-compatible --model EXACT_NATIVE_MODEL_ID \
  --repl-sandbox required \
  --max-agent-iterations 12 --max-total-tokens 120000 \
  --max-agent-attempts 1 --llm-num-retries 0 \
  --output /path/to/original-result.json
```

Harbor side, using the same endpoint, native model ID, and upstream `LLM_*` settings through explicit agent environment forwarding:

```bash
uv run --extra evaluation harbor run -c run_geoprobe.yaml \
  -a geoprobe.agent:GeoProbeNativeAgent -m EXACT_NATIVE_MODEL_ID \
  --allow-agent-host APPROVED_MODEL_HOST \
  --ae "LLM_API_KEY=$LLM_API_KEY" --ae "LLM_BASE_URL=$LLM_BASE_URL" \
  --ae "LLM_TEMPERATURE=$LLM_TEMPERATURE" --ae "LLM_MAX_TOKENS=$LLM_MAX_TOKENS"
```

Use only the approved model endpoint hostname (without scheme, port or path) for `APPROVED_MODEL_HOST`. Generated tasks restrict agent-phase network access by default and keep the separate verifier offline. Record the actual configuration and secret-free native traces. Original-side scores must use the same per-field valid denominators and coverage reporting as `metric.py`. The recorded runs used a local TLS relay in front of the model endpoint. The commands below use direct endpoint access.

### Run and summarize paired native trials

After the team confirms the model and budget, set `LLM_API_KEY`, `LLM_BASE_URL`, and the provider's `LLM_INPUT_COST_PER_MILLION` and `LLM_OUTPUT_COST_PER_MILLION` in your shell. Keep run folders private because they contain native traces and scoring artifacts. The Harbor job config references the key by environment variable.

```bash
uv run --locked --extra evaluation python scripts/run_native_parity.py run \
  --stage sanity --data /path/to/frozen/data --tasks datasets/geoprobe-sanity \
  --output /path/to/private/paired-runs --model APPROVED_MODEL_ID --pause-at APPROVED_USD
```

The command previews the frozen task IDs and settings. Add `--execute` to run the selected stage. Check the paired sanity results before running `round-1` with `datasets/geoprobe-parity`. Inspect both sides of that round before starting `round-2` and `round-3` separately. Each stage records its model, settings, tasks and attempts, and refuses to overwrite a prior stage. A halt preserves the attempt folder for diagnosis. Paid stages require upstream's `required` REPL sandbox and a successful Docker bubblewrap preflight, with both sides recording effective isolation. Provider-reported usage, cost and all transport accounting are required; estimated or unavailable usage stops the cohort. The optional `--docker-network` shares an existing local Docker network between both runners.

```bash
uv run --locked --extra evaluation python scripts/run_native_parity.py summarize \
  /path/to/private/paired-runs
```

The summary requires all three real-model rounds. For each protocol it reports the native primary metric and submission coverage, the scores and denominators per run, mean ± sample SEM, and whether the ranges overlap. Missing scores stay null. The spending threshold uses estimated API usage accrued after each completed episode, so the provider's spending limit still applies.

To exercise both runners with zero paid calls, use `--stage sanity --fixture --execute` and a fresh output directory. The isolated fixture asks for observation, validates the image hashes, and returns a reference submission. On 2026-12-17 all [five paired fixture tasks](validation/offline-native-pairs.json) matched in the original Docker runner and the full Harbor job with its separate verifier, before the phase-allowlist change. For this offline fixture only, the driver uses a task copy with the same source artifacts and an internal Docker network rather than Harbor's dynamic network policies; the separate verifier retains its `network_mode: none` Compose setting. On 2026-12-21 a [single-case paired smoke check](validation/offline-isolated-smoke.json) confirmed identical reward keys and values using this arrangement. The fixture accepts an existing internal network via `--docker-network`, or a temporary internal network via `--docker-subnet` when the default address pools are full.

## Notes & Caveats

- **Continuous-score contract:** 96 cases have no native binary pass gate. Error optimum is zero. This implementation emits native float metrics without a synthetic 0/1 score. Maintainers must confirm this oracle convention and the final reporting policy before acceptance; the guide's generic “100% reward” language does not define GeoProbe's error metrics.
- **Aggregation:** each metric is averaged only over valid results where that field exists, within its native protocol. Every output includes the field count and protocol valid fraction. Missing trials are counted separately. Invalid submissions do not become zero-error predictions, and selective validity must not be mistaken for complete benchmark performance. Centimeters, degrees, percentages, and ratios are never averaged together.
- **Failure classification:** native code-turn/token exhaustion and execution-stage failures produce an invalid/missing answer with zero submission coverage, without inventing a numeric error. Runtime setup and model-transport failures remain infrastructure exceptions. Their original reports are retained for any recovery; genuine scored failures must not be retried for a better answer.
- **Licensing:** code is MIT, with upstream notices retained. The pinned dataset card explicitly says the code license does not automatically license the project-authored GeoProbe assets. The adapter downloads assets on demand for local use; asset redistribution/public dataset upload remains pending explicit upstream terms.
- **Prompt treatments:** the standard file-output instruction wraps the original question. The custom native agent uses the original W1 question formatting, primitive cards, and author loop instead of the generic Harbor file-agent prompt. Any standard-agent comparison needs a symmetric original-side condition.
- **Environment:** no upstream scoring or task bug has been patched. The post-submission deferral is the only native-loop hook. Live paired runs require the upstream `repl-sandbox=required` option because the original session uses the private reference catalog. The offline fixture and probe may use the upstream `auto` option inside an internal network. If Docker prohibits bubblewrap, live runs must wait for a compatible backend or an agreed isolated original scoring arrangement. The outer process watchdogs provide startup and log-transfer headroom above the shared upstream 900-second episode budget; any wrapper-level timeout is retained as an exceptional attempt.
- **Backend compatibility:** the canonical tasks require Harbor phase-network enforcement. The local Docker Desktop kernel tested on 2026-12-21 lacks `CONFIG_NFT_FIB_INET`; Harbor rejected the allowlist during environment setup, and upstream's bubblewrap namespace probe also failed. The December 29 runs used a Linux VM that supports both. The offline fixture uses the explicit internal-network path described above.
- **Validation scope:** reference answers establish annotation-to-scorer consistency. Docker oracle checks establish task packaging, artifact transfer, and scoring. The offline fake provider checks two-turn image delivery. None establishes model-level parity or a published benchmark result.

### Validation update, 2026-12-27

The [terminal screenshot](validation/oracle-terminal.png) shows the [audit command](validation/oracle-terminal.sh) and its [output](validation/oracle-terminal.txt). This was a fresh audit of the retained Harbor Docker jobs in a Linux xterm session on Xvfb. All 168 scored cases passed the native checks. The original infrastructure failure and its separate recovery remain in the records.

The real-model pilot used a Linux Docker VM with a required bubblewrap sandbox, restricted networking and a local TLS relay. The original runner produced 3/5 valid submissions and Harbor produced 4/5. Three episodes exhausted the 12-turn limit. We kept those attempts as missing submissions. Independent rescoring matched the recorded rewards and missing-answer handling. These numbers measure submission validity, not accuracy. A partial exploratory Sonnet run is excluded.

A separate, offline check replayed reference responses on all 17 proposed tasks through the two Docker entry points. It checked 27 image attachments per side in the expected order and reproduced all native rewards. This check used a shared runtime image and did not exercise Harbor orchestration.

### Local validation, 2026-11-23

The sanitized [oracle summary](validation/oracle-summary.json) and [169-attempt ledger](validation/oracle-attempts.json) record the 168 scored tasks and one retained infrastructure failure. The ledger includes hashes of original result/metric/reward files; complete job folders are retained locally pending artifact-upload coordination. These files contain neither source images nor reference answers. They are oracle evidence, not parity results.

On 2026-12-18 and again on 2026-12-21, the stricter task-identity, reward-consistency and recovery audit was run against these same retained Docker job records. All 168 scored tasks matched their expected sample IDs and native-derived and Harbor reward keys/values, and the aggregate was unchanged. No exceptional attempt with a recorded reward was discarded. The oracle summary includes the consistency counts and tolerances.

The 2026-12-21 re-audit is available as a [rendered CLI output image](validation/oracle-cli-output.png), with the [actual captured transcript](validation/oracle-cli-output.txt) and [command/hash provenance](validation/oracle-cli-output-provenance.json). This is a text rendering of a successful audit command, not a native terminal-window screenshot or a new Docker/model run. Maintainer acceptance of this alternative visual evidence is pending.

- All 168 distinct tasks completed Harbor/Docker oracle replay at their native primary-metric optimum; no missing cases or scoring failures. One Docker-daemon outage was recovered in a separate, identical oracle task, with the original failed attempt retained.
- Thirteen local tests passed, including all 168 reference answers, malformed submissions, sparse metric denominators, source-file checksums, isolation, deterministic generation, and native failure classification.
- The native agent completed a full Harbor trial against a local fake provider: observe/yield, exactly two image attachments with matching JPEG bytes/order, submit, artifact transfer, and independent grading. This used no paid model.
- The final grader, oracle, verifier configuration, and metric match the executed oracle cohort in 3,193 file comparisons. Native failure-classification changes were tested separately because the oracle agent does not run that loop.
- Wheel/source-distribution builds and `git diff --check` passed. The initial structural check predated the paired model runs.

On 2026-11-29, 15 tests passed after adding frozen-split support. The new tests check coverage of every protocol/family, outcome-independent selection, and rejection of out-of-split task IDs. Local generation produced exactly 17 parity tasks and five sanity tasks. No scoring, prompt, native-loop, or verifier semantics changed; the original full-cohort oracle evidence remains separate from these selection checks.

## Installation / Prerequisites

- Python 3.12+, uv, and a running Docker daemon.
- Roughly 82 MiB for the downloaded GeoProbe closure and 166 MiB for generated tasks (before container images and run logs).
- Network during initial data download and Docker image build. The private verifier is offline.
- Native model experiments additionally need an explicitly configured OpenAI-compatible multimodal endpoint and model; oracle generation needs no credentials.

```bash
uv sync --extra evaluation --extra test
uv run --extra test python -m pytest tests --data-root /path/to/frozen/data -q
```

## Troubleshooting

- **Checksum failure:** restore the pinned receipt/catalog/image; do not change the expected hash to accept a different release.
- **Missing answer:** inspect the native report and episode logs. The verifier records an invalid submission rather than substituting a numeric zero error.
- **Wrong aggregate:** use `run_geoprobe.yaml` with its explicit custom metric; generic mean aggregation is not valid for sparse fields.
- **Docker address pool exhausted:** use a local validation network or free networks you own. Do not prune unrelated Docker state. The verifier already uses `network_mode: none`.
- **CLI parity differs:** compare the exact prompts, image bytes/order, model backend, limits, and Python sandbox backend first. Merely selecting a model named Codex on both sides is insufficient.

## Citation

Huang et al., *Are Frontier VLM Agents Ready to Be Robot Generalists? An Empirical Study with the Embodied Agent Arena*, 2026. [arXiv:2610.00854v3](https://arxiv.org/abs/2610.00854v3). The source citation metadata is in the pinned Arena repository's `CITATION.cff`.

```bibtex
@article{huang2026frontier,
  title={Are Frontier VLM Agents Ready to Be Robot Generalists? An Empirical Study with the Embodied Agent Arena},
  author={Huang, Haojian and Zhao, Pukun and Li, Zexi and Zhang, Yehang and Wei, Yangkai and Li, Wenqian and Yang, Han and Zhou, Kaiwen and Chen, Ying-Cong and Li, Yinchuan},
  journal={arXiv preprint arXiv:2610.00854},
  year={2026}
}
```

## Authors & Contributions

Benchmark authors: Haojian Huang, Pukun Zhao, Zexi Li, Yehang Zhang, Yangkai Wei, Wenqian Li, Han Yang, Kaiwen Zhou, Ying-Cong Chen, and Yinchuan Li.

Adapter contributor: Yizhao Chen (`545114583@qq.com`). Task author metadata credits the original benchmark authors. Source code provenance and checksums accompany the vendored scoring modules.
