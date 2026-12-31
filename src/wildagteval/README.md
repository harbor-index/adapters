## WildAGTEval → Harbor Adapter

## Overview

WildAGTEval evaluates LLM agents that call APIs under real-world API complexity: messy documentation, ad-hoc usage rules, and noisy API outputs. Its API system has 84 simulated APIs across 7 domains (smart home, information, media, shopping, cooking and restaurants, communication, time and notifications). The evaluation data is 300 multi-turn user–assistant conversations with gold API-call sequences for every turn.

This adapter covers the paper's main setting: **isolated complexity evaluation with the complexity injected** (the ⃝ columns of paper Table 3). There are four complexity types: ad-hoc rules, unclear function docs, informational notices, and irrelevant information. Upstream evaluates it with turn-level teacher forcing: all earlier turns are replayed with their gold API calls, and the model takes over at one *target point*, a call to an API under the tested complexity. Upstream scores each target point as one result file.

- **One Harbor task = one upstream target point.** Upstream's selection rules (`find_target_points` in `step_by_step_llm_evaluator_teacher_forcing.py`), applied to all 300 conversations, give 361 (ad-hoc rules) + 701 (unclear function docs) + 376 (informational notices) + 242 (irrelevant information) = **1,680 target points**. This is the same set of files upstream's own evaluator writes.
- **63 target points are excluded**, because their gold answer fails in upstream itself (see Notes & Caveats). That leaves **1,617 tasks**: 361 / 653 / 376 / 227.
- **Main adaptations:**
  - A CLI agent acts through a `wildagt` command instead of writing `<API_CALL>` tags as text.
  - The tasks cover all 300 conversations; the paper's Table 3 used a 50-conversation subset.
  - The 63 exclusions above.
