# BlenderFaceBench → Harbor Adapter

[Paper](https://arxiv.org/abs/2611.36353) · [Project & editing trajectories](https://blenderfacebench.github.io/) · [Original benchmark](https://github.com/BlenderFaceBench/BlenderFaceBench-Open) · [Dataset v1.2](https://huggingface.co/datasets/VectorZhao/BlenderFaceBench/tree/v1.2)

## Overview

Can a coding agent reconstruct **this particular head** from a single frontal image? In BlenderFaceBench, the agent writes Python for Blender, renders its own reconstruction from different angles, and revises the geometry. The evaluator scores the final 3D surface, not a screenshot or the quality of the code.

This adapter generates **240 Harbor tasks from 120 of the 130 upstream targets**. It excludes all ten FaceScape identities in both splits because of restrictions on redistributing derived 3D geometry. The [original builder](https://github.com/BlenderFaceBench/BlenderFaceBench-Open/blob/20d8db469da1b7aff4e9f3b5854f3c92da025d8a/scripts/build_tasks.py) already emits Harbor tasks, but expects locally built Podman images. The adapter packages the same tasks with separate Docker build contexts for the agent and verifier. It keeps the original prompts, reference images, replay code and scoring rules.

**Validation:** the archived portable Docker runs show full Oracle reward and the expected NOP baseline for all 240 retained tasks. These are infrastructure checks, not model parity. In the separate [Easy ICT comparison](#comparison-with-original-benchmark-parity), all four run-score ranges overlapped under the session-end rule described below. To try one task, start with [installation](#installation--prerequisites), then [generate the tasks](#usage-create-task-directories) and [run the Oracle](#run-evaluation--harness).

## What is BlenderFaceBench?

The agent sees one 512 × 512 orthographic clay render and the camera parameters. It has 60 minutes to write `/app/submission/solution.py`, a self-contained `bpy` script. It can inspect new views of **its own output**, but never sees another view of the target. At session end, a fresh Blender process replays the script alone, with a 120-second limit and a budget of 500,000 triangles.

The adapter retains all 100 ICT-FaceKit heads, ten FLAME heads and ten MPFB heads. Each target has two starting conditions:

- **`default`** — build the head from an empty scene.
- **`easy`** — edit a working script that builds the ICT mean face. For ICT targets, the mean excludes the target identity. For other domains, it uses all 100 ICT heads.

The starting point matters. In [Table 3 of the paper](https://arxiv.org/abs/2611.36353), GPT-6 Astra (high) improved mean F@0.5% from **0.229 to 0.321** on the 100 easy ICT tasks, closing about 12% of the remaining gap to a perfect match. In a separate comparison on 20 ICT targets, only 3 of 200 empty-scene trials scored higher against their own target than against other identities on average. These are published results, not measurements from this adapter.

### How to read the scores

The verifier clips the surfaces at the chin plane and samples 100,000 points on each, weighted by triangle area. It computes precision and recall from nearest-point distances in both directions. There is no post-hoc alignment: an otherwise plausible head can lose points for incorrect depth, position or scale.

- **`f005` (paper's primary metric):** F-score at 0.5% of the ground-truth bounding-box diagonal. Use this to compare fine geometric detail with the paper.
- **`reward` = `f02` (Harbor reward):** the upstream F-score at the more forgiving 2% threshold. A perfect reward does not imply a perfect `f005`.
- **`hidden_iou`:** mean silhouette intersection over union across ten held-out viewpoints. This exposes shapes that match only from the front.

`verifier/reward.json` also records `f01`, `f05`, `submitted`, `replay_success` and, for easy tasks, the starting mesh's `init_f*` scores. `verifier/report.json` contains the replay diagnostics and per-view results. The paper's Gain and Identity are derived comparisons, not separate Harbor rewards.

## Adapter Features

- Checks the upstream builder and scoring sources against pinned hashes, then verifies the dataset revision, manifest and required input files before generating tasks.
- Preserves the original `bench-preview` and `bench-check` tools. Rendering uses Blender 5.2.1 on CPU. The agent and offline verifier have separate filesystems; the only submitted artifact is `solution.py`.
- Maps upstream `ict_000` to `blenderfacebench/ict-000` or `blenderfacebench/easy-ict-000`. The split prefix keeps both variants distinct in one Harbor job.
- Supports a reproducible parity subset and a [paired comparison script](scripts/compare_parity.py) that maps both naming schemes back to the same identities.

## Generated Task Structure

For example, `datasets/blenderfacebench-easy/easy-ict-000/` contains:

```text
easy-ict-000/
├── task.toml                  # ID, limits, network policy and artifact transfer
├── instruction.md             # Original prompt, including the easy starting point
├── environment/
│   ├── Dockerfile
│   ├── runtime/               # Blender worker and preview tools
│   ├── reference/view_000.png
│   ├── task.json              # Camera and reconstruction constraints
│   └── submission/solution.py # Editable starting script (easy only)
├── solution/
│   ├── solve.sh
│   └── solution.py            # Oracle only; reconstructs the private target
└── tests/
    ├── Dockerfile
    ├── test.sh
    ├── validation.py          # Reject incomplete grades before Harbor reads them
    ├── grade.py               # Original verifier
    ├── blenderfacebench/      # Scoring modules
    ├── runtime/
    ├── task.json
    └── gt/                    # Private target and, on easy, baseline artifacts
```

Only `environment/` is used to build the agent image. `/app` receives the task description, reference image and, for initialized tasks, the starting script. Never mount `solution/` or `tests/` in the agent. Use the approved dataset release for redistribution; see [data terms](#notes--caveats).

## Run Evaluation / Harness

Run the following from the **adapters repository root** after generating both splits. The [job config](run_blenderfacebench.yaml) selects the Oracle, Docker and four concurrent trials. The Oracle copies the reference script into the submission path; it does not call a model.

```bash
# One task
harbor run -p datasets/blenderfacebench/ict-000 -a oracle

# Full portable runs at the validated concurrency (use -n 4 on smaller hosts)
harbor run -c src/blenderfacebench/run_blenderfacebench.yaml -n 12 --max-retries 0 --job-name bfb-029-full-oracle
harbor run -c src/blenderfacebench/checks/nop.yaml -n 12 --max-retries 0 --job-name bfb-029-full-nop
```

For Podman, add `-e podman` to the commands and ensure `podman compose ls` works. Reduce concurrency with `-n 1` on a smaller host.

**Portable validation (Harbor 0.29.0, Docker 28.5.2, Compose 2.40.3, Blender 5.2.1 LTS).** The [summary](checks/docker-029.json) and [per-task results](checks/docker-029.csv) report the 240 retained tasks from the [original 260-task runs](https://github.com/HaochenZhao/adapters/tree/d4a4ec3af37ae0ea8845183300007899d66c8d48/src/blenderfacebench/checks) of 2026-12-18. Each full run used 12 concurrent trials. One verifier dependency failure per job was resumed: Oracle `flame-001` and NOP `easy-ict-032`. There were no unresolved errors. The CSV lists the original checksums, not a new execution on the updated verifier.

- Oracle: 120/120 full rewards on each split, 2,400 hidden views, minimum IoU 1.0 and minimum `f005` 0.999995.
- NOP: all 120 empty scenes scored zero. On all 120 Easy tasks, the submission was unchanged, all four starting F-scores were preserved and Gain was zero. Mean Easy reward was 0.686752.

## Usage: Create Task Directories

From the adapters repository root, with `BFB_ROOT` pointing to the [prepared benchmark checkout](#installation--prerequisites):

```bash
export ADAPTER="$PWD/src/blenderfacebench"
uv run --project "$ADAPTER" --frozen blenderfacebench --split default
uv run --project "$ADAPTER" --frozen blenderfacebench --split easy
```

These commands create `datasets/blenderfacebench/` and `datasets/blenderfacebench-easy/` with 120 tasks each. Use fresh directories; `--overwrite` does not remove obsolete tasks. A legacy directory containing FaceScape tasks is rejected, not cleaned. To try a subset without touching either full split:

```bash
uv run --project "$ADAPTER" --frozen blenderfacebench \
  --split easy --task-ids ict_000 flame_000 --output-dir "$HOME/bfb-smoke"
```

Use `--limit N` for the first N selected targets, `--data` and `--init-dir` for nonstandard input paths, and `--overwrite` to regenerate matching tasks. `--split parity` selects ten existing easy tasks, not ten additional identities.

## Comparison with Original Benchmark (Parity)

Parity tests whether changing how the tasks are packaged changes an agent's scores. Both builders use Harbor, so the comparison is between the original builder's local Podman images and the adapter's per-task builds.

**Paired runs, 2026-12-19.** Both sides used the standard Codex CLI `0.162.1` with DeepSeek-V4.1-Flash-1017. The [original harness comparison](https://github.com/BlenderFaceBench/BlenderFaceBench-Open/blob/20d8db469da1b7aff4e9f3b5854f3c92da025d8a/scripts/run_paper.sh) used Codex on Easy ICT20. Neither those trials nor the paper's main ICT100 scores are paired results for this subset.

Both sides use **Harbor 0.24.0** from the original lock, Podman, the same self-hosted 1017 checkpoint and the upstream `AGENTS=codex` launcher. The Docker validation with Harbor 0.29.0 above is independent of this comparison. Its `PrebuiltCodex` wrapper uses Harbor's Codex agent with the CLI installed in the task image and a per-trial gateway key. Use the same [DeepSeek gateway profile](https://github.com/BlenderFaceBench/BlenderFaceBench-Open/blob/20d8db469da1b7aff4e9f3b5854f3c92da025d8a/configs/gateway/deepseek-v41-flash.toml) on both sides: Responses API, high reasoning, temperature 0.2, 131,072 context, local compaction at 64,000, 32,768 maximum output tokens, first image plus five most recent images, and 60 minutes per trial.

The subset takes the first ICT identity in each consecutive block of ten (`ict_000`, `ict_010`, …, `ict_090`). These ten identities cover 10% of ICT100 and 10/120 (8.33%) of the adapted Easy split. The original experiment used the same identities (10/130 Easy upstream). It does not test cross-domain or empty-scene performance. Only `ict_030` overlaps ICT20. We ran five sanity pairs separately, then three rounds of original → adapted (10 concurrent trials per job, 60 scored trials). Both sides used the upstream Podman harness; the adapter used `--prebuilt-runtime` at `d4a4ec3`.

**Input check:** for all ten pairs, the original and adapted builders produced byte-identical prompts, reference images, starting scripts, Oracle scripts and evaluation meshes. This check does not measure agent behavior.

| Agent | Model | Metric | Runs per side | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| codex@0.162.1 | DeepSeek-V4.1-Flash-1017 | `gain_f005` | 3 | 10/120 easy | 0.071302 ± 0.004694 | 0.075621 ± 0.015325 |
| codex@0.162.1 | DeepSeek-V4.1-Flash-1017 | `f005` | 3 | 10/120 easy | 0.284367 ± 0.003615 | 0.286235 ± 0.012408 |
| codex@0.162.1 | DeepSeek-V4.1-Flash-1017 | `f02` | 3 | 10/120 easy | 0.755411 ± 0.004611 | 0.742415 ± 0.018250 |
| codex@0.162.1 | DeepSeek-V4.1-Flash-1017 | `hidden_iou` | 3 | 10/120 easy | 0.901064 ± 0.002353 | 0.899267 ± 0.005576 |

**Gain is the primary comparison.** The initial scripts already averaged 0.225530 F@0.5%, 0.703917 F@2% and 0.871307 IoU. No submission on either side matched its initial script by SHA-256 (0/30 each). F@0.5% improved on 26/30 original and 25/30 adapted trials. All four run-score ranges overlapped under the rule in [Notes & Caveats](#notes--caveats). There were no formal retries or external API charges; the self-hosted GPU cost is unknown.

[Run scores](parity_experiment.json) · [HF evidence PR #1](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/1) · [Adapter PR #103](https://github.com/harbor-index/adapters/pull/103) · [Dataset PR #380](https://github.com/harbor-framework/harbor-datasets/pull/380) · [Original benchmark](https://github.com/BlenderFaceBench/BlenderFaceBench-Open)

Prepare both task sets from the adapters repository root. Use fresh output directories so that earlier runs cannot change the sample.

```bash
export ADAPTER="$PWD/src/blenderfacebench"
export ORIGINAL="$BFB_ROOT/datasets/bfb-original-parity"
export ADAPTED="$PWD/datasets/blenderfacebench-parity"
(
  set -e
  cd "$BFB_ROOT"
  .venv/bin/python scripts/build_tasks.py --data data --init-dir init-mean-face \
    --samples ict_{000..090..10} --out "$ORIGINAL"
)
uv run --project "$ADAPTER" --frozen python "$ADAPTER/scripts/build_runtime.py" --codex
uv run --project "$ADAPTER" --frozen blenderfacebench --split parity --prebuilt-runtime --output-dir "$ADAPTED"
```

To reproduce the comparison, use the [upstream Podman setup and gateway](https://github.com/BlenderFaceBench/BlenderFaceBench-Open#quick-start) with the `deepseek-v41-flash` profile. First try one Codex trial per side. The upstream launcher sets `extra_allowed_hosts` to the gateway host so Codex can reach it under `no-network`. Only the gateway holds any provider credential. This command consumes inference resources.

```bash
(
  cd "$BFB_ROOT" || exit 1
  AGENTS=codex MODEL=deepseek-v41-flash PROFILE=deepseek-v41-flash \
    MAX_MODEL_LEN=131072 CODEX_COMPACT_LIMIT=64000 AGENT_TIMEOUT_MULTIPLIER=1 \
    DATASET="$ADAPTED" TASKS=easy-ict-000 CONCURRENCY=1 \
    JOB_NAME="bfb-probe-$(date +%Y%m%d-%H%M%S)" bash scripts/run_agents.sh
)
```

Repeat with `DATASET="$ORIGINAL" TASKS=ict_000` and a new job name. Stop unless both sides use the intended checkpoint, interpret image input correctly, complete a tool call and return its result, and finish a streamed Responses request. The launcher rejects existing job names. Use one fresh prefix and run each step separately, inspecting both jobs before advancing. The five-pair sanity run is excluded from the three scored rounds.

```bash
export PREFIX="bfb-codex-$(date +%Y%m%d-%H%M%S)"
bash "$ADAPTER/scripts/run_parity.sh" sanity
# After reviewing sanity, run round 1. Review each round before the next.
export CONCURRENCY=10
bash "$ADAPTER/scripts/run_parity.sh" 1
bash "$ADAPTER/scripts/run_parity.sh" 2
bash "$ADAPTER/scripts/run_parity.sh" 3
uv run --project "$ADAPTER" --frozen python "$ADAPTER/scripts/compare_parity.py" \
  --original "$BFB_ROOT/jobs/$PREFIX-o"{1,2,3} \
  --harbor "$BFB_ROOT/jobs/$PREFIX-h"{1,2,3}
```

For each metric, average the ten task scores within a run, then report the mean and sample standard error across runs. The comparison script also reports paired run MSE and whether the two run-score ranges overlap. For easy tasks, `gain_f005` is the mean of per-task `(f005 - init_f005) / (1 - init_f005)` over non-perfect initializations. `beats_init` counts tasks with positive Gain in each run.

## Notes & Caveats

- **Incomplete grades:** the upstream grader can report `scored` before hidden rendering finishes or drop initialization metrics on a failed replay. Both the wrapper and the comparison require successful replay and ten distinct renders with ten consistent IoUs for `scored`; Easy also requires a successful initialization replay and all four starting F-scores. The wrapper removes invalid `reward.json` files, retaining diagnostics. Harbor 0.29 excludes `reward_valid=false` from the job mean; paired analysis stops rather than averaging fewer tasks. Valid `not_submitted` and `replay_failed` outcomes remain model zeros.
- **Validation scope:** the full Docker jobs above predate this additional check. All 520 historical Docker and 70 model reports passed it offline. Rebuilding from a three-domain cache reproduced all 240 refreshed Harbor digests, and both the 240 standard tasks and ten parity builds passed Harbor 0.29.0 lint. Fresh Docker Oracle and NOP checks passed on `ict-000` and `easy-ict-000`; historical digests are not the new task digests.
- **Session end:** score the file present at session end on either side, without retrying model failures, low scores, deadline stops or reviewed agent-caused exits. There were 41 normal completions and 18 reviewed deadlines (8 original, 10 adapted). We clarified the early-stop rule after observing one adapted run 3 `ict_030` exit (137) immediately after a process termination command. All 177 gateway requests succeeded, the submission digest matched, and the verifier completed all ten views. The previous deadline-only rule admits 59/60, not three complete pairs. The table includes the reviewed early exit.
- **Exception handling:** the command above rejects exceptions by default. After checking each trajectory and gateway record, append `--reviewed-deadline TRIAL_DIR` once per confirmed 3,600 s stop or `--reviewed-agent-termination TRIAL_DIR` for individually verified agent-caused termination. A signal alone is insufficient. Keep all attempts. Stop on ambiguous or incomplete results. Diagnose a confirmed infrastructure or grading failure before retrying only that trial at most once. Public traces omit raw commands; full adjudication requires the original logs.
- **Isolation:** deny external network access during agent execution; allow only the model gateway. The interactive agent cannot see `/tests`, but submitted Python runs alongside the scoring data inside the offline verifier. It can read `/tests` during replay. The benchmark assumes rule-following submissions, not a filesystem sandbox for hostile code.
- **Report per split:** empty scenes lack `init_*` values. Harbor can treat missing keys as zero in a mixed job, so compute initialization means and Gain on Easy only.
- **Initialization:** rebuilding can vary by one ULP across CPUs. Exact hashes are intentional; do not bypass them. A separately distributed checksummed initialization bundle is not currently provided.
- **Portability:** by default, each Dockerfile installs its dependencies and checks the Blender download. On Podman hosts where Compose cannot download dependencies, run `uv run --project "$ADAPTER" --frozen python "$ADAPTER/scripts/build_runtime.py"` once, then add `--prebuilt-runtime` to generation commands. This reuses dependency layers, not target data or verifier outputs.
- **Codex:** regenerate `--split parity` tasks in a fresh directory. Only their agent images include Codex. For `--prebuilt-runtime`, first run `uv run --project "$ADAPTER" --frozen python "$ADAPTER/scripts/build_runtime.py" --codex`. The verifier and regular `default` and `easy` builds do not include the CLI.
- **Data terms:** the [v1.2 data card](https://huggingface.co/datasets/VectorZhao/BlenderFaceBench/blob/v1.2/README.md) distinguishes permission to publish FaceScape renders from permission to redistribute derived geometry. The three-subset fetch command and the adapter require no FaceScape assets. Only ICT, FLAME and MPFB are supported, even with a legacy cache or explicit task IDs. The upstream revision manifest lists all identities; this metadata is not a request for their assets. The submitted HF evidence retains historical numerical Oracle results for the original 260 tasks, not their meshes or solutions.

## Installation / Prerequisites

Use Linux x86-64, Bash, Python 3.12, [uv](https://docs.astral.sh/uv/), Harbor 0.29.0 and Docker Compose v2 for portable validation. Use the original checkout’s Harbor 0.24.0 and Podman with a Compose v2 provider for paired model runs. Each task environment requests 8 CPUs and 16 GiB of memory. The Oracle requires neither a GPU nor a model API key.

Start in the adapters repository root. Keep the benchmark and adapter in **separate virtual environments**: both expose a Python package and CLI named `blenderfacebench`.

```bash
export ADAPTER="$PWD/src/blenderfacebench"
export BFB_ROOT="$(dirname "$PWD")/BlenderFaceBench-Open"
uv tool install 'harbor==0.29.0'
uv sync --project "$ADAPTER" --frozen

# For a new checkout only. Skip this block if v1.2 is already prepared.
(
  set -e
  gh repo clone BlenderFaceBench/BlenderFaceBench-Open "$BFB_ROOT"
  cd "$BFB_ROOT"
  git switch --detach 20d8db469da1b7aff4e9f3b5854f3c92da025d8a
  uv venv --python 3.12 .venv
  uv pip sync --python .venv/bin/python --require-hashes requirements.lock
  .venv/bin/python -m blenderfacebench fetch --dest data --revision v1.2 --with-private \
    --subset ict --subset flame --subset mpfb

  # Only needed for easy and parity
  gh repo clone USC-ICT/ICT-FaceKit third_party/ICT-FaceKit
  git -C third_party/ICT-FaceKit switch --detach da5f95a607f5e6b37755b38d3385d7f2853732e5
  .venv/bin/python scripts/build_mean_face.py --facekit third_party/ICT-FaceKit --data data
)
```

For Easy and parity, start with a fresh `data` directory and build the 120 supported initializations even when evaluating a subset. The adapter pins the provenance and the 120 supported entries in `init-mean-face/manifest.json`, verifies each selected mesh and checks all 120 starting scripts. Older supersets are accepted without reading excluded initialization files.

The clone commands use [GitHub CLI](https://cli.github.com/). The adapter expects dataset commit `2cb931214415061ad61e97ff53bd359b3a6c7e2a`. `--with-private` downloads the grader inputs locally; it does not expose them to the agent.

## Troubleshooting

- **Wrong CLI or missing `fetch`:** run the fetch command inside the benchmark checkout with its own Python. Run the adapter from the adapters root with `uv run --project "$ADAPTER"`. Do not export the original checkout on `PYTHONPATH` in the adapter shell.
- **Digest mismatch:** verify the source revision and repeat the three-subset fetch command above in a fresh directory. A missing mean-face script requires the ICT-FaceKit step, not a different dataset revision.
- **Missing or failing submission:** check `verifier/report.json` and `verifier/replay.log`. The script must build the entire head from a fresh scene without reading other files. A successful preview that depends on a local asset will not replay in the verifier.

## Citation

```bibtex
@misc{zhao2026blenderfacebenchevaluatingmultimodalcoding,
  title         = {BlenderFaceBench: Evaluating Multimodal Coding Agents on Interactive Fine-Grained 3D Head Reconstruction},
  author        = {Haochen Zhao and Yuanmeng Zhang and Dawei Zhu and Yifan Li and Zimo Meng and Zheng Li and Ruitao Liu and Bowen Qin and Yuhao Cheng and Haosheng Zou and Jeff Chen and Sujian Li},
  year          = {2026},
  eprint        = {2611.36353},
  archivePrefix = {arXiv},
  primaryClass  = {cs.AI},
  url           = {https://arxiv.org/abs/2611.36353}
}
```

## Authors & Contributions

**Benchmark:** Haochen Zhao and the BlenderFaceBench co-authors listed above developed the dataset, original Harbor tasks, agent harnesses and evaluation protocol.

**Harbor adapter:** [Haochen Zhao](https://github.com/HaochenZhao) packaged the task environments, added reproducible split selection and paired-run comparison, and validated Oracle and NOP on both splits.
