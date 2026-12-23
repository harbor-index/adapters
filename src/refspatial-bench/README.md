# RefSpatial-Bench → Harbor Adapter

## Overview

Can a model locate an object described by a person in a cluttered indoor photograph, or identify an available spot where an object can be placed? This adapter converts all 200 English-language examples from [BAAI/RefSpatial-Bench](https://huggingface.co/datasets/BAAI/RefSpatial-Bench) into individual Harbor tasks. Each task provides a referring expression and a single RGB image. The model predicts image coordinates, which an independent verifier evaluates against the original annotation.

| Task | Count | What counts as a hit | In the Unseen slice |
|---|---:|---|---:|
| Location | 100 | A point on the requested object | 21 |
| Placement | 100 | A point inside a valid free region | 56 |
| **Total** | **200** | | **77** |

All 77 Unseen examples are also present in either Location or Placement. To identify these overlapping examples, the adapter matches the image, mask, object, prompt, answer instructions and reasoning depth. Unseen membership is stored in the task metadata, ensuring that every example is counted exactly once in the full benchmark score.

[Adapter PR #94](https://github.com/harbor-index/adapters/pull/94) · [Dataset PR #360](https://github.com/harbor-framework/harbor-datasets/pull/360) · [Parity PR #354](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/354) · [Experiment records](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/tree/c2d4def68ef6d610a796a660518f7c1bade2363a/adapters/refspatial-bench)

## What is RefSpatial-Bench?

Developed by the [RoboRefer authors](https://arxiv.org/abs/2506.04308), RefSpatial-Bench evaluates spatial reasoning in scenes with multiple objects or regions that may partially satisfy a description. Questions span one to five reasoning steps. For example, Location 000 requires the model to identify an orange box, whereas Placement 001 asks it to find available space on the second shelf of a wooden shelving unit. Simply pointing to the shelving unit is insufficient to show that the chosen location is free.

The expected answer is a list of normalized `(x, y)` coordinate pairs. On a 640 × 480 image, for example, `[(0.5, 0.25)]` corresponds to pixel `(320, 120)`. A prediction is considered a hit if the original mask has a positive value at that pixel. A single-point prediction receives a reward of either 0 or 1; if two out of three predicted points fall within the mask, the reward is 2/3. The final benchmark score is the arithmetic mean of the individual task rewards, regardless of how many points each task response contains.

## Adapter Features

- **Reproducible inputs.** At [dataset revision `5cb4c34`](https://huggingface.co/datasets/BAAI/RefSpatial-Bench/tree/5cb4c34a36c09962442fc5b76e2e462b75008329), the [generator](src/refspatial_bench/adapter.py) verifies all three Parquet files using their SHA-256 digests. The source PNG or JPEG bytes are retained without modification, and task IDs are constructed from the source split and the zero-padded row ID.
- **Separate grading.** The agent receives the scene and the input and output paths. The host transfers `/workspace/answer.txt` to a separate verifier that holds the target mask and has no network access.
- **Agent setup.** Harbor can download dependencies during setup. During execution, `[agent]` uses `network_mode = "allowlist"` with no task-specific hosts. Harbor 0.28.0 ran the built-in Codex agent against a local vision model on two tasks. Provider access and automatic host allowlisting remain untested. The paired DeepSeek agent made its requests from the host.
- **Reference and negative controls.** The Oracle outputs the normalized coordinates of the center of a labeled pixel, whereas the no-op agent produces no answer. Together, these controls validate the artifact path and both endpoints of the reward scale.
- **One shared model client.** The [Harbor agent](parity/ds_harbor.py) loads the image and processes the file instruction, forwarding the original prompt and answer suffix to the [same request builder](parity/ds_point.py) as RoboRefer. Communication with the model provider occurs exclusively on the host.

## Generated Task Structure

The directory tree below illustrates the first Location task. If the source image is a JPEG, it is stored as `scene.jpg`. In Harbor, this task is identified as `baai/refspatial-bench-location-000`.

```text
refspatial-bench-location-000/
├── task.toml
├── instruction.md
├── environment/
│   ├── Dockerfile
│   └── scene.png
├── solution/
│   ├── solve.sh
│   └── point.txt
└── tests/
    ├── Dockerfile
    ├── grade.py
    ├── target.bin
    └── test.sh
```

The source ID, split, reasoning step count and Unseen flag are stored in `task.toml`. To evaluate a response, the [verifier](src/refspatial_bench/task-template/tests/grade.py) obtains the image width and height from `target.bin` and decompresses the binary mask. The numeric reward is then saved by `test.sh` to `/logs/verifier/reward.txt`.

## Run Evaluation / Harness

Execute the following Bash commands from `src/refspatial-bench` within the adapters repository, after configuring the host environment using the [installation steps](#installation--prerequisites). Since these commands operate on local task directories, they can be run before the dataset is published to the registry.

```bash
refspatial-bench --output-dir datasets/refspatial-bench
refspatial-bench --split parity --output-dir datasets/refspatial-parity

harbor run -p datasets/refspatial-bench -a oracle -n 8 -k 1 --max-retries 0
harbor run -p datasets/refspatial-parity -a nop -n 2 -k 1 --max-retries 0
```

For an individual task, use `harbor trial start -p datasets/refspatial-bench/refspatial-bench-location-000 -a oracle`. Review the job summary in `jobs/` together with the trial's `verifier/reward.txt`, paying attention to both the reward and the exception count.

On 2026-12-14, we reran both controls at adapter commit `d2147ec` using [Harbor 0.28.0](https://github.com/harbor-framework/harbor/releases/tag/v0.28.0) and Docker 27.5.1. The separate verifier awarded 1 on all 200 Oracle tasks and 0 on the same 20 no-op tasks used in the original evaluation. The table reports the two complete runs. An earlier attempt exhausted the host's Docker network address pools, so we lowered concurrency and reran both sets in full.

| Control | Evaluated tasks | Mean reward | Exceptions | Retries |
|---|---:|---:|---:|---:|
| Oracle | 200 | 1.000 | 0 | 0 |
| No-op | 20 | 0.000 | 0 | 0 |

The 2026-12-15 rerun used the revised network policy and tuple parser. It returned the same rewards across all 220 trials with no errors or retries. The [Harbor 0.28.0 records](https://github.com/ZZongzheng0918/adapters/blob/9c07bcabb2d6b2bffb56a52787ccf0992a17446b/harbor-0.28.0/README.md) and their [Hugging Face backup](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/tree/8b85a85eeb8dcaa3e7090d6701c60ecc70820da4/adapters/refspatial-bench/audit/harbor-0.28.0) include the job summaries and per-task results for both dates. Both runs preceded the change to how the verifier writes rewards.

- [2026-12-14 Oracle](https://github.com/ZZongzheng0918/adapters/blob/9c07bcabb2d6b2bffb56a52787ccf0992a17446b/harbor-0.28.0/2026-12-14/oracle-200/result.json) · [2026-12-14 no-op](https://github.com/ZZongzheng0918/adapters/blob/9c07bcabb2d6b2bffb56a52787ccf0992a17446b/harbor-0.28.0/2026-12-14/nop-20/result.json)
- [2026-12-15 Oracle](https://github.com/ZZongzheng0918/adapters/blob/9c07bcabb2d6b2bffb56a52787ccf0992a17446b/harbor-0.28.0/2026-12-15/oracle-200/result.json) · [2026-12-15 no-op](https://github.com/ZZongzheng0918/adapters/blob/9c07bcabb2d6b2bffb56a52787ccf0992a17446b/harbor-0.28.0/2026-12-15/nop-20/result.json)

On 2026-12-16, we reran both controls on Harbor 0.28.0 after the verifier switched to atomic writes of `reward.txt`. At adapter commit `209e2ed`, all [200 Oracle trials](https://github.com/ZZongzheng0918/adapters/blob/917dbf7aca22172f662c4d3325734f6c87f95e6d/harbor-0.28.0/2026-12-16/oracle-200/result.json) scored 1 and all [20 no-op trials](https://github.com/ZZongzheng0918/adapters/blob/917dbf7aca22172f662c4d3325734f6c87f95e6d/harbor-0.28.0/2026-12-16/nop-20/result.json) scored 0, with no errors or retries. All 220 task digests matched the [dataset manifest at `7046372`](https://github.com/ZZongzheng0918/harbor-datasets/blob/7046372771d029f5c7b13725ecea7667f5505049/datasets/refspatial-bench/dataset.toml).

[Run details and per-task results](https://github.com/ZZongzheng0918/adapters/blob/917dbf7aca22172f662c4d3325734f6c87f95e6d/harbor-0.28.0/2026-12-16/README.md) · [Runtime versions and checksums](https://github.com/ZZongzheng0918/adapters/blob/917dbf7aca22172f662c4d3325734f6c87f95e6d/harbor-0.28.0/2026-12-16/runtime.json) · [Hugging Face backup](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/tree/a679cf2c5b7b378723d31e37eff81cf3626dde21/adapters/refspatial-bench/audit/harbor-0.28.0/2026-12-16)

The [startup and grading checks](https://github.com/ZZongzheng0918/adapters/blob/9c07bcabb2d6b2bffb56a52787ccf0992a17446b/harbor-0.28.0/smoke-checks.json) used Location task 000. The default Claude Code installer reached Debian but exceeded the 360-second setup timeout during download. A separate startup test used the cached official Claude Code 2.1.347 binary and checked its version without model inference. The same Debian file was accessible during setup and blocked during execution. The verifier returned zero for an unfinished 18-integer tuple.

Use a fresh verifier log directory for each attempt. The script does not delete an earlier reward if grading fails in a reused directory. The verifier writes to a temporary file and renames it to `reward.txt` only after the grader exits successfully with nonempty output. In [six follow-up trials on Harbor 0.28.0](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/blob/8b85a85eeb8dcaa3e7090d6701c60ecc70820da4/adapters/refspatial-bench/audit/harbor-0.28.0/reward-publication.json), we used an empty target mask in a disposable copy of Location 000 to make the grader fail. The old script triggered `RewardFileEmptyError` and the revised script triggered `RewardFileNotFoundError`. Neither trial received a reward. With the original masks, missing and truncated answers each scored 0 and the two reference answers scored 1. We also ran the revised script directly on all 200 tasks in Docker. It returned 1 for every reference answer and 0 for every missing answer.

The following links document the original controls on Harbor 0.21.0, which gave the same results. The paired model evaluation also used Harbor 0.21.0.

[Oracle result JSON](https://github.com/ZZongzheng0918/adapters/blob/d57954734e7c98c519def5022bbc2e776d554b69/oracle-results.json) · [Terminal capture](https://raw.githubusercontent.com/ZZongzheng0918/adapters/d57954734e7c98c519def5022bbc2e776d554b69/oracle-terminal.png) · [Control summary](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/blob/c2d4def68ef6d610a796a660518f7c1bade2363a/adapters/refspatial-bench/audit/harbor-verified.json)

### Installed Codex check

On 21 December 2026, Harbor 0.28.0 and Docker 27.5.1 ran the built-in `codex` agent with preinstalled Codex CLI 0.177.3 and local Qwen3.5 4B. We took the first task by name in each split of the 20-task parity sample. Both trials read the original image and wrote an answer. The separate offline verifier and an independent mask check agreed.

| Task | Points on target / submitted | Valid reward |
|---|---:|---:|
| Location 003 | 0/1 | 0 |
| Placement 010 | 0/36 | 0 |

The agent used a local Responses endpoint. Harbor disabled web search under the allowlist policy. The task supplied no extra hosts. The test left the 300-second limit and task files intact and used read-only mounts for the CLI and local connection. It does not establish cloud connectivity or a fresh CLI installation. An earlier Location launch stopped before agent startup because its log directory was missing. The two scored trials incurred no model API charges and are excluded from the DeepSeek comparison.

[Trial summaries, versions and hashes](https://github.com/ZZongzheng0918/adapters/blob/ba1630fc1eea882e162c65a0293c85d135ebe450/harbor-0.28.0/2026-12-21/verified-ref21.json) · [Verification notes](https://github.com/ZZongzheng0918/adapters/tree/ba1630fc1eea882e162c65a0293c85d135ebe450/harbor-0.28.0/2026-12-21) · [Hugging Face copy](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/tree/110ebec189aa5fef37b5ca89c7bc9edc4963001c/adapters/refspatial-bench/audit/harbor-0.28.0/2026-12-21)

## Usage: Create Task Directories

Run the examples below inside the activated `.venv-eval` from [Installation](#installation--prerequisites). For generation alone, use `uv run --frozen refspatial-bench` in the package directory.

By default, `refspatial-bench` uses `--split full` and `--output-dir datasets/refspatial-bench`, with the output path resolved relative to the current directory. On the initial run, source files are downloaded to `~/.cache/refspatial-bench/<dataset-revision>/`. To use another verified cache, specify `--cache-dir`.

| `--split` | Tasks | Selection |
|---|---:|---|
| `full` | 200 | Both primary splits |
| `location` | 100 | Object locations |
| `placement` | 100 | Free placement regions |
| `unseen` | 77 | Overlapping diagnostic slice |
| `parity` | 20 | Fixed sample used in the paired runs |

```bash
refspatial-bench --split placement --limit 3 --output-dir datasets/placement-preview
refspatial-bench --output-dir datasets/two-tasks \
  --task-ids refspatial-bench-location-000 refspatial-bench-placement-001
```

Use `--task-ids` to select task directory names within the chosen split, or `--limit` to retain the first matching tasks in stable ID order. Each split should have its own output directory. Because `--overwrite` replaces only matching generated tasks without removing other directories, generating a sample in a directory that previously contained the full dataset may leave unrelated tasks in the evaluation.

## Comparison with Original Benchmark (Parity)

The paired evaluation examines two aspects of parity: whether both implementations assign identical rewards to the same response, and how closely their scores align when model calls are made independently.

**Fixed answers.** The rewards produced by the two graders matched for every one of the 120 formal responses. A supplementary [offline audit](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/blob/c2d4def68ef6d610a796a660518f7c1bade2363a/adapters/refspatial-bench/audit/offline-audit.json) tested ten inputs for each of the 200 tasks, covering malformed responses, duplicate points, out-of-bounds predictions and rectangles. Agreement was observed in all 2,000 comparisons.

**Independent calls.** Both implementations evaluated the same 20 tasks in three separate runs. On a 0–1 scale, the reported scores are the mean ± sample standard error computed from the three run means.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|---|---|---|---:|---|---:|---:|
| deepseek-point@1.0.0 | deepseek-flash | mean point accuracy | 3 | 20 / 200 (10%) | 0.311667 ± 0.010929 | 0.322222 ± 0.047222 |

| Run | RoboRefer | Harbor | Pairs with different rewards |
|---|---:|---:|---:|
| 1 | 0.320000 | 0.275000 | 5 / 20 |
| 2 | 0.290000 | 0.416667 | 5 / 20 |
| 3 | 0.325000 | 0.275000 | 3 / 20 |

The observed score ranges overlap between 0.290 and 0.325, satisfying the [Harbor Index parity criterion](https://www.harbor-index.org/contribute). Across the three paired run means, the mean squared difference is 0.00685648. Request bodies matched exactly in all 60 pairs. Despite this, independently generated responses yielded different rewards in 13 pairs spanning eight tasks, with RoboRefer achieving the higher reward in six pairs and Harbor in seven. Most of the run-to-run variability comes from the second Harbor run.

[Machine-readable results](parity_experiment.json) · [Run summaries](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/tree/c2d4def68ef6d610a796a660518f7c1bade2363a/adapters/refspatial-bench/results_collection) · [Per-task disagreements](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/blob/c2d4def68ef6d610a796a660518f7c1bade2363a/adapters/refspatial-bench/audit/disagreements.json) · [Trial records](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/blob/c2d4def68ef6d610a796a660518f7c1bade2363a/adapters/refspatial-bench/audit/trials.csv)

### Task selection and settings

Before any inference takes place, the [sampling function](src/refspatial_bench/adapter.py) determines a fixed sample. Tasks are stratified by split, reasoning depth and Unseen membership, with each quota filled in ascending order of the SHA-256 hash of the task ID. The resulting sample includes 10 Location and 10 Placement tasks. For reasoning depths one through five, the respective counts are 3, 8, 6, 2 and 1. Of the 20 selected tasks, eight are also part of Unseen.

During the pilot, each implementation ran one task at each reasoning depth once. The resulting ten responses are not included in the table. For every formal run, both implementations obtained new model responses for the entire 20-task sample, including the five pilot tasks.

The two runners accessed the [official DeepSeek API](https://api-docs.deepseek.com/guides/vision/) on 2026-12-13 (Beijing time). Requests consisted of the original text and a single image with `detail=original`, without any additional system message or tools. The client used a single turn with thinking disabled, temperature 0, a maximum output length of 128 tokens, a 90-second HTTP timeout and no automatic retries. `deepseek-flash` is a floating alias. On 2026-12-13 it [mapped to DeepSeek-V4.1-Flash-1017](https://api-docs.deepseek.com/quick_start/pricing/). The API returned the alias, and the snapshot cannot be pinned.

### Reproduce both sides

Using `git show`, the [preparation script](parity/prepare.py) retrieves the unmodified [RoboRefer evaluation code](https://github.com/Zhoues/RoboRefer/tree/d97a995ad28376720a4c8beb64915c58ed16c844/Evaluation). On the original side, the runner invokes `eval_task` with the shared model callback and subsequently applies `text2pts` and `compute_accuracy`. On the Harbor side, the generated tasks are executed via `ds_harbor:DeepSeekPoint`. The [collector](parity/ds_eval.py) validates response identities and request hashes, as well as both scoring paths.

With the environment activated, execute the commands below. Network access is required for preparation when the cache is empty, but the audit itself makes no model calls.

```bash
export REFSPATIAL_WORK="$(mktemp -d)"
git clone --filter=blob:none https://github.com/Zhoues/RoboRefer.git "$REFSPATIAL_WORK/RoboRefer"
git -C "$REFSPATIAL_WORK/RoboRefer" checkout --detach d97a995ad28376720a4c8beb64915c58ed16c844
python parity/prepare.py --roborefer "$REFSPATIAL_WORK/RoboRefer" --work "$REFSPATIAL_WORK"
bash parity/run.sh audit
```

**The following steps make paid API calls.** Store the API key in the host shell and review the pilot results before proceeding with the three formal runs. Each invocation launches both implementations and gathers the resulting outputs.

```bash
read -rsp "DeepSeek API key " DEEPSEEK_API_KEY
export DEEPSEEK_API_KEY
bash parity/run.sh pilot
cat "$REFSPATIAL_WORK/runs/pilot/comparison.json"
```

```bash
bash parity/run.sh r1 && bash parity/run.sh r2 && bash parity/run.sh r3
unset DEEPSEEK_API_KEY
```

For every stage, the comparison results can be found in `runs/<stage>/comparison.json` under `REFSPATIAL_WORK`. Outputs from the original implementation are stored in `runs/<stage>/original/`, while Harbor trial records are located in `jobs/deepseek-<stage>/`. As the shared results repository exceeded its file-count limit, the [official parity PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/354) provides a link to a [pinned mirror](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/tree/c2d4def68ef6d610a796a660518f7c1bade2363a/adapters/refspatial-bench).

## Notes & Caveats

- The tuple parser groups the optional decimal point with its fractional digits. It accepts the same coordinate syntax as RoboRefer's `text2pts` while avoiding repeated backtracking on truncated integer lists. An incomplete tuple contributes no points. Earlier complete tuples still count, and an answer with no complete predictions scores zero.
- The paired evaluation results apply only to the fixed 20-task sample; the complete 200-task evaluation was performed with the Oracle. As specified in the [dataset card](https://huggingface.co/datasets/BAAI/RefSpatial-Bench), Unseen is intended to assess generalization after training on RefSpatial. We do not report a separate DeepSeek score for this slice.
- Coordinates in explanatory text also count. For a point written as two integers, RoboRefer uses the values directly as pixel coordinates. If either value contains a decimal point, it scales x by the image width and y by the image height, then truncates both toward zero. The verifier checks image bounds on the resulting integer pixel. A pixel outside the image counts as a miss. For example, on `location-063`, `(-0.000001, 0.1455078125)` converts to `(0, 74)` and hits the mask.
- Four-number tuples are also recognized as rectangles by the upstream parser. The verifier counts the equivalent half-open pixel region without allocating an array of the size specified in the response. Reversed rectangles receive a reward of zero. The upstream scorer skips a record on a parsing exception. The paired collector requires an accuracy field for each response and stops if it is missing. Our [per-response replay](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/blob/110ebec189aa5fef37b5ca89c7bc9edc4963001c/adapters/refspatial-bench/audit/harbor-0.28.0/2026-12-21/parser-audit.csv) found no skips or score differences in 120 archived answers. Two separate reversed-rectangle controls were skipped upstream and scored zero here. Both scorers gave an empty answer zero.
- A reward of zero is assigned when the answer is missing, is a symlink, contains invalid UTF-8 or exceeds 64 KiB. The time limits are 60 seconds for the verifier and 300 seconds for the agent. Infrastructure failures are logged separately.
- The output token limit was reached by six formal responses: four from RoboRefer and two from Harbor. All six could be parsed and were evaluated as returned. The underlying model associated with the provider's alias may change, and using temperature zero did not ensure identical responses.
- Evaluation used local Docker and a contributor-funded API account. The [recorded token counts](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/blob/c2d4def68ef6d610a796a660518f7c1bade2363a/adapters/refspatial-bench/audit/summary.json) and off-peak rates give an estimated CNY 0.0440528 for the 120 formal calls. The reporting script used a fixed conversion of USD 0.15 per CNY, giving USD 0.00660792, rounded to `$0.006608` in `parity_costs`. Including the pilot brings the estimate to CNY 0.04861.

## Installation / Prerequisites

Python 3.11 or later is supported by the generator. The setup below uses Python 3.12 along with Git, Bash and [uv](https://docs.astral.sh/uv/). Harbor trials require a running Docker instance, but neither task generation nor scoring requires a GPU. A DeepSeek API key is needed only for the paired model evaluations.

For the current Oracle and no-op controls, create an isolated environment from the root of the adapters repository. Continue with the remaining commands in the package directory without switching shells.

```bash
cd src/refspatial-bench
uv venv --python 3.12 .venv-eval
source .venv-eval/bin/activate
uv pip install -e . "harbor==0.28.0" numpy tqdm
python -m unittest discover -s tests -v
```

To reproduce the original controls or the published paired model evaluation, use the [original task templates](https://github.com/ZZongzheng0918/adapters/tree/d2147ec85668abb946347d844d1c9bd256c1573c/src/refspatial-bench) in a fresh environment and substitute `harbor==0.21.0` in the installation command above.

If only task generation is needed, use `uv sync --frozen` and then `uv run --frozen refspatial-bench --help` to rely on the adapter's lockfile. The software versions used in the published evaluation are documented in the [runtime record](https://huggingface.co/datasets/Zzz0918/refspatial-bench-parity-experiments/blob/c2d4def68ef6d610a796a660518f7c1bade2363a/adapters/refspatial-bench/audit/runtime.json). The installation commands above bring the upstream and Harbor dependencies together in a single environment.

## Troubleshooting

| Symptom | What to check |
|---|---|
| Source checksum mismatch | Verify the pinned dataset revision and the specified file. Before modifying any hashes, try regenerating with a new `--cache-dir`. |
| The output path already exists | Use a new output directory, or specify `--overwrite` for tasks already generated by this adapter. |
| An installed agent times out during setup | Check the setup log for package downloads. If the package host resolves but downloads are slow, increase `--agent-setup-timeout-multiplier` on `harbor run` or use a cached installation. Keep the execution allowlist and the offline verifier in place. |
| A network policy `ValueError` occurs before execution | Check whether the backend can switch from public setup to allowlisted execution. A reviewer encountered this error with Harbor 0.27.0 and Podman's Docker compatibility layer. Retry with the [tested Harbor 0.28.0 and Docker 27.5.1 setup](https://github.com/ZZongzheng0918/adapters/blob/917dbf7aca22172f662c4d3325734f6c87f95e6d/harbor-0.28.0/2026-12-16/runtime.json). Increasing the package download timeout will not fix a policy switch failure. |
| The Oracle fails or the no-op agent scores above zero | Review the trial exception, the answer transferred to the verifier and the resulting reward. Verify that the agent and verifier are running in isolated environments. |
| The request audit fails | Check that the task IDs, source image bytes and prompt suffix match. Before issuing paid requests, rebuild both task sets in a new `REFSPATIAL_WORK`. |
| A paid stage stops | Check `logs/`, the request ledger under `runs/<stage>/requests/` and the model provider's status. Existing stages cannot be overwritten by the runner. Requests that time out may still incur charges. |

## Citation

Both the [source code](https://github.com/Zhoues/RoboRefer) and the [benchmark data](https://huggingface.co/datasets/BAAI/RefSpatial-Bench) are released under the Apache-2.0 license. If you use RefSpatial-Bench, please cite the corresponding [NeurIPS 2025 paper](https://proceedings.neurips.cc/paper_files/paper/2025/hash/29416b66c2149872b9d1415a3fd2c5e0-Abstract-Conference.html).

```bibtex
@inproceedings{zhou2025roborefer,
  title     = {{RoboRefer}: Towards Spatial Referring with Reasoning in Vision-Language Models for Robotics},
  author    = {Zhou, Enshen and An, Jingkun and Chi, Cheng and Han, Yi and Rong, Shanyu and Zhang, Chi and Wang, Pengwei and Wang, Zhongyuan and Huang, Tiejun and Sheng, Lu and Zhang, Shanghang},
  booktitle = {Advances in Neural Information Processing Systems},
  volume    = {38},
  year      = {2025},
  doi       = {10.52202/085713-0957}
}
```

## Authors & Contributions

RefSpatial-Bench, its annotations and its original evaluation code were developed by the RoboRefer authors. For [Harbor Index](https://www.harbor-index.org/contribute), [Zongzheng Zhang](mailto:zzongzheng0918@gmail.com) contributed the Harbor task generator, isolated verifier, reference solutions and paired evaluation.
