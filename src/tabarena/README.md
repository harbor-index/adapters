# TabArena

## Overview

The `tabarena` adapter generates the official **TabArena-Lite v0.1** selection: 51 datasets, one native outer split each (repeat 0, fold 0). Adapter and dataset names are both `tabarena`.

## What is TabArena?

[TabArena](https://github.com/autogluon/tabarena) is a living benchmark for tabular machine learning. Systems fit on training data and predict held-out rows. This adapter pins source revision `bfa8c50c17885e5b722d75ce5bcb5db3822257a3`, preserving native splits, class ordering, test permutation and scoring.

## Adapter Features

Agents receive typed `train.json` and public feature metadata. They fit a model and write `/workspace/submission/predict.py` plus fitted artifacts and a reproducible `train.py`. The frozen predictor runs as `python predict.py QUERY_DIRECTORY OUTPUT_JSON`. It reads feature-only `test.json` and returns `classes` and an N×K `predictions` matrix (N×1 for regression). To allow for float32 rounding, the verifier accepts probability rows that sum to one within `1e-6` and scores the values unchanged.

Harbor reads a single higher-is-better reward from `/logs/verifier/reward.txt`. For native error `e` and the [best reference error](src/tabarena/task-template/tests/tabarena_v01_fold0_defaults.csv) `b` on the same task, reward is 1 when `e ≤ b` (including zero), otherwise `b / e`. Invalid submissions receive zero. If trusted inputs cannot be loaded or the verifier fails, the trial remains unscored.

The verifier records the unmodified `native_error` (binary 1−AUROC, multiclass log loss or regression RMSE) and `metric_optimal` in `/logs/verifier/result.json`. Lower error is better. Only `metric_optimal` checks exact equality with the scorer's optimum, including the floating-point log-loss floor.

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

The Modal config defaults to oracle and includes a standard Claude Code alternative. Select an authorized Modal profile/environment first. The oracle should report a mean reward of 1.000 over all 51 tasks.

## Usage: Create Task Directories

```bash
uv run tabarena --output-dir datasets/tabarena
```

Use `--limit`, `--task-ids` or `--overwrite` as needed. `--split parity` generates only the 12-task parity subset (see below). Downloads default to `$XDG_CACHE_HOME/harbor/tabarena` or `~/.cache/harbor/tabarena`; `--cache-dir` overrides this. Original metadata bytes, source URLs and hash pins are bundled.

## Comparison with Original Benchmark (Parity)

Both sides used Harbor 0.26.0 on Modal with the same agent, model, instruction, image and limits (3600 s, 2 CPUs, 4 GiB, no web tools). [Anthropic](https://platform.claude.com/docs/en/models/haiku-5-5/migration-guide) publishes `claude-haiku-5-5` as a fixed model ID without a date suffix. [Amazon Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.html) lists `us.anthropic.claude-haiku-5-5` as its US inference profile.

- **Subset** — We sampled 12 of 51 tasks (5 binary, 3 multiclass, 4 regression) with `random.Random(42)` within each problem type. See [the fixed task list](src/tabarena/data/parity_subset.json).
- **Original side** — TabArena has no agent harness. The adapter author implemented a [Scenario 2 wrapper in a pinned fork](https://github.com/joebaumann/tabarena/tree/154760f69bda306c9ffa807f8ab66b721171dcc0/harbor_parity) of TabArena at `bfa8c50`. It runs Claude Code as an `ExternalSystemModel`. TabArena's `OpenMLTaskWrapper` supplies the data and split, `fit_custom` drives fitting and test shuffling, and `experiment_runner.evaluate` scores the frozen predictor.
- **Results** — We derived rewards offline from all 216 published native errors, with no new agent runs. Each run averages 12 task rewards. The table reports the mean and sample SEM across nine runs per side. The reward ranges overlap (original 0.9444–0.9803, Harbor 0.9464–0.9791).

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| claude-code@2.1.333 | claude-haiku-5-5 | Mean reward ↑ | 9 | 12 (23.5%) | 0.9627 ± 0.0037 | 0.9636 ± 0.0039 |
| claude-code@2.1.333 | claude-haiku-5-5 | Mean improvability (%) ↓ | 9 | 12 (23.5%) | 3.7298 ± 0.3679 | 3.6397 ± 0.3884 |

[Adapter PR](https://github.com/harbor-index/adapters/pull/9) · [Dataset PR](https://huggingface.co/datasets/harborframework/harbor-datasets/discussions/74) · [Parity discussion](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/345) · [Result files](https://huggingface.co/datasets/joebaumann/tabarena-parity-experiments/tree/76779eaec4637a9165fa092887d155d2ed60c5c0/adapters/tabarena)

To reproduce the table without model calls, download the result files and run from `src/tabarena` with `RESULTS` pointing to the downloaded `adapters/tabarena` directory.

```bash
python scripts/parity_aggregate.py --native "$RESULTS"/original_parity/run*.json \
  --harbor "$RESULTS"/harbor_parity/run*.json --output parity_summary.json
```

The published runs predate the removal of dataset names and source identifiers from agent inputs on both sides. Report fresh runs separately.

For fresh trials, check out `55fb410043e68004977741f0b4df7ee781dec2e7` in the fork and follow its [setup instructions](https://github.com/joebaumann/tabarena/blob/55fb410043e68004977741f0b4df7ee781dec2e7/harbor_parity/README.md). This revision leaves prediction setup failures unscored. Set `FORK` to that checkout's absolute path and configure Bedrock credentials (`AWS_BEARER_TOKEN_BEDROCK`, `AWS_REGION=us-east-1`). Generate the tasks once, then repeat both run commands with distinct run names.

```bash
uv run tabarena --split parity --output-dir datasets/tabarena-parity
harbor run -c tabarena_parity.yaml --job-name tabarena-parity-run1
PYTHONPATH="$FORK/packages/tabarena/src:$FORK/packages/bencheval/src" \
  "$FORK/.venv-parity/bin/python" "$FORK/harbor_parity/run_parity.py" \
  --tasks-dir "$PWD/datasets/tabarena-parity" --output-dir "$PWD/parity-runs/run1" --run-label run1
python scripts/parity_aggregate.py --native parity-runs/run* \
  --harbor jobs/tabarena-parity-run* --output parity_summary.json
```

Native oracle cross-validation instructions are in [scripts/NATIVE.md](scripts/NATIVE.md). Harbor 0.28.0 on Modal scored all 51 oracle tasks at 1.0 with the updated inputs. An earlier, separate RMSE overflow check scored 0.0. To reproduce the oracle with that version while keeping the parity installation unchanged, run

```bash
uvx --python 3.12 --from 'harbor[modal]==0.28.0' --with 'modal==1.6.4' harbor run -c run_tabarena.yaml -p datasets/tabarena
```

## Notes & Caveats

The reward adapts [TabArena improvability](https://arxiv.org/html/2506.16791v1) to a fixed comparison set of eight published v0.1 default configurations on fold 0. For valid submissions, reward equals `1 − improvability (%) / 100`. It gives full credit for matching or beating the reference, so use native errors to distinguish stronger predictions. Only the secondary improvability calculation substitutes the default RandomForest error for invalid submissions. All reported trials were scored without imputation.

On `hiva_agnostic`, predicting the training class frequencies alone earns approximately 1.0 reward because the best of the eight defaults is the Dummy classifier.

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
