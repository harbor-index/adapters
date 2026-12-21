# AxionLimitBench → Harbor Adapter

## Overview

AxionLimitBench asks an agent to read a particle-physics paper and extract the experimental exclusion limit it reports, as a curve of (mass, coupling) points in a fixed convention.

- **Task type**: scientific data extraction from a PDF, with unit and convention handling
- **Adapted size**: 279 tasks, one per paper. Of 292 papers listed as scorable, three have no usable target and ten lack a reference for at least one documented coupling (see Notes & Caveats).
- **Provenance**: [paper](https://doi.org/10.5281/zenodo.22880507) | [code and data](https://github.com/FaroutYLq/AxionLimitBench) | [mirror with transcripts](https://huggingface.co/datasets/FaroutYLq/AxionLimitBench)
- **Pins**: benchmark at commit `08e634dacf9e98632b6faa1c21338fb77294b83f` (tag `v0.1.3`). Each paper's PDF is pinned to one arXiv version and one SHA256. All of these are recorded in every generated task
- **License**: MIT for the benchmark. The reference curves come from the AxionLimits compilation (MIT). The papers are not redistributed
- **Modifications**: the upstream scorer and reward threshold are unchanged. The benchmark's own name is removed from the text the agent sees. Notes & Caveats lists every adaptation

## What is AxionLimitBench?

AxionLimitBench (Yuan, 2026) tests whether an AI system can do the work of a physicist who curates a public compilation of dark-matter limits. For each paper the system must decide whether the paper reports a new measured limit, name the coupling it constrains (13 types, such as the axion-photon coupling or the dark-photon kinetic mixing), and return the boundary of the excluded region in canonical units.

The answer is graded against the curve that the maintainer of the AxionLimits compilation digitised for the same paper. The headline metric is the success rate: an answer succeeds when its median distance from the reference is within 10 percent (0.041 dex). Abstentions, a wrong coupling type and unconvertible units all count as misses.

The reference agent is one headless Claude Code session per paper. On the benchmark's leaderboard it reaches 56% with Claude Fable 5, 47% with Claude Opus 4.8 and 9% with Claude Haiku 4.5.

## Adapter Features

- One Harbor task per included paper. Task names come from the arXiv identifier: `2208-07293`, `hep-ph-0611223`
- Grades with the benchmark's own `scorer` package, copied unchanged into each task's verifier
- Grades in a separate verifier container. The agent's container holds the paper and a Python environment, and nothing else from the benchmark
- Fetches each paper at image build time from the public arXiv mirror, at a pinned version, and checks its SHA256. No PDF is stored in the task
- Restricts the agent's network to `arxiv.org` and `export.arxiv.org`, so it can fetch the paper's own e-print as the task card allows, and cannot reach the compilation that holds the reference curves. The verifier has no network access
- Builds every oracle answer from the reference curve and checks it with the scorer while generating the task
- `--split parity` generates the 29-task parity subset

## Generated Task Structure

```
axionlimitbench/
└── <arxiv-id>/                     # e.g. 2208-07293
    ├── task.toml                   # separate verifier, network policy, artifact path, pins
    ├── instruction.md              # the original user prompt and task card
    ├── environment/
    │   └── Dockerfile              # agent image: Python stack, then the pinned paper.pdf
    ├── solution/
    │   ├── solve.sh                # oracle: copies result.json to /app/result.json
    │   └── result.json             # the reference curve in the canonical plane
    └── tests/
        ├── Dockerfile              # verifier image: numpy and scipy, plus the files below
        ├── test.sh                 # runs score.py and writes the reward
        ├── score.py                # single-paper entry point for the scorer
        ├── scorer/                 # the benchmark's scorer package, unchanged
        ├── task.json               # the arXiv identifier of this task
        └── data/
            ├── papers.json         # the reference entries of this paper only
            └── ground_truth/       # the reference curve files of this paper only
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset is published:

```bash
harbor run -d FaroutYLq/axionlimitbench -a oracle
harbor run -d FaroutYLq/axionlimitbench -a <agent> -m "<model>"
harbor run -d FaroutYLq/axionlimitbench@parity -a <agent> -m "<model>"
```

### Using Job Configurations

```bash
# From the adapters repository root
harbor run -c src/axionlimitbench/run_axionlimitbench.yaml

# Or point at a generated dataset directory
harbor run -p datasets/axionlimitbench -a oracle
```

### Running Individual Trials

```bash
harbor trial start -p datasets/axionlimitbench/2208-07293 -a oracle
```

## Usage: Create Task Directories

```bash
cd src/axionlimitbench
uv sync
uv run axionlimitbench --output-dir ../../datasets/axionlimitbench
uv run axionlimitbench --split parity --output-dir ../../datasets/axionlimitbench-parity
```

Flags:

- `--output-dir`: destination directory, default `datasets/axionlimitbench`
- `--limit`: generate only the first N tasks
- `--overwrite`: replace existing task directories
- `--task-ids`: generate only the listed tasks. Accepts the task name (`2208-07293`) or the arXiv identifier (`2208.07293`)
- `--split`: `full` (default) or `parity` (29 tasks)
- `--repo-dir`: a checkout of the benchmark at the pinned commit

Without `--repo-dir` the adapter clones the benchmark at the pinned commit into `~/.cache/axionlimitbench-adapter`. Generation needs `git`, and it imports the benchmark's scorer, so `numpy` and `scipy` are dependencies of the adapter.

## Comparison with Original Benchmark (Parity)

### Oracle

The oracle writes the reference curve, in the canonical plane, to `/app/result.json`. The full run and controls in this table used Harbor 0.27.0 on local Docker (arm64) with a separate verifier, before the verifier checked curve hashes.

| Check | Tasks | Result |
|-------|-------|--------|
| Oracle, full dataset | 279 | 279 with reward 1, 0 exceptions |
| No agent action (`nop`) | 4 | 4 with reward 0: the result file is missing |
| Reference curve scaled by 1.05 (0.021 dex away) | 1 | reward 1 |
| Reference curve scaled by 1.5 (0.176 dex away) | 1 | reward 0 |
| Right curve declared as `chi^2`, with squared values | 1 | reward 1: the scorer converts it |
| Wrong coupling type | 1 | reward 0: `no_comparable_gt` |
| Abstention (`is_new_limit: false`, no points) | 1 | reward 0: `no_prediction` |

**Verifier recheck at `7fc2c0c`.** All 279 freshly generated task packages matched [the dataset revision](https://github.com/jianghao-zhang/harbor-datasets/tree/4d2fe49f7b0870692f3ef3ab28e651b92df66e2e/datasets/axionlimitbench). I ran the updated scorer locally on all 279 reference answers, including `2503-14582` and the multi-curve `0807-2926`, and on all 174 saved parity predictions. All 453 local reports matched the previous local reports byte for byte. The macOS and archived Linux reports differ in the last digit of the tolerance constant, with no outcome changes. I also ran the shell entry point on `0807-2926`. A valid answer scored 1 and missing, malformed and symlinked answers scored 0. Removing or truncating either reference curve produced no reward. These were local replays and entry-point checks.

**Input checks.** Run `python parity/check_verifier.py /path/to/0807-2926` with NumPy 2.2.6 and SciPy 1.15.3. The generated scorer returned 1 for the oracle and 0 for each of six controls, including 10,000 repeated masses and a dense 10,000-point curve far from the reference. Each case finished within 60 seconds locally. Unexpected scorer failures and timeouts remain verifier errors.

Harbor 0.27.0 parsed all 279 generated configs with `schema_version = "1.0"`. The [compatibility baseline](https://github.com/harbor-framework/harbor/blob/99218a4611e3bd76e49ce3b5f977e8c8134ad3ac/src/harbor/models/task/config.py#L802) defines this field and converts the legacy `version` key to it.

**Docker recheck with curve checksums (2026-12-17).** I ran Harbor 0.27.0 on local Docker (arm64) with the separate verifier from [adapter revision `0d9bf3a`](https://github.com/jianghao-zhang/harbor-index-adapters/tree/0d9bf3a8143b3f0ac7a7dd8e6a0df3b2fbc131f3/src/axionlimitbench). On both `0807-2926` (two reference curves) and `2503-14582` (224,124 vertices), the oracle scored 1 and `nop` scored 0 for a missing result file. All four trials finished without exceptions or retries. Their package digests match the dataset manifest at `4d2fe49`. Both oracle report hashes match the original run. See the [four trial records](validation/docker_recheck.csv).

[Per-paper oracle results](validation/oracle.csv) include the trial names and SHA-256 hashes of the verifier reports. The original run before filtering took 54 minutes for 288 tasks at four trials at a time, plus 22 minutes for `2503-14582`, whose reference has 224,124 vertices.

### Parity

[Harbor-Index submission #105](https://github.com/harbor-index/adapters/pull/105) · [Initial submission #155](https://github.com/harbor-framework/adapters/pull/155) · [Original benchmark](https://github.com/FaroutYLq/AxionLimitBench/tree/08e634dacf9e98632b6faa1c21338fb77294b83f)

Both runners used Claude Code 2.1.346 with DeepSeek 4.1 Flash 1017 on Modal. The [29 retained papers](src/axionlimitbench/parity_task_ids.txt) come from the initial sample of 30, stratified by coupling type from sorted task names with seed `20261125`. Scores are percentages (mean ± sample SEM).

| Agent | Model | Metric | Runs per side | Dataset size | Original | Harbor |
|---|---|---|---:|---:|---:|---:|
| claude-code@2.1.346 | devin/deepseek-v4-1-flash-1017 | Success rate at 10% | 3 | 29/279 (10.4%) | 43.68 ± 1.15 | 39.08 ± 4.14 |

| Runner | Run 1 | Run 2 | Run 3 | Range | Conditional median residual |
|---|---:|---:|---:|---:|---:|
| Original | 13/29 | 12/29 | 13/29 | 41.38–44.83% | 0.04087 dex |
| Harbor | 9/29 | 12/29 | 13/29 | 31.03–44.83% | 0.04903 dex |

The run-score ranges overlap from 41.38% to 44.83%, meeting the repository's matching criterion. The four additional successes on the original side all came from the first run. The last two runs had equal totals on the two sides. Individual papers could still differ. Rescoring all 87 Harbor predictions with the original scorer reproduced every binary reward.

[Dataset PR #368](https://github.com/harbor-framework/harbor-datasets/pull/368) covers all 279 tasks and the fixed 29-paper parity split. [HF #365](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/365) links to a [pinned mirror of the oracle and parity records](https://huggingface.co/datasets/jianghao-zhang/axionlimitbench-parity-experiments/tree/7092af6f1fe8f2f72f1a8f88a75f9cc43f1f68a9/adapters/axionlimitbench) because the shared repository exceeded its file limit. The mirror includes checksums and numeric predictions for all 174 scored trials.

The upstream scorer accepts additional coupling types for classification even when it has no matching curve for the residual. We excluded all 10 affected papers after [dataset review](https://github.com/harbor-framework/harbor-datasets/pull/368#discussion_r4916252329), keeping the upstream task card and scoring logic intact. The only affected paper in the original stratified sample of 30 was `2002.01796`. All six of its trials returned `no_comparable_gt` and scored zero. We removed that paper from all three runs on both sides without resampling or rerunning the model. The [original 30-paper results](https://huggingface.co/datasets/jianghao-zhang/axionlimitbench-parity-experiments/tree/2b6f0b2d944995eac239a63dabe6c222d3e55de1/adapters/axionlimitbench) remain available for comparison.

[Per-trial results](validation/parity.csv) include token counts and prediction hashes. An empty residual means there was no finite comparison. These trials count as misses. The conditional median pools finite residuals across the three runs, following the upstream leaderboard.

### Reproducing both sides

The [pinned runner](https://github.com/jianghao-zhang/harbor-index-adapters/tree/5c646c7f390e9353b98e9e42bb364ae1c69c07c0/src/axionlimitbench/parity) reconstructs the evaluated original driver from [upstream v0.1.3](https://github.com/FaroutYLq/AxionLimitBench/tree/08e634dacf9e98632b6faa1c21338fb77294b83f). It also includes the Modal launcher, relay, Harbor agent wrapper and [setup instructions](parity/README.md). Use a clean upstream checkout. Set `UPSTREAM` to its absolute path and `AXION_GATEWAY_URL` to the origin of a local Anthropic Messages gateway serving `devin/deepseek-v4-1-flash-1017`. Credentials stay with that gateway. Do not use the rolling model alias.

Prepare the data and check the driver from the adapter directory. Neither step starts inference.

```bash
export PARITY_TASKS="$PWD/../../datasets/axionlimitbench-parity"
export PARITY_OUTPUT="$(mktemp -d)"
uv run axionlimitbench --split parity --repo-dir "$UPSTREAM" --output-dir "$PARITY_TASKS"
python3 parity/settings.py
```

Activate the Python 3.12 environment described in [parity/README.md](parity/README.md), including NumPy and SciPy for the upstream scorer. The following commands use Modal and inference quota. The loop runs paired tasks with both sides finishing each round before starting the next. The scheduling of the archived trials is described below.

```bash
set -e
cd parity
export MODAL_SANDBOX_V2=1
for run in 1 2 3; do
    while IFS= read -r key; do
        modal run launch.py --key "$key" --side original --run "$run" </dev/null
        modal run launch.py --key "$key" --side harbor --run "$run" </dev/null
    done < ../src/axionlimitbench/parity_task_ids.txt
done
python summarize.py
```

The original driver removes `ANTHROPIC_BASE_URL` during environment cleanup. [The patch](parity/settings.py) restores the sandbox relay URL immediately afterwards, sets `IS_SANDBOX=1`, and sets the four `ANTHROPIC_DEFAULT_{HAIKU,SONNET,OPUS,FABLE}_MODEL` aliases to the dated model. The reconstructed file matches the SHA-256 of every archived original driver. The original rate counts predictions with `comparison_status == "compared"` and a finite median residual at most `log10(1.1)`, divided by 29.

## Notes & Caveats

- **Execution.** The experiment date in `parity_experiment.json` is the UTC date of the retained model trials, 2026-12-14. November 26 was the initial adapter submission. Both sides used the generated task image, the pinned PDF, Claude Code 2.1.346 and a 1,800-second agent timeout. Each paper had a fresh sandbox. The original driver ran from the pinned checkout's `baselines/agent_claude_code/run_agent.py` in a separate environment with only the driver, task card and paper. Its scorer ran separately. Harbor 0.27.0 used its installed Claude Code agent and a separate offline verifier.
- **Transport.** Both runners used the same personal gateway over private Modal process streams. The original driver's API environment retained `ANTHROPIC_BASE_URL`, set `IS_SANDBOX=1` and pinned the Claude Code model aliases to the same model ID. The Harbor wrapper initialized the relay and delegated execution to the stock agent. The upstream scorer is unchanged.
- **Model audit.** The gateway ID `devin/deepseek-v4-1-flash-1017` denotes DeepSeek V4.1 Flash, revision 1017. All 6,296 Messages requests and 15,051 assistant events across 174 retained trials carried this ID. The [per-run counts](validation/model_audit.csv) check the client and relay records. They cannot independently establish the provider's backend revision.
- **Available tools differed.** Upstream specified `Read,Write,Edit,Bash,Glob,Grep,WebFetch`, a deny list, `--setting-sources ""` and `--strict-mcp-config`. Harbor used Claude Code's default tools minus WebSearch and WebFetch. Across 87 trials per side the CLI initialization records list seven tools upstream and twenty in Harbor. All 3,090 original and 3,218 Harbor calls used only tools in the upstream set. Neither side used WebFetch. We preserved the upstream driver and Harbor's stock restricted-network policy to keep the PDF access controls intact. That choice left different tool descriptions and prompt context. This comparison measures the two integrations, so the observed score gap cannot be attributed to the adapter alone.
- **Verifier errors.** Missing, symlinked or malformed predictions score zero. The verifier checks each required reference curve against its packaged SHA-256 before reading the prediction. A missing or corrupted curve, an unusable reference status, or an unexpected scorer failure stops verification without writing a reward. The [original experiment dataset](https://github.com/jianghao-zhang/harbor-datasets/tree/cf6308a473d6b97f18771718eba22f2e1092c931/datasets/axionlimitbench) retains the earlier error handling. The task digests in the archived runs refer to that version.
- **Run order and memory.** We started with three paired tasks, kept those results in run 1 and scheduled the remaining jobs in pairs. Consecutive rounds overlapped as workers became free. All trials requested 2 CPU cores and 4 GiB. Before filtering, the first 29 completed original trials in run 1 also had a 4 GiB hard limit. After two sandbox exits on `2504-07279`, the original side used Harbor's request-only memory policy for that paper and the next two rounds. The earlier Daytona probe and interrupted attempts without usable results are excluded. All completed answers on the retained papers count.
- **Estimated inference cost.** The 174 trials used 14,319,596 uncached input, 298,609,792 cached input and 6,415,318 output tokens. At the gateway's rates of $0.15, $0.003 and $0.60 per million respectively, the estimate is $6.89. This excludes sandbox usage and unsuccessful infrastructure attempts.

- **No gradable answer (3 papers).** `2312.11608`, `2402.00741` and `2504.16044` are in the benchmark's list of 292 scorable papers, but its scorer returns `excluded_gt` or `gt_unusable` for every answer to them. The benchmark's leaderboard removes papers with these statuses from its denominator. A Harbor task whose reward can never be 1 would be misleading, so the adapter leaves them out, and it stops with an error if this list ever disagrees with what the scorer reports
- **Incomplete reference coverage (10 papers).** The task asks for the paper's main result. For `1201.5902`, `1611.05852`, `2002.01796`, `2012.05427`, `2111.06883`, `2205.01637`, `2205.03617`, `2307.03878`, `hep-ph/0307284`, `quant-ph/0106045`, at least one coupling listed in `also_published_types` has no corresponding reference plane. For example, the scorer accepts `AxionPhoton` as a classification for `2002.01796` but only has a `DarkPhoton` curve. The adapter checks the scorer's authoritative planes and aliases across all non-excluded entries before selecting tasks. This retains `2303.00778`, where the scorer can compare `ScalarBaryon` with a `ScalarNucleon` reference. Generate into a fresh directory if you previously generated the 289-paper version.
- **What a passing score means.** The upstream scorer awards 1 when it can compare the curves and the median residual is at most log10(1.1) dex. Otherwise it awards 0. It sets no minimum fraction of the boundary that an answer must cover. A single accurate point can therefore pass. The verifier records the residual, comparison direction, point count and coupling-type check in `score.json`.
- **Single-point control.** For each of the 29 parity papers, I kept the oracle metadata and only the point at index `len(data_points) // 2`. The verifier passed 28 of 29 answers. Multiplying each retained coupling by ten gave 0 passes. On `2005-14184`, the middle point alone gave zero residual in the reverse comparison, even though the oracle has 893 points. All 38 original and 34 Harbor successes in the recorded parity runs used at least two points. A pass alone does not establish full boundary coverage.
- **The benchmark's name is hidden from the agent.** The task card's title line and the first line of the user prompt named the benchmark; both are reworded. The rest of the task card is verbatim. It still names the AxionLimits compilation, because the card defines the goal as the curve that compilation would hold. The network policy keeps the agent from reaching it
- **The task card is part of the instruction.** The original driver appends it to Claude Code's system prompt and sends a short user prompt. Harbor gives every agent one instruction, so the user prompt and the card are joined there
- **Network.** The original driver lets Claude Code use `WebFetch`, denies a list of domains and audits each transcript afterwards. The adapter enforces a narrower rule instead: only `arxiv.org` and `export.arxiv.org` are reachable while the agent runs. Harbor also disables an agent's built-in web tools under a restricted network, so the agent fetches the e-print with `curl` or Python
- **Paper versions.** The original `fetch_pdfs.py` downloads whatever version arXiv serves that day. The adapter pins the latest version present in the public `arxiv-dataset` mirror on 2026-11-25 and records its SHA256. The benchmark notes that some reference curves were digitised from an earlier version of a paper
- **Oracle answers.** The oracle is the reference curve converted to the canonical plane with the scorer's own conversion for reference files. For 274 papers it is the complete reference. For three references with more than 5,000 vertices it is thinned to at most 5,000 points. For `2105.13963`, whose reference is stored as a closed contour, it is the upper branch. For `2503.14582`, a noisy reference with 224,124 vertices, it keeps every vertex, because no reduced curve stays within the tolerance; grading a full-resolution answer for that paper takes about 21 minutes, so its verifier timeout is 3600 seconds, and generating that task takes about as long because the adapter checks the oracle
- **Time limit.** The original driver defaults to 1,800 seconds per paper. Harbor uses the same limit
- **Known limits of the benchmark.** Reference curves are single hand digitisations, so residuals below about 0.1 dex are not meaningful, and a correct extraction can miss the 10 percent tolerance. The reference files are public on GitHub

## Installation / Prerequisites

- Docker
- Harbor CLI (`uv tool install harbor`). The results in this README were produced with Harbor 0.27.0
- Python 3.11 or later, `uv` and `git`:
  ```bash
  cd src/axionlimitbench
  uv sync
  ```

## Troubleshooting

- **The image build fails at the PDF step.** The build downloads the paper from `storage.googleapis.com` and checks its SHA256. Check that the build host can reach that address
- **The agent cannot download the e-print.** The environment must support Harbor's `allowlist` network mode. On local Docker this needs the nftables kernel features that Harbor's egress sidecar uses
- **`A different scorer package is already imported`.** Run the adapter in a fresh process

## Citation

```bibtex
@misc{yuan2026axionlimitbench,
  title  = {AxionLimitBench: can AI curate a dark matter constraint repository?},
  author = {Yuan, Lanqing},
  year   = {2026},
  doi    = {10.5281/zenodo.22880507},
  url    = {https://doi.org/10.5281/zenodo.22880507}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Jianghao Zhang](mailto:jianghz@umich.edu) ([@jianghao-zhang](https://github.com/jianghao-zhang)).

Issues and pull requests are welcome in the adapters repository.
