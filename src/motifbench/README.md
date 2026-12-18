## MotifBench (Critic's Eye) → Harbor Adapter

## Overview

MotifBench (from *Critic's Eye: Review-Grounded Graph Reasoning for Long-Form Motif Discovery*, EMNLP 2026 Findings) evaluates **non-lexical long-document motif recovery**: given target lines from Shakespeare's *Macbeth* and the full text of the play, agents rank recurring literary motifs from a fixed candidate inventory grounded in published literary criticism (26 critical studies, 1765–2020).

- **Task type & domain:** Long-context non-lexical literary reasoning (`Knowledge & Long Context`), English.
- **Provenance & license:** [Acture/MotifBench](https://huggingface.co/datasets/Acture/MotifBench) (CC BY-NC 4.0; Folger Shakespeare Library digital edition CC BY-NC 3.0). Note that this literary benchmark is unrelated to the protein-design benchmark of the same name (`arXiv:2502.12479`); tasks are namespaced under `critics-eye/motifbench__*`.
- **Task count:** **12 tasks** (default `--granularity scene-group`), covering **270 cleaned query lines** and **449 line–motif associations** over **218 clean candidate motifs** (derived from the 314 lines / 277 motifs in `Acture/MotifBench/macbeth/macbeth.jsonl` after anti-leakage sanitization; `--granularity act` [5 tasks] and `--granularity query` [270 tasks] are also supported).
- **Main modifications for Harbor:**
  - Provides the complete *Macbeth* play (2,456 lines, ~19.6k words) as both `/app/macbeth.txt` and `/app/macbeth.pdf` under read-only `/app/`. The agent runs without network access except to its model API; Harbor installs the agent before that restriction applies. The separate verifier is offline.
  - Filters out 59 leaky motif descriptors (19 explicit Act/Scene/Line citations such as `(4.1.138)` and 40 verbatim passage-pointer descriptors) and 60 pairs with verbatim 3-gram overlap within ±15 lines, eliminating trivial regex/`grep` reward-hacking surfaces while retaining **96.4%** zero content-word overlap and **36.5%** >50-line dispersion.
  - Groups contiguous scenes within each Act into 12 balanced batch tasks (13–36 queries/task, modeled on `src/locomo`) so aggregate `Hit@5` is smooth under partial observation.

## What is MotifBench?

Most long-context benchmarks evaluate **locating** an explicitly stated answer span, which CLI agents with `grep`/`rg` saturate easily. A literary motif is stated nowhere and its realizations rarely share vocabulary; recovering it requires **assembling** scattered, non-lexically-linked passages across the full work. MotifBench anchors ground truth in 26 works of published literary criticism rather than ad-hoc annotation and evaluates ranking via **Hit@5** (primary), **Hit@1**, **Hit@10**, **MRR@20**, and **nDCG@10**. On the paper's 283-line *Macbeth* evaluation set (281 candidate motifs), the tested proprietary LLMs scored 17.0–21.6% Hit@5 zero-shot and 14.1–22.6% with retrieval augmentation ([Critic's Eye, Table 6](https://aclanthology.org/2026.findings-emnlp.470/)).

## Adapter Features

- **Zero-dependency adapter:** Pure Python standard library (`dependencies = []`); auto-downloads dataset assets from HuggingFace `Acture/MotifBench` pinned at revision `12fadc6a46aa8d2fcc7848777574122afeccf59f`, or reads a local export via `--data-dir`.
- **Dual-format full play in workspace:** Mounts complete *Macbeth* as both `/app/macbeth.txt` and searchable `/app/macbeth.pdf` (with pinned `pypdf==7.1.1`) alongside `/app/motifs.json` and `/app/queries.json` under read-only `/app/`. `[agent]` sets `network_mode = "no-network"`, so the agent cannot fetch the public ground truth; Harbor still reaches the model API and installs `mini-swe-agent` with network access. The verifier environment also sets `network_mode = "no-network"`.
- **100% deterministic verifier:** Programmatic Python scoring (`tests/verifier.py`) with no LLM judge. Missing or unreadable submissions score zero; verifier errors before scoring completes leave no reward. The verifier runs in a separate container (`environment_mode = "separate"`, `tests/Dockerfile`, no extra packages, `network_mode = "no-network"`) and reads the transferred artifact at `/workspace/predictions.json`.
- **Multi-granularity & parity support:** Supports `--granularity scene-group` (12 tasks, default), `act` (5 tasks), and `query` (270 tasks), plus `--split parity`, `--limit`, `--overwrite`, and `--task-ids`.
- **Dataset-level micro aggregation:** Includes `src/motifbench/metric.py` to compute query-micro-averaged `Hit@5` across all 270 queries.

## Generated Task Structure

```
datasets/motifbench/
├── {task_id}/                      # e.g., macbeth-act1-s1-s2 ... macbeth-act5-s4-s8
│   ├── task.toml                   # schema 1.3; agent user `agent`; separate verifier; artifact /workspace/predictions.json
│   ├── instruction.md              # Agent instructions, schema, and query lines
│   ├── environment/
│   │   ├── Dockerfile              # python:3.13-slim + pypdf==7.1.1, non-root `agent` owns /workspace, root-owned read-only /app/
│   │   ├── macbeth.txt             # Complete play (2,456 lines, Folger anchors)
│   │   ├── macbeth.pdf             # Complete play (searchable PDF)
│   │   ├── motifs.json             # 218 cleaned candidate motifs
│   │   └── queries.json            # Query lines for this task
│   ├── solution/
│   │   └── solve.sh                # Deterministic 100% oracle writing /workspace/predictions.json
│   └── tests/
│       ├── Dockerfile              # Separate verifier image: python:3.13-slim, no pip packages
│       ├── test.sh                 # Runs /tests/verifier.py
│       ├── verifier.py             # Deterministic Hit@5 / Hit@1 / Hit@10 / MRR@20 / nDCG@10 scorer
│       └── ground_truth.json       # Gold motif IDs per query line (baked into the verifier image)
└── metric.py                       # Dataset-level query-micro Hit@5 aggregation
```

Adapter code layout:
```
src/motifbench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── motifbench.yaml
├── run_motifbench_parity.yaml
├── configs/
│   └── mini_swe_agent.yaml
└── src/motifbench/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    ├── metric.py
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/
        │   └── Dockerfile
        ├── solution/
        │   └── solve.sh
        └── tests/
            ├── Dockerfile
            ├── test.sh
            └── verifier.py
```

## Run Evaluation / Harness

### Running with Datasets Registry

```bash
# Standalone Harbor CLI (uv tool install "harbor>=0.27.0")
# Use oracle agent (reference solution)
harbor run -d critics-eye/motifbench -a oracle

# Use your specified agent and model
harbor run -d critics-eye/motifbench -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

From the adapters repository root:

```bash
# Oracle verification (default agent in motifbench.yaml)
harbor run -c src/motifbench/motifbench.yaml -a oracle

# Run with a specific agent/model
harbor run -c src/motifbench/motifbench.yaml -a <agent_name> -m "<model_name>"

# Or run directly against locally generated tasks
harbor run -p datasets/motifbench -a <agent_name> -m "<model_name>"
```

### Running Individual Trial

```bash
# Single task with oracle
harbor trial start -p datasets/motifbench/macbeth-act1-s1-s2 -a oracle

# Single task with the parity agent (the pinned job is run_motifbench_parity.yaml)
harbor trial start -p datasets/motifbench/macbeth-act1-s1-s2 -a mini-swe-agent -m "openai/gpt-5.4-mini-2026-03-17"
```

## Usage: Create Task Directories

```bash
cd src/motifbench
uv run motifbench --output-dir ../../datasets/motifbench
```

`Acture/MotifBench` is pinned at revision `12fadc6a46aa8d2fcc7848777574122afeccf59f`. `uv run motifbench --output-dir ../../datasets/motifbench` downloads that revision and works out of the box without `--data-dir`. The default `--output-dir` is `datasets/motifbench` at the adapters repository root (`src/motifbench/src/motifbench/main.py` is four parents below that root).

To regenerate from a local export instead, pass `--data-dir`:

```bash
cd src/motifbench
uv run motifbench --data-dir /path/to/motifbench_harbor/macbeth --output-dir ../../datasets/motifbench --overwrite
```

Available flags:
- `--output-dir` — Directory to write generated tasks (defaults to `datasets/motifbench` at the repo root)
- `--data-dir` — Optional local directory containing `macbeth_full.txt`, `macbeth_full.pdf`, `macbeth_clean.jsonl`, and `motifs_clean.json`
- `--granularity` — `scene-group` (12 tasks, default), `act` (5 tasks), or `query` (270 tasks)
- `--split` — `full` (default) or `parity`
- `--limit` — Generate only the first N tasks
- `--overwrite` — Overwrite existing tasks
- `--task-ids` — Only generate specific task IDs

## Comparison with Original Benchmark (Parity)

Parity experiments follow Harbor **Scenario 2**. Both sides run `mini-swe-agent==2.2.8` with the dated snapshot `openai/gpt-5.4-mini-2026-03-17` and `reasoning_effort: none`, through LiteLLM chat completions (`model_api_format = openai_chat_completions`) against the official OpenAI endpoint, with an 1800 s agent timeout and concurrency 3. They read the same cleaned export (`macbeth_full.txt`, `macbeth_full.pdf`, `motifs_clean.json`, `macbeth_clean.jsonl`) and the same rendered `instruction.md`, whose read-only inputs are `/app/macbeth.txt`, `/app/macbeth.pdf`, `/app/motifs.json`, and `/app/queries.json`.

- **Original side:** `scripts/motifbench_harbor/run_parity_mini_swe_agent.py` from [`Acture/critics-eye@2f2ce1edd85e86150942f3f9e93abdaa226f3837`](https://github.com/Acture/critics-eye/tree/2f2ce1edd85e86150942f3f9e93abdaa226f3837). It rebuilds the Harbor tasks, stages the `/app` inputs, scores with `scripts/motifbench_harbor/evaluate.py`, and writes `result_original_trial{n}.json`.
- **Harbor side:** Harbor 0.27.0 installed from PyPI (`uv tool install harbor`), running `src/motifbench/run_motifbench_parity.yaml`.
- **Protocol:** 3 runs per side over all 12 scene-group tasks (270 queries), interleaved original → Harbor.
- **Symmetry checks:** All 42 original/Harbor step-0 prompt pairs (a 6-task sanity pair plus 3×12) are byte-identical. Every API response reports `gpt-5.4-mini-2026-03-17` with 0 reasoning tokens. No agent errors or regrades occurred. An offline rescore of every saved `predictions.json` file on both sides against the committed verifiers has max absolute difference 0.
- **Output example:** The parity runs used the earlier `instruction.md` output example, which exposed one gold label (`ftln-0004` → `motif_100`). No saved `ftln-0004` ranking in the six runs contains `motif_100`, so it earned no direct hits. The example now uses non-query line IDs and placeholder motif IDs.
- **Motif citation:** Both sides ran with `motif_28`'s earlier descriptor, which ended in `(iv.iii.138–39)` and so pointed at gold query `ftln-1891` (4.3.138). Harbor run 3 ranked `motif_28` first there, and it was that query's only top-5 gold; without it, that run has 69 instead of 70 hits and the Harbor micro mean is 0.2556 instead of 0.2568. No other run ranked `motif_28` in the top 5 for `ftln-1891`. The adapter now strips such citations at generation time.
- **Oracle / NOP:** 1.0000 and 0.0000 on all 12 tasks. `harbor lint` returns no findings.

Primary `Hit@5 (micro)` is `score_sum / 270`. `Hit@5 (macro)` is the unweighted mean of the 12 task rewards. Values are mean ± sample SEM (`stdev / sqrt(3)`). Run ranges overlap on every metric (`max(original) >= min(harbor)` and `max(harbor) >= min(original)`). This fixed-condition interleaved rerun did not reproduce the earlier score and model-call-count gaps. Overlap over 3 runs covers only the tested configuration; it is not a proof of strict equivalence under untested conditions.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| mini-swe-agent@2.2.8 | openai/gpt-5.4-mini-2026-03-17 | Hit@5 (micro) | 3 | 12 (100%, 270 queries) | 0.2593 ± 0.0161 | 0.2568 ± 0.0045 |
| mini-swe-agent@2.2.8 | openai/gpt-5.4-mini-2026-03-17 | Hit@1 (micro) | 3 | 12 (100%, 270 queries) | 0.0716 ± 0.0049 | 0.0790 ± 0.0033 |
| mini-swe-agent@2.2.8 | openai/gpt-5.4-mini-2026-03-17 | Hit@10 (micro) | 3 | 12 (100%, 270 queries) | 0.2642 ± 0.0173 | 0.2568 ± 0.0045 |
| mini-swe-agent@2.2.8 | openai/gpt-5.4-mini-2026-03-17 | MRR@20 (micro) | 3 | 12 (100%, 270 queries) | 0.1413 ± 0.0064 | 0.1427 ± 0.0040 |
| mini-swe-agent@2.2.8 | openai/gpt-5.4-mini-2026-03-17 | nDCG@10 (micro) | 3 | 12 (100%, 270 queries) | 0.1271 ± 0.0078 | 0.1273 ± 0.0042 |
| mini-swe-agent@2.2.8 | openai/gpt-5.4-mini-2026-03-17 | Hit@5 (macro) | 3 | 12 (100%, 270 queries) | 0.2661 ± 0.0127 | 0.2618 ± 0.0083 |

Per-run values (runs 1–3):

| Metric | Original | Harbor |
|--------|----------|--------|
| Hit@5 (micro) | 0.2556, 0.2333, 0.2889 | 0.2481, 0.2630, 0.2593 |
| Hit@1 (micro) | 0.0815, 0.0667, 0.0667 | 0.0741, 0.0852, 0.0778 |
| Hit@10 (micro) | 0.2593, 0.2370, 0.2963 | 0.2481, 0.2630, 0.2593 |
| MRR@20 (micro) | 0.1475, 0.1285, 0.1480 | 0.1382, 0.1506, 0.1394 |
| nDCG@10 (micro) | 0.1282, 0.1130, 0.1400 | 0.1228, 0.1358, 0.1233 |
| Hit@5 (macro) | 0.2685, 0.2430, 0.2869 | 0.2486, 0.2771, 0.2596 |

Per-task `Hit@5` (exact hit totals across 3 runs): Harbor wins on 4 tasks, the original wins on 6, and 2 tie. Per-task scores (13–36 queries each) vary widely between runs on both sides. For example, `macbeth-act1-s6-s7` ranges from 0.100 to 0.567 on the original side.

| Task | Queries | Original | Harbor |
|------|---------|----------|--------|
| `macbeth-act1-s1-s2` | 13 | 0.256 | 0.308 |
| `macbeth-act1-s3` | 26 | 0.205 | 0.128 |
| `macbeth-act1-s4-s5` | 36 | 0.130 | 0.065 |
| `macbeth-act1-s6-s7` | 30 | 0.300 | 0.478 |
| `macbeth-act2-s1-s2` | 26 | 0.192 | 0.282 |
| `macbeth-act2-s3-s4` | 17 | 0.176 | 0.196 |
| `macbeth-act3-s1-s2` | 23 | 0.406 | 0.406 |
| `macbeth-act3-s4-s6` | 21 | 0.444 | 0.333 |
| `macbeth-act4-s1-s2` | 20 | 0.183 | 0.133 |
| `macbeth-act4-s3` | 17 | 0.314 | 0.255 |
| `macbeth-act5-s1-s3` | 18 | 0.296 | 0.296 |
| `macbeth-act5-s4-s8` | 23 | 0.290 | 0.261 |

- **Adapter PR:** <https://github.com/harbor-index/adapters/pull/35>
- **Dataset Registry PR:** <https://github.com/harbor-framework/harbor-datasets/pull/301>
- **Parity Experiments PR:** <https://huggingface.co/datasets/harborframework/parity-experiments/discussions/302>. Artifacts follow the `adapters/motifbench/` layout: `original_parity/`, `harbor_parity/`, `oracle/`, `nop/`, `sanity/` and `results_collection/result_{original,harbor}_trial{1,2,3}.json`. The Oracle and NOP job directories are under `adapters/motifbench/oracle/` and `adapters/motifbench/nop/`.
- **Artifact mirror (Hugging Face):** complete 2026-12-14 archive (1,935 files) at <https://huggingface.co/datasets/Acture/motifbench-parity-experiments/tree/7b510fb6d24c50cc80ba1bff5720a79e033e67ba/adapters/motifbench>; Oracle job result at <https://huggingface.co/datasets/Acture/motifbench-parity-experiments/blob/7b510fb6d24c50cc80ba1bff5720a79e033e67ba/adapters/motifbench/oracle/job/result.json>. The superseded 2026-11-23 snapshot is kept in the history at commit `3dd66e1c059dde5ce0fd70b633a61262a13d7d1d`.
- **Upstream Scenario-2 Harness:** <https://github.com/Acture/critics-eye/tree/2f2ce1edd85e86150942f3f9e93abdaa226f3837>

Reproduction commands. Upstream, from `Acture/critics-eye@2f2ce1edd85e86150942f3f9e93abdaa226f3837`. `--mode oracle` and `--mode dry-run` do not call a paid API (when `--data-dir` is omitted, the pinned revision `Acture/MotifBench@12fadc6a46aa8d2fcc7848777574122afeccf59f` is downloaded automatically):

```bash
python3 scripts/motifbench_harbor/run_parity_mini_swe_agent.py \
  --mode oracle \
  --granularity scene-group \
  --split parity \
  --runs 1 \
  --output-dir /tmp/motifbench-oracle
```

`--mode dry-run` only stages `/app` and the instruction text. The paid path is `--mode mini-swe --split full --model openai/gpt-5.4-mini-2026-03-17 --reasoning-effort none --agent-version 2.2.8 --timeout-sec 1800 --concurrency 3`. Set the environment variable named `OPENAI_API_KEY` in the process environment before launching. Do not print it. Repeat `--output-dir` for `run1`, `run2`, and `run3`, interleaving with the Harbor runs.

Harbor side, from this repository root, with the standalone Harbor CLI. The same environment variable is read through `model_api_key_name`:

```bash
uv tool install harbor   # Harbor 0.27.0 from PyPI was used for the measured runs
harbor run -c src/motifbench/run_motifbench_parity.yaml --job-name motifbench-parity-run1
harbor run -c src/motifbench/run_motifbench_parity.yaml --job-name motifbench-parity-run2
harbor run -c src/motifbench/run_motifbench_parity.yaml --job-name motifbench-parity-run3
```

## Notes & Caveats

- **Anti-leakage sanitization:** From the 277 raw motifs and 585 line rows in `Acture/MotifBench` (`macbeth/macbeth.jsonl`), the cleaning pipeline removes 19 motifs containing explicit Act/Scene/Line citations, 40 passage-pointer descriptors (e.g., `"the passage at 1.2.40"`, `"the line 'he loves us not'"`), and 60 local-window (±15 lines) verbatim 3-gram pairs. This yields 218 motifs, 270 query lines, and 449 pairs with 96.4% zero content-word overlap and 36.5% >50-line dispersion. The scrub missed one citation, `motif_28`'s `(iv.iii.138–39)`; the adapter strips such act.scene.line citations from descriptors at generation time. The export stays pinned, and the parity runs used the earlier descriptor on both sides.
- **Frequency baseline:** MotifBench draws every query from one play, so a few work-level motifs recur across all acts. Predicting the five most frequent gold motifs from the other 11 tasks therefore scores **126/270 = 0.467 Hit@5**, above both parity sides. This reflects the expected motif distribution of a single work rather than leakage; the benchmark's discriminative signal lies in recovering the less frequent, line-specific motifs. Parity compares the two harnesses, not model ability.
- **Partial observation:** Published criticism is selective rather than exhaustive; an unrecorded motif is not necessarily wrong. Accordingly, the primary metric is query-averaged **Hit@5** (top-5 recovery), which is monotonic under additional valid observations.
- **Verifier isolation:** `task.toml` uses schema 1.3, `artifacts = ["/workspace/predictions.json"]`, and `[verifier] environment_mode = "separate"`. The verifier environment sets `network_mode = "no-network"`. Harbor copies the artifact into the verifier container at `/workspace/predictions.json`; `tests/Dockerfile` bakes `test.sh`, `verifier.py`, and `ground_truth.json` into `/tests/` with no extra packages.
- **Offline agent:** The MotifBench export, including the gold motifs, is public on Hugging Face, so `[agent]` sets `network_mode = "no-network"`. Harbor applies `[agent]` only to `agent.run()`: `agent.setup()` keeps the default public `[environment]` baseline, so installing the agent still works, and for installed agents Harbor adds the model API host (e.g. `api.openai.com` for mini-swe-agent with `openai/...`) to an allowlist. The oracle and the verifier need no network. Phase overrides need an environment with dynamic network policy (Harbor's network-policy docs list e.g. Docker, Daytona, Modal, E2B); on Docker this needs the host kernel's nftables `fib` support (`CONFIG_NFT_FIB_INET`), as the offline verifier already does. Docker Desktop for macOS may lack it; use a Linux host whose kernel has it. The reported parity runs predate this setting and ran with the agent online; none of the 36 agent trajectories on either side contains a URL or a network command.
- **Non-root agent:** Following Harbor's `hello-world-non-root-user` example, `task.toml` sets `[agent] user = "agent"` and `[verifier] user = "root"`. The Dockerfile creates `agent` with a home directory and gives it `/workspace`; `/app` stays root-owned with write permission removed, so the agent cannot modify, chmod, replace, or delete the inputs. Harbor installs agents with root steps where needed and runs the agent, including the oracle's `solve.sh`, as `agent`. The verifier reads only `/tests/ground_truth.json` and the transferred `/workspace/predictions.json` in its own container. The reported Harbor-side parity runs predate this change and ran the agent as root; the inputs, instruction, and scoring are unchanged.
- **Reward schema:** `verifier.py` writes `/logs/verifier/reward.json` with `"reward"` (`Hit@5`) as the alphabetically first key, alongside `score_hit_at_1`, `score_hit_at_5`, `score_hit_at_10`, `score_mrr_at_20`, `score_ndcg_at_10`, `score_sum`, and `total_queries`.
- **`--split parity`:** For `scene-group` and `act` granularity, `--split parity` produces the same full task set as `--split full` (12 and 5 tasks). Only `--granularity query` samples: it selects a deterministic stratified subset of 50 queries (10 per Act). The reported parity uses `scene-group` with all 12 tasks.
- **Reusing an output directory:** Harbor runs every task directory under the dataset path, and `--overwrite` replaces only the tasks the current run generates. Generating a different granularity or split into a directory that already holds tasks leaves the earlier ones in place (12 scene groups plus 50 query tasks gives 62). The adapter logs a warning listing those directories; remove them or use an empty `--output-dir`.
- **Trials without a reward:** Harbor 0.27.0/0.28.0 drops trials without a valid reward before computing dataset metrics, whether it uses `metric.py` (published dataset packages) or its per-key mean (local `path` datasets). A trial loses its reward only when it errors: the environment fails to build or start, an agent or LLM API error that Harbor's error policy marks as ungradable or reward-invalid, or the verifier fails, times out, or writes no `reward.json`. Agent timeouts and non-zero agent exits are still graded, and missing or invalid predictions score 0.0. Such a trial is listed under `exception_stats` in the job's `result.json`, but the metric covers only the scored trials, so check that `stats.evals.<key>.n_trials` (trials with a valid reward) equals `n_total_trials` (12 for the scene groups, 50 for the query parity split). In every reported parity run, all 12 trials on both sides have a reward, covering all 270 queries.
- **Licensing:** Primary text derives from the Folger Digital Edition of *Macbeth* (CC BY-NC 3.0); dataset release is CC BY-NC 4.0.

## Installation / Prerequisites

- Docker installed and running
- Standalone Harbor CLI from PyPI: `uv tool install harbor` (parity measured with Harbor 0.27.0)
- Python 3.12+ with `uv`:
  ```bash
  cd src/motifbench
  uv sync
  ```

## Troubleshooting

- **Verifier reports `reward = 0.0` immediately:** Check `/logs/verifier/grading_details.json` for `load_error`. The separate verifier reads `/workspace/predictions.json`, the path declared in `artifacts`. Ensure the agent wrote a valid JSON object there keyed by `line_id` (e.g., `"ftln-0001"`) with lists of valid `motif_id` strings from `/app/motifs.json`.
- **HuggingFace download failure:** The default pin is `Acture/MotifBench` at `12fadc6a46aa8d2fcc7848777574122afeccf59f`. If that download fails, pass `--data-dir` pointing at a directory that contains `macbeth_full.txt`, `macbeth_full.pdf`, `macbeth_clean.jsonl`, and `motifs_clean.json`.

## Citation

```bibtex
@inproceedings{sun2026criticseye,
  title     = {Critic's Eye: Review-Grounded Graph Reasoning for Long-Form Motif Discovery},
  author    = {Sun, Xinyu and Yin, Zhangyue and Wang, Xin},
  booktitle = {Findings of the Association for Computational Linguistics: EMNLP 2026},
  year      = {2026}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Xinyu Sun](mailto:sunxy23@m.fudan.edu.cn).

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines

## Acknowledgement

API spend for the parity experiments was $1.20: the 3×12 parity runs cost $0.5083 on the original side and $0.5032 on Harbor, and a 6-task sanity pair cost $0.1886.
