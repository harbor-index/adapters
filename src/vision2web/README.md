# Vision2Web Adapter

## Overview

**Draft.** Each Vision2Web project becomes one Harbor task. Its workflows are internal verification steps. Harbor 0.28.0 parsed [all 193 generated tasks](validation/all-193.json), covering 100 static pages, 66 interactive frontends and 27 full-stack websites.

We replayed [three fixed websites](validation/paired-runs.md#reference-checks) on both harnesses with live judges. The [ten-site comparison](#comparison-with-original-benchmark-parity) has three complete paired rounds. Review of the comparison and oracle coverage is pending.

[Benchmark](https://github.com/zai-org/Vision2Web/tree/d80a4a3d0ea7326541ad87314294269a633789e4), [task data](https://huggingface.co/datasets/zai-org/Vision2Web/tree/8f03299d92b9bd852e93852d0c21e8a4848ab661), [paper](https://arxiv.org/abs/2603.26648).

## What is Vision2Web?

A coding agent receives a visual brief, implements a website, and delivers code plus `/workspace/start.sh`. Evaluation restarts that website in a fresh environment at `http://localhost:3000`.

L1 tests whether a page matches the design at different screen sizes. L2 adds interactions. L3 also requires a working backend and initialized data.

| Level | Input to the coding agent | Expected output | Verification |
|---|---|---|---|
| **L1 · 100 static pages** | Desktop, tablet and mobile prototype images plus assets | A runnable responsive page | A visual model compares each viewport capture with its prototype |
| **L2 · 66 interactive frontends** | Multiple prototypes, assets and `prompt.txt` | Connected pages with working interactions, optionally using mock data | A GUI agent follows workflows and a visual model grades captured page states |
| **L3 · 27 full-stack websites** | Prototypes, assets and `prd.md` | A working frontend, backend and initialized data, reproducible from `start.sh` | The same two judges inspect business workflows and visual fidelity |

For example, **RecipeCloud** asks for a responsive account page. **Anomali** adds navigation among product and resource pages. **Film Movement** adds a film/DVD catalog with backend data and state. There are 918 prototype images and 1,255 scored functional cases across the benchmark.

```mermaid
flowchart LR
    A["Prototype images + assets + requirements"] --> B["Coding agent builds the website"]
    B --> C["Code + start.sh"]
    C --> D["Fresh verifier: deploy on port 3000"]
    W["Hidden workflow"] --> E["GUI judge: browser actions"]
    D -->|L2 / L3| E
    D -->|L1| S["Direct browser capture"]
    E --> F["Functional verdicts + screenshots"]
    F --> G["Visual judge compares with prototypes"]
    S --> G
    P["Trusted prototype images"] --> G
    F --> H["Functional score"]
    G --> I["Visual score"]
```

After generation, an interaction judge tests workflows and a visual judge scores screenshots. The table shows the upstream defaults. The [reported comparison](#comparison-with-original-benchmark-parity) used separate sessions of the same Haiku model for coding and interaction checks.

| Role | Default model / tool | Recorded settings |
|---|---|---|
| GUI / functional judge | `claude-sonnet-4-5-20250929` through Claude Code + Playwright CLI | Claude Code 2.1.221, high effort, 64,000 output tokens and a 200,000-token compaction window |
| Visual judge | `gemini-3-pro-preview` through an OpenAI-compatible endpoint | 64,000 max output tokens. The visual call omits temperature, top-p and seed. |

The GUI judge reports Pass/Fail/Blocked for workflow validations. The visual prompt requests block scores of 0, 0.25, 0.5, 0.75 or 1 with reasons. As in the upstream average, valid fractional scores between those marks also count. This measures resemblance to a supplied design, but model judgments can vary.

Within each level, upstream pools per-prototype visual scores and scored functional cases. L1 uses visual scores alone. L2 and L3 each average their visual and functional scores. **Overall weights the three levels equally.** Use [the aggregator](tools/aggregate.py) to preserve the original denominators.

## Adapter Features

- Pinned 193-project catalog, dataset archive SHA-256 checks and upstream Python-file hashes.
- Stable task names and fixed selections for reference replays, the coding pilot and the parity comparison.
- Byte-identical upstream coding instructions. Workflows and trusted prototypes stay in the separate verifier.
- Original functional prompt generation, VLM comparison and result analysis are reused from the verified upstream snapshot.
- ARM64 uses Playwright Chromium. AMD64 uses the upstream Google Chrome installation.
- Reference candidates go through the same judges as generated websites.
- Explicit model-grading opt-in. Capture-only mode writes diagnostics and **no reward**.

The website runs as an unprivileged user without judge credentials. The verifier keeps judge outputs separate from the submission. The [original runner](tools/run_original.py) uses the same site user and judge working directory for the coding comparison.

## Generated Task Structure

```text
vision2web-website-filmmovement/
├── task.toml
├── instruction.md
├── provenance.json
├── environment/
│   ├── Dockerfile
│   └── input/                 # prototypes, resources, PRD or prompt
├── solution/
│   ├── solve.sh
│   └── reference/             # optional candidate website
└── tests/
    ├── Dockerfile
    ├── test.sh
    ├── verify.py
    ├── metrics.py
    ├── task.json
    ├── data/                  # hidden workflow + trusted prototypes
    └── upstream/              # verified upstream Python source
```

Missing reference candidates fail explicitly. A supplied candidate is not automatically a validated oracle.

## Run Evaluation / Harness

**Registry publication is pending.** After registration, the intended dataset name is `zai-org/vision2web`. Use local paths for this draft.

From `src/vision2web`, build the shared Docker image once. Use separate Python environments for the adapter, Harbor 0.28.0 and the upstream benchmark as described in [runtime setup](validation/paired-runs.md#running-the-comparison).

```bash
docker build -t vision2web-sandbox:d80a4a3-arm64-browser -f docker/Dockerfile docker
```

The [reference YAML](run_vision2web.yaml) runs the oracle agent on `datasets/vision2web`. Generate that directory with `--reference-dir` first. Each selected project needs a runnable website. The oracle copies the candidate into the workspace and the verifier scores it with the real judges.

Provide `VISION2WEB_VISUAL_API_KEY` and `VISION2WEB_VISUAL_BASE_URL` at every level. Use an OpenAI-compatible endpoint including `/v1`. For L2 and L3, provide `VISION2WEB_FUNCTIONAL_API_KEY` and an Anthropic-compatible `VISION2WEB_FUNCTIONAL_BASE_URL` on both harnesses. Keep credentials in runtime environment variables.

To use the judges from the ten-site comparison, explicitly override the released model IDs. After [staging the references](#usage-create-task-directories), run this command from the adapter directory. It makes paid judge calls for every task in the directory.

```bash
export VISION2WEB_ENABLE_MODEL_GRADING=1
export VISION2WEB_FUNCTIONAL_MODEL=claude-haiku-5-5
export VISION2WEB_VISUAL_MODEL=gemini-3.1-pro-preview
harbor run -c run_vision2web.yaml
```

To test deployment and capture without judge calls, run the following command on a generated task with a candidate.

```bash
uv run python tools/capture.py /path/to/generated/task --output-dir /tmp/vision2web-capture
```

This captures only initial visual nodes that do not require GUI actions. It does not simulate missing workflow steps, call a judge or produce a benchmark reward.

## Usage: Create Task Directories

Start at the repository root. Set `DATA`, `UPSTREAM` and `TASKS` to absolute paths for the dataset, pinned checkout and generated tasks. Use a case-sensitive filesystem for both the extracted data and the generated tasks. Home Instead includes two assets whose names differ only by case. The full download is about 4.11 GB compressed.

```bash
cd src/vision2web
uv sync --frozen --group dev
uv run vision2web --list
uv run vision2web --download --dataset-dir "$DATA" --upstream-dir "$UPSTREAM" --output-dir "$TASKS"
```

The command generates all 193 tasks without reference solutions. With an existing checkout and dataset, omit `--download`. To stage the three public references for the oracle YAML, use fresh output directories in the adapter directory.

```bash
uv run python tools/fetch_references.py --split references --output-dir candidates
uv run vision2web --split references --dataset-dir "$DATA" --upstream-dir "$UPSTREAM" \
  --reference-dir candidates --memory-mb 3072 --output-dir datasets/vision2web
```

Inputs and reference exports use the layout `<root>/<webpage|frontend|website>/<task>/`. For all 193 candidates, change both `--split references` arguments to `--split full`. Use `--list` with any selection to inspect IDs without generating tasks.

| `--split` | L1 / L2 / L3 | Purpose |
|---|---|---|
| `full` (default) | 100 / 66 / 27 | All tasks. Use `webpage`, `frontend` or `website` for one level. |
| `references` | 1 / 1 / 1 | Replay RecipeCloud, Anomali and Film Movement. |
| `pilot` | 2 / 2 / 1 | Reproduce the [five-site pilot](validation/haiku-pilot.md). |
| `parity` or `historical-10` | 5 / 4 / 1 | Generate the [ten-project sample](src/vision2web/data/parity_subset.json), including all five pilot sites. |

## Comparison with Original Benchmark (Parity)

**Three paired rounds complete.** The [fixed ten-site sample](validation/paired-runs.md#sample) covers 5.18% of the full benchmark. It includes five static pages, four interactive frontends and one full-stack website. We retained the five pilot sites and filled the remaining slots with the shortest public build times in each level of the original pool. All ten IDs were fixed before these Haiku experiments. The [original PR](https://github.com/harbor-index/adapters/pull/18) proposed 19 projects. Acceptance of the revised scope, models and oracle evidence is pending.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| claude-code@2.1.221 | claude-haiku-5-5 | Overall (0–1) | 3 per side | 10/193 (5.18%) | 0.640848 ± 0.051565 | 0.542184 ± 0.063567 |

The observed ranges overlap on this sample (original 0.549483 to 0.727959, Harbor 0.456469 to 0.666355). Task-mean MSE was 0.02805259. See the [recorded runs](parity_experiment.json), [project breakdown](validation/haiku-parity.md) and [five-site pilot](validation/haiku-pilot.md). The original runs used the [upstream checkout](https://github.com/zai-org/Vision2Web/tree/d80a4a3d0ea7326541ad87314294269a633789e4) and the adapter's native launcher. [Dataset registration](https://github.com/harbor-framework/harbor-datasets/pull/423) is pending. [Evidence PR](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/16) · [Parity results](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/826a2e75d5176b21eec3f4895ef847f39b8c2621/adapters/vision2web) · [Oracle checks](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/826a2e75d5176b21eec3f4895ef847f39b8c2621/adapters/vision2web/oracle)

The comparison cost an estimated USD 99.63, including 16 interrupted attempts. Four deployments failed and scored zero. The mean difference was -0.098664 (Harbor minus original). Scenario contributed -0.133149 and the other nine sites together contributed +0.034485. Scenario carries one third of Overall as the only L3 task. Two Harbor submissions for this site failed to start.

The earlier [DeepSeek attempts](validation/paired-runs.md#interrupted-builds-and-valid-zeros), model-selection probes, fixed-site replays and blank-page checks are separate from this comparison.

Each harness builds a fresh site from the same instructions for every project in every round. Each side has 47 design checkpoints and 56 functional checks per round. Three paired rounds give 30 pairs and 60 independent builds.

Follow the [paired launch and collection commands](validation/paired-runs.md#running-the-comparison) with the [upstream checkout](https://github.com/zai-org/Vision2Web/tree/d80a4a3d0ea7326541ad87314294269a633789e4), [original runner](tools/run_original.py) and [Harbor configuration](run_vision2web_parity.yaml). The coding agent needs `ANTHROPIC_BASE_URL` and `ANTHROPIC_AUTH_TOKEN` in addition to the judge settings. Omit `--candidate-dir` for coding runs. Both harnesses use Haiku 5.5 for GUI workflows and Gemini 3.1 Pro Preview for visual comparisons.

Summarize one round of ten pairs after collecting both sides. For interrupted grading, supply the [native evidence](validation/paired-runs.md#auditing-a-native-scoring-recovery) or [Harbor evidence](validation/paired-runs.md#auditing-a-harbor-verifier-retry) when applicable. Each build counts once.

```bash
uv run python tools/parity_summary.py --split parity --original jobs/native-1 --harbor jobs/harbor-1
```

For all three rounds, the [summary tool](tools/parity_summary.py) reports the raw Overall scores, their mean and sample SEM, and whether the observed score ranges overlap. For MSE, average each project's rewards over the three rounds on each side, square the difference between those two means, then average over the ten projects. Real deployment failures count as zero. Missing evidence and transport failures require investigation.

## Notes & Caveats

- **Oracle coverage.** [All 193 public reference sites started](validation/all-193.json) on ARM64 Docker. The verifier captured 397 initial screenshots without calling any models. [Three fixed sites](validation/paired-runs.md#reference-checks) have paired judge results. We also graded [five public submissions and three blank pages](validation/haiku-parity.md#additional-harbor-oracle-checks) on Harbor. The [193-site check](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/826a2e75d5176b21eec3f4895ef847f39b8c2621/adapters/vision2web/oracle) awards no oracle credit.
- **Workflow coverage.** [919 screenshots are requested for 918 designs](validation/paired-runs.md#workflow-checks). The `1daycloud` workflow asks for a Company screenshot. It has no matching design or functional validations, so this action contributes to neither score. The verifier also quotes the screenshot path containing a space in `fsb`. See [site and judge failures](validation/paired-runs.md#site-and-judge-failures) and [MakeShift image transport](validation/paired-runs.md#makeshift-image-transport).
- **Reference scores.** In the [current Haiku calibration](validation/paired-runs.md#reference-checks) the two GUI agents agreed on 24 of 25 verdicts. The visual scores differed on 11 of 12 byte-identical image pairs. The [earlier Sonnet calibration](validation/reference-checks.json) had 25 of 25 matching GUI verdicts. Both calibrations used the same three projects. Each is a separate check of judge variability.
- **Models.** The [paper](https://arxiv.org/html/2603.26648v1) used GLM-4.6V for GUI checks. The released code defaults to Sonnet 4.5. Our earlier controls used Sonnet 4.6. The coding comparison uses `claude-haiku-5-5` with low effort for coding and upstream high effort for GUI checks. For visual scoring it uses `gemini-3.1-pro-preview` in place of Gemini 3 Pro Preview. The gateway returns aliases without immutable snapshot IDs. The comparison cannot establish agreement with Table 3 of the paper.
- **Deployment permissions.** The release starts websites as root. Both comparison harnesses run them as UID 1000 with a writable npm prefix to protect the judges and results. In [cross-deployment checks](validation/paired-runs.md#deployment-diagnostic), the first original Foerster Group site and first Harbor Scenario submission each required `sudo` under both launchers. Both served HTTP 200 under the upstream root setting. The comparison retains deployment zeros. The startup checks give no information about potential judge scores.
- **Known candidate defects.** RecipeCloud adds CAPTCHA/cookie UI absent from its prototype. Anomali's scroll-reveal blocks are hidden in an initial full-page screenshot. A Film Movement submission omits `src/data` and fails seeding. We retain the observations in the validation notes.
- **ARM evidence is limited.** A controlled fixed-site experiment matched 18 image pairs across native ARM and locally emulated amd64, and a separate Harbor plumbing fixture matched six image pairs. Live model runs on native x86 hardware remain untested.
- **Runtime limits.** The generator defaults to 8 GiB. The coding comparison sets 2 CPUs and 3,072 MiB per container on both sides, with 86,400 seconds each for generation and grading (`--memory-mb 3072 --timeout 86400`). Both builders use a 200,000-token context window, 64,000 output tokens and `API_TIMEOUT_MS=720000`. [Swap allowances differ](validation/paired-runs.md#docker-resource-limits). Elapsed times serve only for scheduling. The [pilot exclusions](validation/paired-runs.md#pilot-memory-incident) identify infrastructure interruptions separately from website failures.
- **Network and data leakage.** The agent has network access as in the released harness. The local generation environment excludes the workflow and verifier. Public copies of workflows and completed sites remain available in the [dataset](https://huggingface.co/datasets/zai-org/Vision2Web) and [leaderboard](https://huggingface.co/datasets/zai-org/Vision2Web-Leaderboard). We inspect recorded tool inputs and submitted sources for reference use. These records cannot rule out every network request.
- **Runtime reproducibility.** Some Docker build dependencies float. Record the shared image ID and CLI, browser and font versions. The local Node 20 runtime differs from the declared requirement of the pinned Claude package.
- **Publication is pending.** Upstream license labels differ between its dataset header and README. No generated datasets, website implementations or prototype images are included in this adapter PR. Clarify terms before redistribution or registration.

## Installation / Prerequisites

Python 3.12+, uv, Git and Docker. The adapter is an independent uv project. Task generation uses the standard library. Generated verifiers install the SDK dependencies in their own image.

```bash
uv run pytest -q
VISION2WEB_TEST_UPSTREAM=/path/to/Vision2Web VISION2WEB_TEST_DATA=/path/to/datasets uv run pytest -q
uv run ruff check src tests tools
```

The second command enables real-input generation checks. The plain test suite skips that integration check when source/data paths are absent.

## Troubleshooting

- **Missing task data.** Use the complete pinned archives.
- **Upstream source mismatch.** Use the pinned revision. The generator checks Python file hashes.
- **Missing browser on ARM.** Rebuild the provided runtime and inspect the Playwright global executable configuration.
- **No reference candidate.** `solve.sh` fails until `--reference-dir` supplies one.
- **Model grading disabled.** Set the judge credentials before enabling model grading in the [evaluation instructions](#run-evaluation--harness).
- **Capture-only diagnostics.** Inspect `capture.json` and screenshots.
- **Missing runtime image.** Both Harbor configurations set `delete: true`. Verify that the shared base image is present before launching a new job.

## Citation

```bibtex
@misc{he2026vision2webhierarchicalbenchmarkvisual,
  title={Vision2Web: A Hierarchical Benchmark for Visual Website Development with Agent Verification},
  author={Zehai He and Wenyi Hong and Zhen Yang and Ziyang Pan and Mingdao Liu and Xiaotao Gu and Jie Tang},
  year={2026},
  eprint={2603.26648},
  archivePrefix={arXiv}
}
```

## Authors & Contributions

The Vision2Web team at Z.ai created the benchmark. Shuting Zhao (`stzoozz`) built the Harbor adapter.

The source benchmark, grading prompts, public candidate implementations and datasets retain their original attribution. This draft contributes Harbor packaging, generation, ARM browser configuration and local validation.
