# Vision2Web Adapter

## Overview

[Vision2Web](https://github.com/zai-org/Vision2Web/tree/d80a4a3d0ea7326541ad87314294269a633789e4) asks a coding agent to build a working website from design images and assets. Each of the [193 projects](validation/all-193.json) becomes one Harbor task. A separate verifier starts the site, takes screenshots and tests interactions.

[Generate tasks](#usage-create-task-directories) · [Check a site locally](#run-evaluation--harness) · [Parity results](#comparison-with-original-benchmark-parity) · [Paper](https://arxiv.org/abs/2603.26648)

## What is Vision2Web?

The agent submits the source code and `/workspace/start.sh`. The verifier runs that script in a fresh container and opens `http://localhost:3000`.

| Level | Projects | What the agent builds | Example |
|---|---:|---|---|
| L1 · Static page | 100 | A responsive page from desktop, tablet and mobile designs | RecipeCloud's account page |
| L2 · Interactive frontend | 66 | Interactions specified in `prompt.txt`, optionally using mock data | Anomali's product navigation |
| L3 · Full-stack website | 27 | A frontend, backend and initial data as specified in `prd.md` | Film Movement's catalog |

A visual judge compares screenshots with the designs. On L2 and L3, a GUI agent also follows hidden workflows. The full benchmark covers 918 designs and 1,255 functional checks.

The [scorer](src/vision2web/metrics.py) pools all designs and checks within each level. L1 uses the mean visual score. L2 and L3 give equal weight to visual quality and the functional pass rate. **Overall is the mean of the three level scores.**

## Adapter Features

- Checks the [dataset](https://huggingface.co/datasets/zai-org/Vision2Web/tree/8f03299d92b9bd852e93852d0c21e8a4848ab661) and upstream source against pinned hashes and preserves the original coding instructions.
- Keeps workflows and trusted copies of the designs in the verifier. The website runs without judge credentials.
- Evaluates submissions and reference sites with the same upstream GUI prompts, visual scorer and analyzer.

## Generated Task Structure

```text
vision2web-website-filmmovement/
├── task.toml
├── instruction.md
├── provenance.json
├── environment/
│   ├── Dockerfile
│   └── input/           # designs, assets and any written requirements
├── solution/
│   ├── solve.sh
│   └── reference/       # present only with --reference-dir
└── tests/
    ├── Dockerfile
    ├── test.sh
    ├── verify.py
    ├── metrics.py
    ├── task.json
    ├── data/            # workflow and trusted designs
    └── upstream/        # pinned evaluation code
```

## Run Evaluation / Harness

The [registry entry](https://github.com/harbor-framework/harbor-datasets/pull/423) for `zai-org/vision2web` is pending. Run the examples from `src/vision2web` using local tasks.

**Check a site without API keys.** [Prepare the three references](#usage-create-task-directories), then build the shared Docker image and capture RecipeCloud at all three screen sizes.

```bash
docker build -t vision2web-sandbox:d80a4a3-arm64-browser -f docker/Dockerfile docker
uv run python tools/capture.py datasets/vision2web/vision2web-webpage-recipecloud \
  --network none --output-dir jobs/recipecloud-capture
```

Expect `capture.json` and three PNGs. This check makes no model calls and writes no reward.

**Grade the references (paid).** The [oracle agent](run_vision2web.yaml) copies the supplied site into the workspace. The regular verifier grades every task in `datasets/vision2web`. Supply credentials through the environment.

| Judge | Environment variables | Endpoint |
|---|---|---|
| Visual · all levels | `VISION2WEB_VISUAL_API_KEY`, `VISION2WEB_VISUAL_BASE_URL` | OpenAI-compatible, including `/v1` |
| GUI · L2 and L3 | `VISION2WEB_FUNCTIONAL_API_KEY`, `VISION2WEB_FUNCTIONAL_BASE_URL` | Anthropic-compatible |

This command uses the parity judges and enables grading only for this run.

```bash
VISION2WEB_ENABLE_MODEL_GRADING=1 \
VISION2WEB_FUNCTIONAL_MODEL=claude-haiku-5-5 \
VISION2WEB_VISUAL_MODEL=gemini-3.1-pro-preview \
uvx --python 3.12 --from harbor==0.28.0 harbor run -c run_vision2web.yaml
```

## Usage: Create Task Directories

Use a **case-sensitive filesystem**. Two Home Instead filenames differ only in case. Listing the ten comparison IDs requires no dataset download.

```bash
uv sync --frozen --group dev
export DATA="$PWD/datasets/data"
export UPSTREAM="$PWD/datasets/upstream"
uv run vision2web --list --split parity
```

Both examples fetch all three archives (4.11 GB compressed). To reuse the pinned inputs, set `DATA` and `UPSTREAM` to their existing paths and omit `--download`.

**Prepare three reference sites for the oracle.**

```bash
uv run python tools/fetch_references.py --split references --output-dir candidates
uv run vision2web --download --split references --reference-dir candidates \
  --dataset-dir "$DATA" --upstream-dir "$UPSTREAM" --memory-mb 3072 \
  --output-dir datasets/vision2web
```

**Generate all 193 tasks without references.**

```bash
uv run vision2web --download --dataset-dir "$DATA" --upstream-dir "$UPSTREAM" \
  --output-dir datasets/vision2web-full
```

| `--split` | L1 / L2 / L3 | Selection |
|---|---|---|
| `full` (default) | 100 / 66 / 27 | All projects. Use `webpage`, `frontend` or `website` for one level. |
| `references` | 1 / 1 / 1 | RecipeCloud, Anomali and Film Movement |
| `pilot` | 2 / 2 / 1 | The [first five projects](validation/haiku-pilot.md) |
| `parity` | 5 / 4 / 1 | The [ten comparison projects](src/vision2web/data/parity_subset.json). `historical-10` selects the same IDs. |

To [stage all 193 references](validation/paired-runs.md#obtaining-reference-implementations), change both `--split references` arguments to `--split full` and use fresh output directories.

## Comparison with Original Benchmark (Parity)

In the [paired experiment](https://github.com/harbor-index/adapters/pull/18), each harness built ten sites from scratch in each of three rounds (30 pairs). Scores are means across rounds with sample SEM.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| claude-code@2.1.221 | claude-haiku-5-5 | Overall (0–1) | 3 per side | 10/193 (5.18%) | 0.640848 ± 0.051565 | 0.542184 ± 0.063567 |

The [three-round ranges](parity_experiment.json) overlap (original 0.549483–0.727959, Harbor 0.456469–0.666355). Mean squared error across the [ten project means](validation/haiku-parity.md) was 0.02805259.

**Why the scores differ.** Harbor trailed the original by 0.098664 on average. The four pairs with a failed deployment accounted for 0.096114 of that gap. All four failures scored zero. Two were Harbor builds of Scenario, the only L3 site, worth a third of Overall.

**Sample.** We retained the five pilot sites. Before running Haiku, we filled the remaining places by level, choosing the shortest public build times in the [original 19-site pool](validation/paired-runs.md#sample). This favors shorter projects. Each round combines both batches, with 47 designs and 56 functional checks per side.

**Cost.** We estimate [$99.63](validation/haiku-parity.md#time-and-usage) for 60 builds, grading and 16 interrupted attempts. This excludes reference checks and earlier DeepSeek trials.

**Verify the results offline.** Download the [evidence directory](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/826a2e75d5176b21eec3f4895ef847f39b8c2621/adapters/vision2web) from [HF #16](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/16) and run `python3 -B verify_results.py` there.

**Run a new comparison (paid).** Use the [setup and launch commands for both harnesses](validation/paired-runs.md#running-the-comparison). Supply `ANTHROPIC_AUTH_TOKEN` and `ANTHROPIC_BASE_URL` for coding alongside the judge credentials.

1. Generate the ten tasks with `--split parity --memory-mb 3072 --timeout 86400` and no references.
2. Pair the [original launcher](tools/run_original.py) on the pinned upstream checkout with [Harbor](run_vision2web_parity.yaml) on each matching task. Use a fresh job directory per run.
3. [Collect both sides in round order](validation/paired-runs.md#comparing-three-rounds). For a grading retry, include the [native](validation/paired-runs.md#auditing-a-native-scoring-recovery) or [Harbor](validation/paired-runs.md#auditing-a-harbor-verifier-retry) recovery hashes.

```bash
uv run python tools/parity_summary.py --split parity \
  --original jobs/native-1 --harbor jobs/harbor-1 \
  --original jobs/native-2 --harbor jobs/harbor-2 \
  --original jobs/native-3 --harbor jobs/harbor-3
```

## Notes & Caveats

- **Oracle coverage.** Upstream provides no certified perfect solutions. All [193 selected references](validation/paired-runs.md#obtaining-reference-implementations) started as both UID 1000 and root. We replaced incompatible submissions before this check, including the Opus 5 CaseFox site that required `sudo`. Each pass produced 397 ungraded screenshots. In [separate Harbor trials](validation/haiku-parity.md#additional-harbor-oracle-checks), five public sites scored 0.5906–0.9679 and three blank pages scored zero. See [reference defects](validation/README.md) and [oracle records](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/826a2e75d5176b21eec3f4895ef847f39b8c2621/adapters/vision2web/oracle).
- **Judge variability.** On [three fixed sites](validation/paired-runs.md#reference-checks), GUI verdicts agreed in 24 of 25 cases. Visual scores differed for 11 of 12 byte-identical screenshot pairs.
- **Models.** The [paper](https://arxiv.org/html/2603.26648v1) used GLM-4.6V for GUI checks. The released code defaults to Sonnet 4.5 for GUI checks and Gemini 3 Pro Preview for vision. Earlier controls used Sonnet 4.6. In both harnesses, Haiku 5.5 handled coding at low effort and GUI checks at high effort. Gemini 3.1 Pro Preview scored screenshots. The gateway returned aliases without dated revisions. The model changes limit comparisons with Table 3.
- **Runtime.** Both sides ran locally on ARM64 Docker with two CPUs, 3,072 MiB per container and 86,400 seconds per phase. [Coding settings](validation/paired-runs.md#live-coding-settings) matched on effort and token limits. [Swap limits differed](validation/paired-runs.md#docker-resource-limits). ARM64 uses Playwright Chromium. AMD64 uses Chrome and was tested only under emulation.
- **Permissions.** Both launchers ran sites as UID 1000 to protect judge files. [Two submissions needed `sudo`](validation/paired-runs.md#deployment-diagnostic) and failed under both launchers. They served HTTP 200 as root, the upstream default. Two others omitted `start.sh`.
- **Scoring.** A failed capture after browser setup scores zero. After a successful GUI run, a missing or unreadable verdict affects only its case. The upstream analyzer counts a result containing `Pass` as a pass and skips setup steps. Fractional scores in [0, 1] count as returned. [Browser launch failures, transport errors and interrupted judges](validation/paired-runs.md#site-and-judge-failures) remain unscored pending investigation.
- **Input handling.** The [extra `1daycloud` screenshot](validation/paired-runs.md#workflow-checks) has no matching design or functional checks. The verifier quotes a path with a space in `fsb`. Both sides sent [one MakeShift image](validation/paired-runs.md#makeshift-image-transport) as a PNG with identical decoded pixels after a gateway error.
- **Public data.** Agents can access public workflows and [reference sites](https://huggingface.co/datasets/zai-org/Vision2Web-Leaderboard). We found no such lookups in [10,431 recorded tool inputs](validation/haiku-parity.md#execution-checks). Other network activity may be unobserved.
- **Distribution.** The [dataset card](https://huggingface.co/datasets/zai-org/Vision2Web/blob/8f03299d92b9bd852e93852d0c21e8a4848ab661/README.md) lists conflicting license labels. This adapter distributes no sites or design assets.

## Installation / Prerequisites

Use Python 3.12+, uv and Git. Evaluation requires Docker. Use [separate environments](validation/paired-runs.md#running-the-comparison) for Harbor 0.28.0, the adapter and upstream Vision2Web. The adapter and upstream code both import as `vision2web`.

Run `uv sync --frozen --group dev` first. The second test command also checks the pinned inputs.

```bash
uv run pytest -q
VISION2WEB_TEST_UPSTREAM="$UPSTREAM" VISION2WEB_TEST_DATA="$DATA" uv run pytest -q
uv run ruff check src tests tools
```

## Troubleshooting

| Symptom | What to check |
|---|---|
| Hash mismatch or missing assets | Check the [source pins](src/vision2web/pins.py) and filesystem case sensitivity. |
| Image or browser missing | Verify the [image and browser versions](validation/paired-runs.md#running-the-comparison). Rebuild the shared image if needed. |
| Containers disappear after a run | Both YAML files set `delete: true`. Check the saved job logs. |
| Oracle stops before grading | Check `solution/reference/start.sh`, the model opt-in and the required credentials. |
| Capture directory is nonempty | Use an empty directory. To inspect a saved capture, repeat the command with `--check-only`. |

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

The Vision2Web team at Z.ai created the benchmark. [Shuting Zhao](https://github.com/stzoozz) built the Harbor adapter and ran the parity experiments.
