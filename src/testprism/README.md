# TestPrism → Harbor Adapter

## Overview

The default Harbor split contains 211 TestPrism tasks across all 17 sources, each with ten candidate implementations. All 211 passed Oracle verification with `reward=1.0`. The adapter excludes 89 tasks from the canonical 300-task multi-patch split because of upstream reference test, candidate panel, or build environment failures.

See [test-211.txt](src/testprism/data/test-211.txt) for the adapted split, [parity-46.txt](src/testprism/data/parity-46.txt) for the fixed parity subset, and [test-300.txt](src/testprism/data/test-300.txt) for the canonical upstream split.

## What is TestPrism?

TestPrism evaluates agent-written tests for software engineering tasks. A suite succeeds when it rejects the baseline, accepts all valid fixes, and rejects all invalid fixes. See the [TestPrism project page](https://testprism.github.io/), [paper](https://testprism.github.io/assets/testprism-paper.pdf), and [upstream repository](https://github.com/TestPrism/TestPrism).

## Adapter Features

- Stable Harbor IDs and original task instructions, working directories, and timeouts.
- Public agent build contexts and a separate Docker-in-Docker verifier that replays submissions with the pinned upstream TestPrism CLI.
- An Oracle submission packaged from each task's reference runner and tests.
- Local sources or pinned Hugging Face downloads, with full and stratified parity splits.
- `testprism.codex_agent:TestPrismCodexAgent` installs Node 22 in isolation to preserve container Node and NVM runtimes. It inherits Harbor's built-in Codex execution and trajectory pipeline verbatim.
- `testprism.kimi_code_agent:TestPrismKimiCodeAgent` installs Kimi Code separately from the container's Node and NVM runtimes. It mirrors upstream Kimi Code's `config.toml` and passes `/opt/testprism/system-prompt.md` through the same `--agent-file` bridge.

## Generated Task Structure

```text
datasets/testprism/
└── testprism-<source>-<task>-<digest>/
    ├── task.toml
    ├── instruction.md
    ├── environment/
    │   ├── Dockerfile
    │   ├── docker-compose.yaml
    │   └── system-prompt.md
    ├── solution/
    │   ├── solve.sh
    │   └── agent-tests/
    └── tests/
        ├── Dockerfile
        ├── docker-compose.yaml
        ├── replay.py
        ├── test.sh
        └── data/
```

## Run Evaluation / Harness

### Registry

After publication, run the dataset or one registered task by ID.

```bash
harbor run -d testprism/testprism -a oracle
harbor run -t testprism/testprism-from-aider-polyglot-polyglot-python-bowl-88229250e0cb -a oracle
```

### Local

Run from the adapters repository root after generating tasks.

```bash
harbor run -p datasets/testprism -a oracle
harbor run -c src/testprism/run_testprism.yaml
harbor trial start -p datasets/testprism/testprism-from-aider-polyglot-polyglot-python-bowl-88229250e0cb -a oracle
```

## Usage: Create Task Directories

Run from `src/testprism/`. The default output is `datasets/testprism` at the repository root.

`--split full` is the default and generates the 211 Oracle-verified tasks. `--split parity` generates the 46-task parity subset. Use `--task-list src/testprism/data/test-300.txt` with the full split to generate all 300 upstream tasks.

```bash
uv sync

# Local TestPrism checkout with verified_tasks/test/ and patch_sets/
uv run testprism --source-dir "$TESTPRISM_CHECKOUT" --overwrite

# Separate local task and panel roots from an upstream checkout
uv run testprism --tasks-dir "$TESTPRISM_CHECKOUT/verified_tasks/test" \
  --patch-sets-dir "$TESTPRISM_CHECKOUT/patch_sets" --limit 5 \
  --output-dir ../../datasets/testprism-sample

# Default Hugging Face downloads when local source paths are unset
uv run testprism --output-dir ../../datasets/testprism-hf

# Generate the fixed subset, or a filtered selection
uv run testprism --source-dir "$TESTPRISM_CHECKOUT" --split parity \
  --output-dir ../../datasets/testprism-parity
uv run testprism --source-dir "$TESTPRISM_CHECKOUT" \
  --task-ids from-aider-polyglot/polyglot_python_bowling from-aider-polyglot/polyglot_python_grep \
  --exclude-task-ids from-aider-polyglot/polyglot_python_grep \
  --output-dir ../../datasets/testprism-selected

# Generate the unfiltered upstream split
uv run testprism --source-dir "$TESTPRISM_CHECKOUT" --task-list src/testprism/data/test-300.txt \
  --output-dir ../../datasets/testprism-upstream
```

Source flags override `TESTPRISM_SOURCE_DIR`, `TESTPRISM_TASKS_DIR`, and `TESTPRISM_PATCH_SETS_DIR`, respectively. Task selectors accept the source key, generated slug, or `testprism/<slug>`. Use `--task-list` to supply a custom list, one source key per line. `--overwrite` replaces the selected task directories. For registry publication, create the dataset manifest separately with `harbor init`.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| codex@0.172.0 | gpt-6.2-sol | JSF | 2 | 46 of 211 (21.8%) | 0.2283 ± 0.0326 | 0.2065 ± 0.0326 |
| codex@0.172.0 | gpt-6.2-sol | RAR | 2 | 46 of 211 (21.8%) | 0.4674 ± 0.0109 | 0.4348 ± 0.0435 |
| codex@0.172.0 | gpt-6.2-sol | VAR | 2 | 46 of 211 (21.8%) | 0.5625 ± 0.0027 | 0.5978 ± 0.0598 |
| codex@0.172.0 | gpt-6.2-sol | IRR | 2 | 46 of 211 (21.8%) | 0.8783 ± 0.0348 | 0.8500 ± 0.0022 |
| codex@0.172.0 | gpt-6.2-sol | H | 2 | 46 of 211 (21.8%) | 0.6856 ± 0.0126 | 0.7002 ± 0.0405 |
| codex@0.172.0 | gpt-6.2-sol | Change Coverage | 2 | 46 of 211 (21.8%) | 0.7147 ± 0.0316 | 0.6979 ± 0.1083 |
| codex@0.172.0 | gpt-6.2-sol | Entry Coverage | 2 | 46 of 211 (21.8%) | 0.5931 ± 0.0324 | 0.4757 ± 0.0395 |

The 60-task stratified sample excluded the four private-registry and four Debian repository tasks listed below, leaving 292 eligible tasks. Sampling assigned one task to each of the 17 sources, allocated the remaining slots proportionally by largest remainder, ranked tasks by the SHA-256 of `seed + "\n" + task_key` with seed `testprism-harbor-parity-v1`, and preserved canonical order. Intersecting that sample with the 211 Oracle-passing tasks produced `parity-46.txt`, which spans 16 of 17 sources. All three sampled `from-swe-bench-multimodal` tasks failed Oracle verification. Three other tasks from that source passed and are included in `test-211.txt`.

Six of seven metrics satisfy the range-overlap criterion (JSF, RAR, VAR, IRR, H, and Change Coverage). Across both runs, the original harness achieved JSF on 14 distinct tasks and Harbor on 13. Nine tasks were shared, five were original-only, and four were Harbor-only. Run 1 (`codex-full-01`, concurrency 15) recovered nine transient Harbor infrastructure or API failures via `harbor jobs resume`. Run 2 (`codex-full-02`, concurrency 10) used `stream_max_retries=15` and `request_max_retries=10` and had zero transient errors. VAR, IRR, and H use all 46 tasks per run. Harbor scored `missing_submission` trials as `0.0` to match upstream `agent_test_missing` (two trials in run 1 and one in run 2). The full paired 60-task runs cost $100 across both harnesses, with $36.50 measured across the 92 Harbor trials in the 46-task subset.

Entry Coverage was lower on Harbor. Four Svelte JS/Node tasks (`sveltejs__svelte-{906,1095,1116,4288}`) failed V8 coverage under the upstream Node 22 overlay (original `n=31, 33`). Harbor collected `0.0` on those tasks using unmodified task images (Harbor `n=33, 35`). Among tasks with coverage on both sides (`n=28, 31`), the original scores were 0.6496 and 0.5969, and the Harbor scores were 0.5141 and 0.5817.

Run the following in Bash from the adapters repository root with Harbor 0.23.0 and a fresh output directory. Set `TESTPRISM_CHECKOUT` to the upstream code checkout, `TESTPRISM_TASKS_DIR` to the task root (`verified_tasks/test`), and `TESTPRISM_PATCH_SETS_DIR` to the corresponding `patch_sets` root. Use absolute paths and export `OPENAI_API_KEY` and the custom Responses provider's `OPENAI_BASE_URL`, which must be reachable from both task environments.

```bash
set -euo pipefail
: "${OPENAI_API_KEY:?Export OPENAI_API_KEY}"
: "${OPENAI_BASE_URL:?Export the Responses provider URL}"
git -C "$TESTPRISM_CHECKOUT" checkout --detach 7f1a5b6e5031a141e207e41da9484438ab4bda61
uv --directory "$TESTPRISM_CHECKOUT" sync --locked
uv --directory src/testprism run testprism --split parity \
  --tasks-dir "$TESTPRISM_TASKS_DIR" --patch-sets-dir "$TESTPRISM_PATCH_SETS_DIR" \
  --output-dir ../../datasets/testprism-parity

task_args=()
while IFS= read -r key || [[ -n "$key" ]]; do
  if [[ -n "$key" && "$key" != \#* ]]; then
    task_args+=(--task-id "$key")
  fi
done < src/testprism/src/testprism/data/parity-46.txt

for run_id in codex-full-01 codex-full-02; do
  concurrency=15
  if [[ "$run_id" == codex-full-02 ]]; then
    concurrency=10
  fi
  codex_configs=$(python3 - "$run_id" <<'PY'
import json
import os
import sys

provider = {
    "name": "custom", "wire_api": "responses",
    "base_url": os.environ["OPENAI_BASE_URL"], "env_key": "OPENAI_API_KEY",
}
if sys.argv[1] == "codex-full-02":
    provider.update(stream_max_retries=15, request_max_retries=10)
config = {
    "approval_policy": "never", "sandbox_mode": "danger-full-access",
    "model_provider": "custom", "model_providers": {"custom": provider},
}
# The upstream CLI splits key=value arguments at every literal equals sign.
native_config = json.dumps(dict(config, model_reasoning_effort="xhigh"), separators=(",", ":"))
print(native_config.replace("=", r"\u003d"))
print(json.dumps(dict(config, model_instructions_file="/opt/testprism/system-prompt.md"),
                 separators=(",", ":")))
PY
  )
  native_config=${codex_configs%%$'\n'*}
  harbor_config=${codex_configs#*$'\n'}

  env -u OPENAI_BASE_URL PYTHONPATH="$PWD/src/testprism/src${PYTHONPATH:+:$PYTHONPATH}" \
    harbor run -p datasets/testprism-parity \
    --agent testprism.codex_agent:TestPrismCodexAgent \
    --agent-kwarg version=0.172.0 --agent-kwarg reasoning_effort=xhigh \
    --agent-kwarg "config=$harbor_config" --model gpt-6.2-sol --n-concurrent "$concurrency" \
    --n-attempts 1 --jobs-dir jobs/testprism-harbor --job-name "$run_id"
  env -u OPENAI_BASE_URL uv --directory "$TESTPRISM_CHECKOUT" run --locked tb testbench run \
    --dataset-path "$TESTPRISM_TASKS_DIR" --patch-set-path "$TESTPRISM_PATCH_SETS_DIR" \
    "${task_args[@]}" --agent codex --agent-kwarg version=0.172.0 \
    --agent-kwarg "codex_config=$native_config" --model gpt-6.2-sol --n-concurrent "$concurrency" \
    --n-attempts 1 --patch-concurrency 1 --no-cleanup --run-id "$run_id" \
    --output-path "$PWD/runs/testprism-parity"
done
```

`--no-cleanup` keeps the native client image available for patch evaluation.

Use a new run ID for each repeat. The adapter also includes `TestPrismKimiCodeAgent` for Kimi Code runs. Track the adapter in [adapter PR #73](https://github.com/harbor-index/adapters/pull/73) and parity/Oracle artifacts in [parity-experiments PR #337](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/337), with the complete sanitized bundle mirrored at [JAY201368/testprism-harbor-parity-experiments](https://huggingface.co/datasets/JAY201368/testprism-harbor-parity-experiments/tree/07ab1cbaaa56e9b682cc7681d2de5ad8b342b28b/adapters/testprism) while `harborframework/parity-experiments` exceeds Hugging Face's 1,000,000-file repository limit. The registry dataset PR link is pending publication.

## Notes & Caveats

The separate verifier requires a Linux Docker host with privileged containers and cgroup v2. It runs upstream TestPrism at `7f1a5b6e5031a141e207e41da9484438ab4bda61`. Harbor transfers `<workdir>/agent-tests` to the verifier. The verifier records finite metrics in `/logs/verifier/reward.json` and scalar JSF in `/logs/verifier/reward.txt`. Coverage metrics are emitted when collected. The original trial and harness logs are saved alongside the rewards when available.

For `missing_submission` and `invalid_submission`, the verifier writes zero for JSF, RAR, VAR, IRR, and H. This follows the parity aggregation convention for upstream `agent_test_missing`.

The public agent context omits private tests and solutions, including the protected portions of DevEval source trees. Private replay uses the original task files and patch candidates.

The adapted split achieved **211/211 (100%) Oracle pass (`reward=1.0`)**. The 89 exclusions from `test-300.txt` break down as follows.

- **9 build or environment errors** across 4 tasks requiring unreachable private ACR base images, 4 tasks with HTTP 404 errors from the end-of-life Debian 11 `bullseye` apt repository, and 1 task whose GCC 13.2.0 build exhausted verifier memory.
- **80 upstream reference test or candidate panel failures** consisting of 23 with `RAR=0`, 22 with `RAR=1` and `VAR<1`, and 35 with `RAR=1`, `VAR=1`, and `IRR<1`.

### Known Upstream Benchmark & Task Issues

| Task or source | Observed issue |
| --- | --- |
| `from-terminal-bench-pro/` tasks `build-uci-chess-engine-to-beat-multiple-bots`, `fix-color-lib-hash-and-pickle`, `fix-nameerrors-using-aliases-mapping`, and `implement-idcard-flask-api` | Their base image is in an unreachable private ACR registry. |
| `from-swebench-pro/instance_element-hq__element-web-33e8edb3d508d6eefb354819ca693b7accc695e7`, `from-swebench-pro/instance_gravitational__teleport-3587cca7840f636489449113969a5066025dd5bf`, `from-swebench-pro/instance_gravitational__teleport-db89206db6c2969266e664c7c0fb51b70e958b64`, and `from-swepolybench/huggingface__transformers-7562` | Debian 11 (`bullseye`) security packages return HTTP 404 from `deb.debian.org`. Upstream Dockerfiles rewrite `stretch` and `buster` to `archive.debian.org`, leaving `bullseye` on the original repository. |
| `from-terminal-bench-2/custom-memory-heap-crash` | The upstream Dockerfile compiles GCC 13.2.0 with `make -j$(nproc)`. On high-core hosts this can exhaust memory in the default 8 GB verifier container unless the client image is prebuilt. |
| `from-swe-bench-multimodal/Automattic__wp-calypso-34597` | The `color-studio@1.0.5` npm tarball is unavailable. |
| `from-deveval/javascript-login-registration-implementation` | Missing Jest devDependencies trigger an interactive install that times out. |
| `from-deveval/java-actor-relationship-game-implementation`, `from-deveval/java-java-heap-implementation`, `from-usaco/860`, `from-terminal-bench-pro/fix-nameerrors-using-aliases-mapping` | Candidate scripts expect a Git repository or index that is absent. The actor task also exceeds 600 seconds at four CPUs. |
| `from-usaco/865` | Candidate `candidate-0002` blocks on `/dev/stdin`. |
| `from-swebench-pro/*` (17 tasks) | Gold scripts stage `/tmp/agent_patch.diff` without applying it to the worktree. |
| `from-usaco/*` (20 tasks) | Gold scripts expect a sibling answer file next to a named input. |
| `from-evoeval/73`, `from-deveval/java-redis-cache-implementation`, and `from-usaco/436` | Reference suite issues involve overly strict/conflicting palindrome stress cases, implementation-coupled cache expiration assertions, and OpenBLAS multi-threaded memory exhaustion under fork, respectively. |
| `from-swe-bench-live/keras-team__keras-20125` and other SWE-bench-Live tasks | Keras has reference test selection issues. Some runners put failure details inside verdict markers. Twelve `from-swe-bench-live/matplotlib__matplotlib-*` tasks have parametrized pytest selectors in upstream `tests/config.json` with a missing closing `]` in `PASS_TO_PASS`, causing collection to fail with `no tests ran`. |
| `from-swe-rebench/*` (44 tasks) | The runner leaves a test patch applied before coverage. |
| `from-swepolybench/sveltejs__svelte-{1190,1376,4558}` | Reference runner and result parsing issues. |
| `from-swe-bench-multimodal/processing__p5.js-{3769,4147,5555,5771,5794,5855}` | Reference runner and candidate execution issues. |
| Multiple sources | Some candidates reference hardcoded oracle paths or run `git clean`, which removes `agent-tests/`. |
| `from-aider-polyglot/polyglot_python_{bowling,forth,grep}` and related tasks | Entry coverage expects `workspace/` paths in a container that uses `/app/`. |

## Installation / Prerequisites

Use Python 3.12 or later and `uv` to generate tasks. Install Harbor with `uv tool install harbor==0.23.0`. Docker builds need access to the upstream image registries and dependency repositories. Generation only needs network access for missing local inputs. The public fallback uses the [verified tasks](https://huggingface.co/datasets/testprism-anonymous/testprism-verified-tasks) and [patch sets](https://huggingface.co/datasets/testprism-anonymous/testprism-patch-sets) stored in `${XDG_CACHE_HOME:-$HOME/.cache}/testprism`.

## Troubleshooting

- A missing task file or incomplete candidate panel indicates a source mismatch. Check the task and patch-set roots and the selected task list.
- For a missing submission, check for `agent-tests/run-tests.sh` under the task workdir.
- For an infrastructure error, open `diagnostic.json`, `dockerd.log`, and `replay.log` in the trial's verifier logs. Check the host's cgroup and Docker privileges and the upstream issues above.

## Citation

```bibtex
@misc{testprism2026,
  title = {TestPrism: Rethinking Test Evaluation Beyond a Single Reference},
  author = {TestPrism Authors},
  year = {2026},
  howpublished = {\url{https://testprism.github.io/}},
  note = {Upstream repository: \url{https://github.com/TestPrism/TestPrism}}
}
```

## Authors & Contributions

The upstream TestPrism authors created the original benchmark, task panels, and harness. Han Li and Lingxiang Hu developed and maintain this Harbor adapter. Task assets retain their upstream licenses and attribution.
