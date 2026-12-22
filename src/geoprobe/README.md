# GeoProbe → Harbor Adapter

## Overview

This adapter converts all 168 GeoProbe queries from Embodied Agent Arena into Harbor tasks. Each task presents fixed RGB evidence and requests a structured geometric answer. Scoring is deterministic and offline; no robot simulator, GPU, or LLM judge is required by the task environment or verifier.

Status: work in progress, not ready for final acceptance. No model parity has been performed. See Notes & Caveats for the continuous-score acceptance and asset-licensing questions.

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

`--task-ids` accepts upstream sample IDs or sanitized directory names within the selected split. Unknown/out-of-split IDs and corrupt assets fail before tasks are written. Existing directories are refused unless `--overwrite` is supplied and they contain this adapter's source marker. `full` is the default split (168 tasks); the proposed `parity` and `sanity` splits contain 17 and 5 tasks. Their availability for local generation does not constitute team approval of model runs.

## Comparison with Original Benchmark (Parity)

Not run. `parity_experiment.json` is intentionally empty; the repository validator will report its unmet parity requirement. Oracle checks and fake-provider transport checks must not be reported as model parity.

Adapter tracking: [v2.0 WIP PR #63](https://github.com/harbor-index/adapters/pull/63), superseding [historical framework PR #145](https://github.com/harbor-framework/adapters/pull/145). Dataset-registration and Hugging Face parity PRs have not been opened yet. The v2.0 contribution follows the destination specified by the current project website; the earlier draft remains linked for provenance.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |

Before incurring model costs, agree the model's exact identifier, backend/version, temperature, per-response cap, reasoning configuration, episode limits, task selection, and repeat count with the Harbor team. Follow the contract's symmetric order: 5–10-task sanity on both sides, one full run on both sides, then at least two matched runs per side (three preferred). Report raw per-run arrays and mean ± sample SEM for each native metric.

### Proposed experiment, 2026-11-29 — not yet approved or run

The complete [plan](parity_plan.json) and frozen [selection manifest](src/geoprobe/parity-selection.json) are committed. The 17-task subset covers every `(benchmark, task_family)` stratum: each stratum selects the sample with the minimum SHA-256 of `geoprobe-parity-v1:sample_id`. This rule uses no answers or outcome scores. It covers all ten protocols, the four pose families, and five reference families. The five-task sanity subset covers motion, intrinsics, mixed pose, sparse depth, and categorical comparison. Do not change the cohort after observing model outcomes.

Native parity proposes `gpt-4.1-mini-2025-04-14` through the same OpenAI-compatible endpoint on both sides: temperature 0, 4,096 output tokens per response, native 120,000 total tokens / 12 turns / 900 seconds, one attempt, zero model retries, concurrency 1. This dated multimodal snapshot is deprecated with an official shutdown scheduled for 2027-01-14; team endpoint availability must be confirmed. If another model is required, record a new approved configuration before either side runs. Official [model/pricing](https://developers.openai.com/api/docs/models/gpt-4.1-mini) and [deprecation](https://developers.openai.com/api/docs/deprecations) references were checked on 2026-11-29.

Run order: five sanity tasks on each side, then round 1 of all 17 tasks on each side; inspect both sides before rounds 2 and 3. This is 112 native episodes, including sanity. The requested native API allowance is $30, pausing at $25 measured spend or any unknown usage. A conservative token-budget estimate at public list rates is $22.24 (112 × 124,096 tokens × $1.60/M); this is an estimate, not an enforced billing cap or a quote for the team endpoint. Confirm actual rates, provider-side limits, and usage reporting before launch.

As a separate Scenario-3 generalization condition, propose `codex@0.172.0` with `gpt-5.4-mini-2026-03-17`, reasoning low, on the five sanity tasks once in Harbor, with a separate $10 allowance and an $8 pause threshold. This is not native parity, and its endpoint/integration has not been validated. Ask maintainers whether a separate demonstration is sufficient or matched original-side CLI parity is also required. The combined API request is $40; no paid run is authorized by these files alone. Docker has been validated locally; whether Daytona is mandatory and compatible remains a team decision.

Record each side/task/repetition/configuration and original artifact path. Pause on mismatched image transport, missing usage, infrastructure failures, or configuration changes. Preserve genuine failures and all infrastructure attempts; do not automatically retry for better scores. Report each native metric with validity and field counts, three raw run scores, mean ± sample SEM, and range overlap. Paired MSE may be reported only within one native metric/unit. Undefined metrics stay missing and cannot establish parity.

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

Use only the approved model endpoint hostname (without scheme, port or path) for `APPROVED_MODEL_HOST`. Generated tasks restrict agent-phase network access by default and keep the separate verifier offline. Record the actual configuration and secret-free native traces. Original-side scores must use the same per-field valid denominators and coverage reporting as `metric.py`. These are reproduction entry points, not an approved parity plan or a claim that the API model has been tested.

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
- **Backend compatibility:** the canonical tasks require Harbor phase-network enforcement. The local Docker Desktop kernel tested on 2026-12-21 lacks `CONFIG_NFT_FIB_INET`; Harbor rejected the allowlist during environment setup, and upstream's bubblewrap namespace probe also failed. A backend that supports both is required for the current live plan. The offline fixture uses the explicit internal-network path described above.
- **Validation scope:** reference answers establish annotation-to-scorer consistency. Docker oracle checks establish task packaging, artifact transfer, and scoring. The offline fake provider checks two-turn image delivery. None establishes model-level parity or a published benchmark result.

### Local validation, 2026-11-23

The sanitized [oracle summary](validation/oracle-summary.json) and [169-attempt ledger](validation/oracle-attempts.json) record the 168 scored tasks and one retained infrastructure failure. The ledger includes hashes of original result/metric/reward files; complete job folders are retained locally pending artifact-upload coordination. These files contain neither source images nor reference answers. They are oracle evidence, not parity results.

On 2026-12-18 and again on 2026-12-21, the stricter task-identity, reward-consistency and recovery audit was run against these same retained Docker job records. All 168 scored tasks matched their expected sample IDs and native-derived and Harbor reward keys/values, and the aggregate was unchanged. No exceptional attempt with a recorded reward was discarded. The oracle summary includes the consistency counts and tolerances.

The 2026-12-21 re-audit is available as a [rendered CLI output image](validation/oracle-cli-output.png), with the [actual captured transcript](validation/oracle-cli-output.txt) and [command/hash provenance](validation/oracle-cli-output-provenance.json). This is a text rendering of a successful audit command, not a native terminal-window screenshot or a new Docker/model run. Maintainer acceptance of this alternative visual evidence is pending.

- All 168 distinct tasks completed Harbor/Docker oracle replay at their native primary-metric optimum; no missing cases or scoring failures. One Docker-daemon outage was recovered in a separate, identical oracle task, with the original failed attempt retained.
- Thirteen local tests passed, including all 168 reference answers, malformed submissions, sparse metric denominators, source-file checksums, isolation, deterministic generation, and native failure classification.
- The native agent completed a full Harbor trial against a local fake provider: observe/yield, exactly two image attachments with matching JPEG bytes/order, submit, artifact transfer, and independent grading. This used no paid model.
- The final grader, oracle, verifier configuration, and metric match the executed oracle cohort in 3,193 file comparisons. Native failure-classification changes were tested separately because the oracle agent does not run that loop.
- Wheel/source-distribution builds and `git diff --check` passed. The source-only structural validator has 30 passing checks; its remaining error and warning concern the intentionally absent real parity results.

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