- Upstream code and data are used at commit [`d5f5c156`](https://github.com/Demon-JieHao/WildAGTEval/tree/d5f5c156b4a1ce4e0f32481bc1b14b1e0c1e0ea6).
- **License:** the paper (App. B) states the benchmark is distributed under CC BY 4.0; the upstream repository has no LICENSE file.

## What is WildAGTEval?

WildAGTEval comes from "Beyond Perfect APIs: A Comprehensive Evaluation of LLM Agents Under Real-World API Complexity" ([arXiv 2601.00268](https://arxiv.org/abs/2601.00268), [code](https://github.com/Demon-JieHao/WildAGTEval)).

**Complexity types.** The benchmark defines two kinds of API complexity:
- Specification complexity: ad-hoc rules, unclear function docs, and functional dependencies.
- Execution complexity: informational notices, irrelevant information, feature-limitation errors, and system-failure errors.

**Evaluation setups.** The paper evaluates agents in two ways:
- **Isolated:** gold history up to one target call; paper Table 3.
- **Cumulative:** whole conversations with the agent's own history; paper Figure 4.

**Metrics.**
- *API call accuracy* is computed by upstream's `unified_analyzer.py`:
  - Every expected state-changing call and every expected "core" query must appear among the turn's calls (including the gold calls replayed before the agent starts).
  - Each such call is matched by API name plus per-API key parameters, and state-changing calls only count if they succeed.
  - Supporting lookups such as `search_product` or `get_user_inventory` never cause a failure.
  - In ad-hoc mode, an ad-hoc-rule API fails the turn if its first two or more attempts fail in a row.
  - A result file passes only if all of its turns pass. The score is passing files divided by files.
- *Error-handling accuracy* is an LLM judge's 1–5 rating, used only for the two error types (paper Table 4).

## Adapter Features

- **Upstream's own evaluator does the work.** Each task runs upstream WildAGTEval in a `wildagt-runtime` sidecar container. The sidecar calls upstream's `evaluate_jsonl_file_turn_level_tf` for the task's target point, with upstream's model call replaced by a bridge: each time upstream asks the model for its next response, the bridge waits for the agent's next `wildagt` action and returns it as that response. So upstream code does all of the following:
  - replays the gold prefix;
  - injects the complexity (uncertainty configs);
  - enforces the 15-step-per-turn limit;
  - runs the follow-up ("cross-turn") turn;
  - writes the result file.
- **Agent interface.** The agent gets the setting's API reference at `/app/api_reference.md` (upstream's prompt file, byte for byte; sha256-checked at build) and these commands:
  - `wildagt show`: the conversation so far, exactly as upstream's prompt shows it (`Human:` messages and `<API_RESPONSE>` blocks).
  - `wildagt call '{"api": ..., "params": {...}}'`: one API call.
  - `wildagt end-turn`: the user's request is done.
  - `wildagt status`: conversation state as JSON.
- **Isolation.** Upstream's code, its database, the 300 conversations (with their gold calls) and the scorer live only in the sidecar. The agent's container has the `wildagt` client and the API reference, and reaches the sidecar only through that small HTTP API. Checked in Docker from inside the agent's container:
  - no upstream files or gold data on disk;
  - no shared volumes or Docker socket;
  - the sidecar returns 404 for anything that is not one of its endpoints.
- **Scoring.** After the agent's container has stopped, a `[[verifier.collect]]` hook runs `runtime/settle.py` in the sidecar. It ends any turn left open, writes upstream's result file and runs `unified_analyzer.py --batch --ad_hoc --config configs` exactly as `scripts/run_isolated_eval_analysis.sh` does. Harbor collects that verdict from the sidecar's own filesystem as an artifact. The verifier runs in a **separate, clean container** (`environment_mode = "separate"`, built from `tests/Dockerfile`) that receives only the verdict and `tests/`. Reward is 1 if the file passes, otherwise 0. The verifier:
  - accepts only a verdict about this task's target point (`tests/expected.json`);
  - writes no reward if there is no valid verdict (missing, malformed, or about another target point), which is an infrastructure error rather than a score of 0.
  - The full upstream result, the analyzer report and the agent's actions are saved under `/logs/verifier/`.
- **Oracle.** `solution/oracle.py` replays the gold calls of the target turn and, when upstream runs one, of the next turn through `wildagt`.
- **Generation.** `main.py` clones upstream at the pinned commit (or uses `--upstream-dir`), lists target points with upstream's rules, drops the excluded ones, and supports `--split parity`.
- No custom agent is added. Standard Harbor agents are used, and the runtime bridge is part of the environment.

## Generated Task Structure

```
datasets/wildagteval/
├── wildagteval__<setting>-<conversation>-<turn>-<step>-<api>/
│   ├── task.toml                 # task name, authors, setting/conversation/target metadata
│   ├── instruction.md            # how to use wildagt (upstream's step-by-step rules, rewritten for the CLI)
│   ├── environment/
│   │   ├── Dockerfile            # agent container: wildagt client + /app/api_reference.md
│   │   ├── docker-compose.yaml   # adds the wildagt-runtime sidecar for this target point
│   │   ├── wildagt               # CLI client
│   │   └── runtime/
│   │       ├── Dockerfile        # upstream WildAGTEval @ d5f5c156, Python 3.10
│   │       ├── server.py         # bridge between upstream's evaluator and the agent
│   │       └── settle.py         # collect hook: settles upstream's verdict after the agent stops
│   ├── solution/
│   │   ├── solve.sh
│   │   ├── oracle.py
│   │   └── gold.json             # gold calls of the target turn and the next turn
│   └── tests/                    # the separate verifier's container (build context)
│       ├── Dockerfile
│       ├── test.sh
│       ├── score.py              # checks the collected verdict; test.sh writes the reward
│       └── expected.json         # which target point this task is (no answers)
```

Adapter code:

```
src/wildagteval/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_wildagteval.yaml
├── tests/test_adapter.py         # offline tests: uv run pytest -q tests
└── src/wildagteval/
    ├── adapter.py
    ├── main.py
    ├── excluded_test_points.json
    └── task-template/            # the files above, with placeholders
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset is published:

```bash
# Oracle agent (reference solution)
harbor run -d wildagteval/wildagteval

# A specific agent and model
harbor run -d wildagteval/wildagteval -a <agent_name> -m "<model_name>"

# Parity subset, once published under the `parity` tag
harbor run -d wildagteval/wildagteval@parity -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

```bash
# From the repository root, after generating the tasks (see Usage below)
harbor run -c src/wildagteval/run_wildagteval.yaml -a <agent_name> -m "<model_name>"

# Or point at the generated dataset directly
harbor run -p datasets/wildagteval -a <agent_name> -m "<model_name>"

# Resume a previously started job
harbor jobs resume -p jobs/<job_name>
```

Results are saved in `jobs/` by default.

### Running Individual Trial

```bash
# One task with the oracle
harbor trial start -p datasets/wildagteval/<task_id>

# One task with a specific agent and model
harbor trial start -p datasets/wildagteval/<task_id> -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

```bash
cd src/wildagteval
uv run wildagteval --output-dir ../../datasets/wildagteval
```

Flags:
- `--output-dir`: where to write tasks (default `datasets/wildagteval` at the repository root; `datasets/wildagteval-parity` with `--split parity`). The parity split refuses a directory that holds other tasks, because Harbor runs a dataset directory as a whole.
- `--limit N`: only the first N tasks (sorted by task id).
- `--overwrite`: replace existing task directories.
- `--task-ids ID ...`: only these tasks (with or without the `wildagteval__` prefix).
- `--split {full,parity}`: `full` gives all 1,617 tasks. `parity` gives the 81-task parity subset (5%), drawn from the paper's 50-conversation evaluation subset with `random.Random(0)`, proportional to each setting's share of the full dataset (18 / 33 / 19 / 11; 35 conversations).
- `--upstream-dir PATH`: use an existing WildAGTEval checkout. It must be at the pinned commit.
- `--cache-dir PATH`: where to clone upstream otherwise (default `~/.cache/harbor-wildagteval`).

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| TBD | TBD | API call accuracy | TBD | 81 tasks (5% of 1,617) | TBD | TBD |

**Status: plan pending agreement with the Harbor team; no parity runs yet.** Upstream evaluates plain LLM calls and supports no agent, so this is the guide's Scenario 2: the same Harbor-compatible agent, version, model and settings run on both sides. The original side will run upstream's own turn-level teacher-forcing code at `d5f5c156`, with the model call replaced by that agent. It lives in a separate parity repository (linked as `original_parity_repo` once created) that contains only our runner, not upstream files. Reproduction commands for both sides will be added here.

The metric is API call accuracy as upstream reports it: the share of target-point result files that `unified_analyzer.py` passes. Harbor's mean reward over the same tasks is the same quantity.

Oracle: all 1,617 tasks are expected to reach reward 1.0 (full run in progress). Before the Harbor run, the gold calls were replayed through the runtime for all 1,680 target points without Docker. The verdicts were identical to upstream's own evaluator and analyzer on all 1,680: the 1,617 dataset tasks pass, and the 63 excluded target points fail.

## Notes & Caveats

- **63 target points excluded (benchmark issue).** With the gold API calls, upstream's own evaluator and analyzer fail 63 target points: 48 in unclear function docs and 15 in irrelevant information. All of them are in 15 recipe/ingredient-shopping conversations whose gold turn needs 16–24 calls. Upstream stops the model after 15 steps per turn (`--max-steps 15` in `scripts/run_isolated_eval.sh`), so the last required `add_to_cart` call is always cut off. The cause was confirmed by replaying the gold calls through upstream (two runs, identical verdicts; every failure hit the step limit, and nothing failed for any other reason). 12 of the 63 are in the paper's 50-conversation subset, so in Table 3 they were failures for every model. The list is in `src/wildagteval/excluded_test_points.json`. Generation checks that each entry is a real upstream target point.
- **300 conversations, not the paper's 50.** Paper Table 3 used a stratified 50-conversation subset (target points 46 / 109 / 44 / 43). Upstream ships both sets, and its run scripts default to the 300. The parity subset is drawn from the paper's 50. Six files in upstream's 50-conversation folder are older versions of the corresponding 300-set files, so the adapter always uses the 300-set versions.
- **Agent interface vs. upstream's text format.**
  - The API reference is upstream's prompt file unchanged.
  - Upstream appends step-by-step rules in code (`load_centralized_prompt`): one call per response, `<API_CALL>` tags, `<End of Turn>`. Those rules are rewritten in `instruction.md` for `wildagt call` and `wildagt end-turn`.
  - `wildagt show` prints upstream's transcript text verbatim. This includes upstream's quirk of showing the next turn's user message twice when the follow-up turn starts.
  - Each `wildagt call` or `end-turn` is one model step for upstream. An agent's own reasoning or shell commands don't use steps. A call that isn't a JSON object with `api` and `params` is rejected by `wildagt` without using a step; in upstream, an unparseable response still uses a step.
  - As in upstream, the 15-step limit is not mentioned to the agent; `wildagt` reports when a turn has ended at the limit.
- **Agent stops early.** If the agent finishes without ending its turns, the runtime ends them before scoring, so whatever calls it made are scored.
- **Upstream evaluation errors.** If upstream's evaluator raises an error for a target point, it saves an error record, and upstream's analyzer scores that record as a pass (it has no expected calls to miss). The adapter writes no reward instead, so the trial counts as invalid rather than as a pass or a fail. This never happened in the oracle run or in a do-nothing run over all 1,617 tasks. Parity reports planned, valid and errored trials for each side and leaves errored trials out of both sides' scores.
- **Not adapted:**
  - the complexity-absent control columns of Table 3 (✕);
  - the cumulative setting (Figure 4);
  - the error-based settings with the LLM judge (Table 4: feature limitation, system failure);
  - the coreference ablation on the `_deref` conversations (paper App. C.2.2).
- **Randomness in upstream APIs.**
  - `find_call_device` seeds Python's `random` with `hash(user_id)`, which varies per process.
  - `lock_status` and `get_meal_suggestions` use unseeded `random`.
  - The adapter keeps upstream's behavior. Gold-call verdicts were identical across repeated runs.
- **Two containers per task.** The `wildagt-runtime` image is the same for every task (the target point is passed as environment variables), so Docker builds it once. Building it clones upstream from GitHub, and the agent's image downloads the API reference file from GitHub.

## Installation / Prerequisites

- Docker with Docker Compose. Each task starts two containers.
- Harbor (tested with `harbor==0.27.0`).
- `uv` and `git`. Generation clones upstream WildAGTEval at the pinned commit unless `--upstream-dir` is given.
- Python dependencies for generation:
  ```bash
  cd src/wildagteval
  uv sync
  ```
- API keys for the agent's model, exported as environment variables.

## Troubleshooting

- **The verifier reports "no verdict was collected", "no verdict" or "does not match this test point".** This is an infrastructure or integrity error, so no reward is written. Check the collected verdict under the trial's `artifacts/var/lib/wildagt/verdict/` and the sidecar's log (`docker compose logs wildagt-runtime` in the trial's environment); upstream's evaluator prints its progress there.
- **The runtime never becomes healthy.** The sidecar loads upstream's seven API environments and replays the gold prefix at start, which takes a few seconds. The compose healthcheck allows about two minutes.
- **The image build fails while cloning or downloading from GitHub.** Retry, or pre-build the images. Both builds fetch from `github.com` / `raw.githubusercontent.com`.

## Citation

```bibtex
@article{kim2026beyondperfectapis,
  title={Beyond Perfect APIs: A Comprehensive Evaluation of LLM Agents Under Real-World API Complexity},
  author={Kim, Doyoung and Ren, Zhiwei and Hao, Jie and Sun, Zhongkai and Wang, Lichao and Ma, Xiyao and Ye, Zack and Han, Xu and Yin, Jun and Ji, Heng and Shen, Wei and Fan, Xing and Yao, Benjamin and Guo, Chenlei},
  journal={arXiv preprint arXiv:2601.00268},
  year={2026},
  url={https://arxiv.org/abs/2601.00268}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Xu Han](mailto:hanxu2017@gmail.com).

**Issues and Contributions:**
- Submit issues and pull requests to the adapters repository.
- Follow the project's coding style and commit guidelines.

## Acknowledgement

If parity experiments use API keys provided via [parity_api_instructions.md](../parity_api_instructions.md), this section will include:

> API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).
