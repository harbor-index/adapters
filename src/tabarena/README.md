# TabArena

## Overview

The `tabarena` adapter generates the official **TabArena-Lite v0.1** selection: 51 datasets, one native outer split each (repeat 0, fold 0). Adapter and dataset names are both `tabarena`.

## What is TabArena?

[TabArena](https://github.com/autogluon/tabarena) is a living benchmark for tabular machine learning. Systems fit on training data and predict held-out rows. This adapter pins source revision `bfa8c50c17885e5b722d75ce5bcb5db3822257a3`, preserving native splits, class ordering, test permutation and scoring.

## Adapter Features

Agents receive typed `train.json` and public feature metadata. They fit a model and write `/workspace/submission/predict.py` plus fitted artifacts and a reproducible `train.py`. The frozen predictor runs as `python predict.py QUERY_DIRECTORY OUTPUT_JSON`; it reads feature-only `test.json` and returns `classes` and an N×K `predictions` matrix (N×1 for regression).

Raw `native_error` is binary 1−AUROC, multiclass log loss, or regression RMSE; lower is better. Errors remain per dataset. `metric_optimal` compares against the same scorer's exact optimum, including its floating-point log-loss floor. It is an oracle diagnostic, not learned-model performance.

## Generated Task Structure

```text
tabarena/<task-id>/
├── task.toml, instruction.md
├── environment/Dockerfile, data/  # training inputs
├── solution/                    # privileged reference outputs
└── tests/                       # protected labels and native verifier
```

## Run Evaluation / Harness

Registry publication is pending; use local tasks. All commands below assume the working directory is `src/tabarena`. After installation and generation:

```bash
harbor run -c run_tabarena.yaml
```

The Modal config defaults to oracle and includes a standard Claude Code alternative. Select an authorized Modal profile/environment first. The oracle should report `metric_optimal` 1.000 and `native_error` 0.000 over all 51 trials.

## Usage: Create Task Directories

```bash
uv run tabarena --output-dir datasets/tabarena
```

Use `--limit`, `--task-ids` or `--overwrite` as needed. `--split parity` generates only the 12-task parity subset (see below). Downloads default to `$XDG_CACHE_HOME/harbor/tabarena` or `~/.cache/harbor/tabarena`; `--cache-dir` overrides this. Original metadata bytes, source URLs and hash pins are bundled.

## Comparison with Original Benchmark (Parity)

Parity was run with `claude-code@2.1.333` + `us.anthropic.claude-haiku-5-5` (Amazon Bedrock), 9 runs per side, with identical agent version, model, instruction, image and limits on both sides (3600 s, 2 CPUs, 4 GiB, no web tools).

- **Subset:** 12 of 51 tasks (5 binary, 3 multiclass, 4 regression), sampled with `random.Random(42)` within each problem type ([`parity_subset.json`](src/tabarena/data/parity_subset.json)).
- **Original side:** TabArena has no agent harness, so [joebaumann/tabarena@harbor-parity](https://github.com/joebaumann/tabarena/tree/harbor-parity) wraps the same agent as an upstream `ExternalSystemModel`: TabArena's `OpenMLTaskWrapper` loads the data and official split, `fit_custom` drives fitting and the native test shuffle, and `experiment_runner.evaluate` scores the frozen `predict.py`.
- **Metric:** per run, mean improvability over the subset, (error − best) / error × 100%, with `best` the best published TabArena-v0.1 default-config error on that fold ([`scripts/tabarena_v01_fold0_defaults.csv`](scripts/tabarena_v01_fold0_defaults.csv)). Failed submissions are imputed with the default RandomForest error, as in the TabArena paper; none were needed (all 216 trials were scored).

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| claude-code@2.1.333 | us.anthropic.claude-haiku-5-5 | Mean improvability (%) | 9 | 12 (23.5%) | 3.7298 ± 0.3679 | 3.6397 ± 0.3884 |

Results: [parity-experiments discussion 345](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/345). Dataset: [harbor-datasets PR 74](https://huggingface.co/datasets/harborframework/harbor-datasets/discussions/74).

Reproduction (working directory `src/tabarena`; Bedrock credentials `AWS_BEARER_TOKEN_BEDROCK`, `AWS_REGION=us-east-1`):

```bash
uv run tabarena --split parity --output-dir datasets/tabarena-parity
harbor run -c tabarena_parity.yaml --job-name tabarena-parity-run1        # Harbor side; one job per run
python harbor_parity/run_parity.py --tasks-dir <adapter>/datasets/tabarena-parity \
  --output-dir parity-runs/run1 --run-label run1                          # original side, in the fork
python scripts/parity_aggregate.py --reference scripts/tabarena_v01_fold0_defaults.csv \
  --subset src/tabarena/data/parity_subset.json \
  --harbor jobs/tabarena-parity-run1 ... --native <fork>/parity-runs/run1 ... --output parity_summary.json
```

Native oracle cross-validation instructions are in [scripts/NATIVE.md](scripts/NATIVE.md). To reproduce Harbor oracle validation (not model parity), run `harbor run -c run_tabarena.yaml`.

## Notes & Caveats

The oracle uses privileged reference outputs through ordinary prediction and scoring; it does not demonstrate learned generalization. The adapter adds a CLI-agent fitting interface, not the paper's prescribed model/HPO experiments.

Test features are withheld until prediction; test labels remain in a separate verifier environment. Prediction runs unprivileged with a read-only bundle and no network. Fitting allows only the harness-selected inference host; package-install hosts are available during setup only. Codex and Claude Code are the supported standard-agent routes; other agents may need additional setup hosts in `task.toml`. Runtime limits are 3600 seconds fitting, two CPUs, 4 GiB memory, 180 seconds prediction and a 256 MiB bundle.

Only the Lite split is included. Dataset licenses and citations are preserved; review redistribution terms before publishing generated data. No upstream scoring fixes are applied.

## Installation / Prerequisites

Requires Python 3.12, uv and Modal credentials. From the repository root:

```bash
cd src/tabarena
uv sync --locked
uv tool install 'harbor[modal]==0.26.0' --with 'modal==1.6.4'
```

## Troubleshooting

Run from `src/tabarena` to resolve config paths. Modal permission errors require an authorized profile/environment. Hash mismatches indicate corrupt or changed source assets. Invalid predictor outputs are reported in verifier logs.

## Citation

```bibtex
@article{erickson2026tabarena,
  title   = {TabArena: A Living Benchmark for Machine Learning on Tabular Data},
  author  = {Erickson, Nick and Purucker, Lennart and Tschalzev, Andrej and Holzm{\"u}ller, David and Desai, Prateek and Salinas, David and Hutter, Frank},
  journal = {Advances in Neural Information Processing Systems},
  volume  = {38},
  year    = {2026}
}
```

## Authors & Contributions

Benchmark: Nick Erickson, Lennart Purucker and coauthors cited above. Adapter: Joachim Baumann (joachimbaumann1@gmail.com).
