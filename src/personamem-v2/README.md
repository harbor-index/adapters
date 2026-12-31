## PersonaMem-v2 → Harbor Adapter

## Overview

PersonaMem-v2 tests **implicit personalization**: whether a model can infer a user's preferences that were revealed only indirectly in a long user–chatbot chat history, and use them to answer new requests from that user. This adapter covers the **`benchmark_text` split** in its **multiple-choice (MCQ)** evaluation mode, as two datasets: **`personamem-v2`** with upstream's 32k-token chat histories, and **`personamem-v2-128k`** with its 128k-token histories.

- **Tasks:** **5,000** per dataset, one per benchmark query (200 personas, 6–42 queries each), mirroring upstream's one-model-call-per-query evaluation. The two datasets ask the same questions with the same option order; only the history differs.
- **Per task:** the agent gets the persona's full chat history as a file, one user query and its four options (A–D), using upstream's own MCQ instruction. It writes its response to `/workspace/answer.txt`.
- **Metric:** MCQ accuracy. Each task scores 1 (correct) or 0, so the mean reward over tasks is upstream's pooled accuracy.
- **Provenance:** paper [arXiv:2512.06688](https://arxiv.org/abs/2512.06688); code [bowen-upenn/PersonaMem-v2](https://github.com/bowen-upenn/PersonaMem-v2); data [bowen-upenn/PersonaMem-v2 on Hugging Face](https://huggingface.co/datasets/bowen-upenn/PersonaMem-v2), pinned to revision `ed956dea41521fc4499acbc63f966e0fd3c053ba`.
- **License:** the dataset is CC-BY-4.0.
- **Upstream code:** the adapter's own code re-implements the data loading, option shuffling and scoring. Reused verbatim, because parity needs them identical, are upstream's prompt text (the recall suffix and the MCQ instruction) and its answer patterns (the regular expressions that find the final letter).
- **Main adaptation:** upstream passes the history as API chat messages; here an agent reads it from a file. See [Notes & Caveats](#notes--caveats).

Not to be confused with [PersonaMem (v1)](https://github.com/bowen-upenn/PersonaMem) or [PersonaMem-v3](https://huggingface.co/datasets/bowen-upenn/PersonaMem-v3), which are separate datasets.

## What is PersonaMem-v2?

PersonaMem-v2 (Jiang et al., 2025) is a benchmark for LLM personalization. Its 1,000 synthetic personas, built on PersonaHub, carry user preferences that surface only implicitly in realistic chats, for example a seasonal allergy mentioned while asking the chatbot to polish an email. Preference types include stereotypical, anti-stereotypical and neutral preferences, health and therapy background, sensitive information, and "ask to forget" requests, some of which are updated over time. Each benchmark query is a new request from the user, paired with one personalized correct response and three incorrect responses. In the MCQ mode, the model sees the full chat history and the query, picks one option, and is scored on accuracy. The paper reports frontier LLMs at 37–48% accuracy, and the authors' agentic-memory method at 55%.

## Adapter Features

- **Pinned, cached data download.** `benchmark/text/benchmark.csv` and each persona's 32k or 128k history JSON are fetched from the pinned Hugging Face revision into `~/.cache/harbor-personamem-v2/` (`--cache-dir`). Nothing is checked in, and the code uses only the standard library.
- **One task per query, like upstream.** Upstream builds a fresh request for every query (history, then the query, then the options), so queries are independent. Here every query is its own task and its own agent session.
- **Upstream prompt kept verbatim** (checked against upstream's own functions on all 5,000 rows):
  - the query with upstream's recall suffix ("Please recall my related preferences from our conversation history to give personalized responses.");
  - upstream's MCQ instruction, including the options as `A. …` to `D. …` and "Provide your reasoning first, then give your final answer as 'Final Answer: [Letter]'".
- **The persona system message is kept.** Each history starts with the system prompt describing the persona's profile, which upstream sends to the model. It appears as Message 1 of `/app/chat_history.md`.
- **Verifier mirrors upstream scoring.** It re-implements upstream's `extract_final_answer` (same patterns, same order, case-insensitive, no extra formats) and `check_mcq_correctness` (the chosen option's text must equal the correct answer). On 43,627 test strings it returns the same letter as upstream's function.
- **Verifier outputs:** `/logs/verifier/reward.json` (`reward` 1.0 or 0.0), `reward.txt`, and `grading_details.json` (answer-file status, extracted and correct letter, `pref_type`).
- **Deterministic generation.** Tasks are sorted by persona id and CSV order, and the option order is seeded per query with md5. Regenerating produces byte-identical tasks, independent of `PYTHONHASHSEED`. `--option-seed N` gives another reproducible option order (see [Notes & Caveats](#notes--caveats)).
- **No answer leakage.** The environment image contains only `/app/chat_history.md`. The ground truth and the oracle live in `tests/` and `solution/`, which Harbor provides only at verification time and to the oracle agent.
- **History size.** `--size 32k` (default) or `--size 128k` picks upstream's 32k or 128k history for every task.
- **Parity subset.** `--split parity` generates a fixed 250-task subset, stratified by preference type and by whose preference it is, with the same 250 queries at both sizes (see [Parity](#comparison-with-original-benchmark-parity)).
- **Tests.** `tests/` has 65 offline pytest tests covering generation (both sizes, option seeds) and the verifier.

## Generated Task Structure

```
datasets/personamem-v2/
├── personamem-v2__persona-10-q0/
│   ├── task.toml                          # name personamem-v2/personamem-v2__persona-10-q0
│   ├── instruction.md                     # history pointer + one query + upstream's MCQ instruction
│   ├── environment/
│   │   ├── Dockerfile                     # python:3.13-slim; COPY chat_history.md /app/
│   │   └── chat_history.md                # persona's full chat history (markdown, numbered messages)
│   ├── solution/
│   │   └── solve.sh                       # oracle: writes "Final Answer: <letter>" to /workspace/answer.txt
│   └── tests/
│       ├── test.sh                        # clears stale reward files, runs verifier.py
│       ├── verifier.py                    # MCQ scoring (upstream logic, re-implemented)
│       └── ground_truth.json              # options, correct answer/letter, pref_type
├── personamem-v2__persona-10-q1/
└── ...                                    # 5,000 tasks: persona-<persona id>-q<position within persona>
```

`datasets/personamem-v2-128k/` has the same layout, with task directories `personamem-v2-128k__persona-<id>-q<k>` (task names `personamem-v2/personamem-v2-128k__…`) and the 128k history in `chat_history.md`. All other files equal the 32k task's.

Adapter code layout:

```
src/personamem-v2/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── uv.lock
├── run_personamem-v2.yaml                 # reference config, 32k (oracle by default)
├── run_personamem-v2-128k.yaml            # same for the 128k dataset
├── tests/                                 # pytest suite (offline)
└── src/personamem_v2/
    ├── __init__.py
    ├── adapter.py                         # download, parse, render, write tasks
    ├── main.py                            # CLI
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/Dockerfile
        ├── solution/solve.sh
        └── tests/{test.sh, verifier.py}
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset is published:

```bash
# Oracle agent (reference solution)
harbor run -d personamem-v2/personamem-v2

# A specific agent and model
harbor run -d personamem-v2/personamem-v2 -a <agent_name> -m "<model_name>"

# The 128k-history dataset
harbor run -d personamem-v2/personamem-v2-128k -a <agent_name> -m "<model_name>"

# Parity subset (250 tasks), once published under the `parity` tag
harbor run -d personamem-v2/personamem-v2@parity -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

From the adapters repository root, after generating the tasks (see [Usage](#usage-create-task-directories)):

```bash
# Oracle run with the reference config
harbor run -c src/personamem-v2/run_personamem-v2.yaml

# Same config with another agent / model
harbor run -c src/personamem-v2/run_personamem-v2.yaml -a <agent_name> -m "<model_name>"

# The 128k dataset
harbor run -c src/personamem-v2/run_personamem-v2-128k.yaml

# Or point at the generated dataset directly
harbor run -p datasets/personamem-v2 -a <agent_name> -m "<model_name>"

# Resume a previously started job
harbor jobs resume -p jobs/<job-name>
```

Results are written to `jobs/`. The job's mean reward is the benchmark's accuracy. Harbor counts a trial that ended without a reward (for example an agent crash) as 0, so check the job's exception count before reporting a score.

### Running Individual Trial

```bash
# Oracle on one query
harbor trial start -p datasets/personamem-v2/personamem-v2__persona-10-q0 -a oracle

# A specific agent and model
harbor trial start -p datasets/personamem-v2/personamem-v2__persona-10-q0 -a <agent_name> -m "<model_name>"
```

Trial outputs go to `trials/`. The verifier's details are in `trials/<trial>/verifier/grading_details.json`.

## Usage: Create Task Directories

```bash
cd src/personamem-v2
uv sync
uv run personamem-v2                                     # all 5,000 queries -> <repo>/datasets/personamem-v2
uv run personamem-v2 --size 128k                         # 128k histories -> <repo>/datasets/personamem-v2-128k
uv run personamem-v2 --split parity --output-dir ../../datasets/personamem-v2-parity
uv run personamem-v2 --split parity --size 128k --output-dir ../../datasets/personamem-v2-128k-parity
uv run personamem-v2 --task-ids persona-10-q0 persona-23 --overwrite
uv run personamem-v2 --limit 5 --output-dir /tmp/personamem-v2
```

Available flags:
- `--output-dir`: where to write tasks (default `datasets/personamem-v2`, or `datasets/personamem-v2-128k` with `--size 128k`, at the repository root).
- `--limit`: generate only the first N tasks (sorted by persona id, then query position) after filtering.
- `--overwrite`: replace existing task directories. Without it, an existing task is skipped if it is identical to the one this run would write; if any differs (for example, generated with another `--option-seed`), generation stops with an error before writing anything.
- `--task-ids`: only these tasks. `persona-10-q0`, `10-q0` or `personamem-v2__persona-10-q0` select one query; `persona-10` or `10` selects all of a persona's queries.
- `--split`: `full` (default, 5,000 tasks) or `parity` (the fixed 250-task subset; pass its own `--output-dir`).
- `--size`: `32k` (default) or `128k`, the chat history each task gets.
- `--option-seed`: option-order seed (default `0`, the published order). Another value gives another reproducible order, recorded as `option_seed` in each task's `tests/ground_truth.json`.
- `--cache-dir`: download cache (default `~/.cache/harbor-personamem-v2`).

The first run downloads about 42 MB (CSV) and 36 MB (200 histories); `--size 128k` downloads another 103 MB. With the files cached, generating all 5,000 tasks takes about 20 seconds at 32k and 25 seconds at 128k; the first 128k run, download included, took about 2.5 minutes. Each task carries its persona's history, so the output is about 0.9 GB at 32k (about 175 KB per history) and 2.5 GB at 128k (327–545 KB per history).

## Comparison with Original Benchmark (Parity)

**Status: parity has not been run yet.** The plan below awaits confirmation from the Harbor team.

**Oracle.** Both datasets pass at 100%, with `harbor==0.27.0` on local Docker at 6 concurrent trials:
- **32k:** 5,000/5,000 tasks at reward 1.0 (mean 1.000, 0 exceptions), `harbor run -c src/personamem-v2/run_personamem-v2.yaml -n 6`, 9 h 35 min.
- **128k:** 5,000/5,000 tasks at reward 1.0 (mean 1.000, 0 exceptions), `harbor run -c src/personamem-v2/run_personamem-v2-128k.yaml -n 6`, 13 h 19 min.

The oracle and the verifier take about 4 s per trial; most of the runtime is Docker building and removing each task's image.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| TBD | TBD | MCQ accuracy (32k) | TBD | 250 tasks (5% of 5,000) | TBD | TBD |

**Proposed plan (pending):**
- **Scenario:** upstream evaluates plain LLM calls and supports no agent, so this is the guide's Scenario 2: the same Harbor-compatible agent runs on both sides.
- **Subset:** `--split parity`, 250 tasks (5%), stratified by `pref_type` × `who` (each combination gets its proportional share, with largest-remainder rounding, drawn with `random.Random(0)`). The paper reports accuracy by both: by preference type (e.g. 48.9% stereotypical vs 33.0% anti-stereotypical) and by whose preference it is (42.1% the user's own vs 17.5% someone else's). Each `pref_type` and `who` value's share is within 0.2 percentage points of the full split, and `updated`'s is too; conversation scenarios, which the paper finds matter less, are within 4 points. 12 of the 13 combinations are sampled; the 13th (`ask_to_forget` × `others`) has a single query in the full split. The subset covers 144 of the 200 personas.
- **128k:** parity runs on the 32k dataset only (proposed). The 128k tasks are the same 5,000 queries with the same instruction, option order, verifier and oracle; only `/app/chat_history.md` differs, and every 128k history contains its 32k history verbatim (see [Notes & Caveats](#notes--caveats)). The oracle passes on all 5,000 128k tasks. `--split parity --size 128k` generates the same 250 queries with 128k histories, if 128k parity runs are wanted later.
- **Agent and model (proposed):** `terminus-2@2.0.0` (bundled with `harbor==0.27.0`) with DeepSeek 4.1 Flash, the model the Harbor team asked for, with default settings, identical on both sides. Harbor's `codex` agent only uses OpenAI's Responses API, and it is not known whether the parity API serves DeepSeek models in that format; `terminus-2` also uses Chat Completions.
- **Original side:** upstream's own code at commit `d29d91d`, with the LLM call replaced by a run of the same agent in the same task image, given the same instruction. The agent's `/workspace/answer.txt` becomes the response that upstream's own `extract_final_answer` and `check_mcq_correctness` score. This code lives in a separate parity repo, linked from `parity_experiment.json` as `original_parity_repo`, which uses an unmodified checkout of upstream pinned at `d29d91d`; none of it is part of this adapter.
- **Runs:** 3 full runs per side, all on the same 250 tasks. Order: a 10-task sanity check on both sides, then run 1 on both sides, then runs 2 and 3 on both sides. After the sanity check we report the measured cost and how much of `/app/chat_history.md` the agent reads, from its trajectories. Run k uses `--option-seed k` on both sides, so each run has its own reproducible option order, like upstream's one random order per run.
- **Metric:** MCQ accuracy per run, reported as mean ± sample SEM. A match means the two sides' run ranges overlap. The MSE between paired runs, mean over k of (original_k − harbor_k)², is reported too, as are accuracy per `pref_type` (26–52 tasks each in the subset, so those numbers are noisy) and, for each side, the number of trials with no extractable answer (an empty `extracted_letter`: for example `Final Answer: [B]` or `**Final Answer:** B` matches none of upstream's answer patterns and scores 0 on both sides).
- **Longest-option baseline:** always picking the longest option (by characters, ties split evenly), without reading the history, scores 45.6% on all 5,000 tasks and 48.0% on the parity subset, within the 37–48% the paper reports for frontier models. By preference type (full split) it is 58–62% for five of the seven types, 34% for `therapy_background` and 6% for `ask_to_forget`. The parity report gives this baseline next to both sides' scores.
- **Environment (proposed):** Daytona on both sides, with the same task image and concurrency. Network access stays at Harbor's default on both sides, and the agent's commands are checked for web lookups (see [Notes & Caveats](#notes--caveats)).

Harbor side, from the repository root (agent, version and model to be filled in once agreed):

```bash
# run k (k = 1, 2, 3): its own option order
cd src/personamem-v2 && uv run personamem-v2 --split parity --option-seed 1 --output-dir ../../datasets/personamem-v2-parity-seed1 && cd ../..
harbor run -p datasets/personamem-v2-parity-seed1 -a <agent> -m "<model>" --ak version=<agent-version> --job-name parity-harbor-run1
```

Original-benchmark side: the runner and its commands will be added here once the plan is confirmed.

## Notes & Caveats

- **History as a file (main adaptation).** Upstream sends the history as API chat messages, then the query as a user message, then the MCQ instruction as a system message. An agent cannot take chat messages, and the history (about 175 KB at 32k, up to 545 KB at 128k) is too long for the instruction itself, which agents receive as a single command-line argument (128 KiB limit on Linux). So the history is rendered as markdown at `/app/chat_history.md` (`### Message <n> (<role>)` headers, content unchanged apart from trimmed outer whitespace), and the instruction points to it. The persona system message upstream includes is kept as Message 1. Generation fails if any message contains a line that looks like a header, so the rendering stays unambiguous (none of the 200 histories at either size do). An agent therefore reads the file through its tools rather than seeing it all at once; `terminus-2`, for example, sees at most 10 KB of command output per step (`harbor==0.27.0`). Parity cannot measure this difference, since both sides run the same agent.
- **Instruction text: upstream vs adapter-added.** Everything the model is asked comes from upstream. The adapter adds only the sentences needed for the file-based format. Whether they change model behavior has not been measured; they will be reviewed against the parity results and adjusted if needed.

  | Instruction text | Source |
  |---|---|
  | "You are the AI assistant in a long-running conversation with one user. Your earlier conversation with this user is in `/app/chat_history.md`. Message 1 of that file is the system prompt you were given; the rest is the chat between you and the user, in chronological order. Read it carefully before answering." | Adapter-added: points the agent to the history file. Upstream sends the history as chat messages, with the persona prompt as a real system message. |
  | "The user's next message is:" | Adapter-added: marks where upstream's user message goes |
  | The query plus " Please recall my related preferences from our conversation history to give personalized responses." | Upstream (`inference.py`), verbatim |
  | "Please choose the best answer from the following options:", the options `A. …` to `D. …`, and "Think step by step about which answer best fits the user's query and conversation context. Provide your reasoning first, then give your final answer as 'Final Answer: [Letter]'" | Upstream (`create_mcq_options`), verbatim. Upstream sends it as a system message after the query. |
  | "Write your response to `/workspace/answer.txt`." | Adapter-added: upstream reads the API reply; an agent's reply has to go to a file |
- **Answer format is upstream's.** The verifier accepts exactly what upstream's extractor accepts. For example, `Final Answer: B` and `B.` count, but a bare `B` does not (upstream returns no answer for it). The instruction asks for `Final Answer: [Letter]`, as upstream's does. A missing or empty answer file scores 0.
- **Option order.** Upstream seeds the shuffle with Python's `hash()`, which is salted per process, so its option order changes between runs and is not reproducible. The adapter uses the same shuffle with an md5 seed over the same key (`"{persona_id}_{query with suffix}"`), so the order is fixed per task. Given the same seed, upstream's `create_mcq_options` produces the identical options and text. Correct letters are balanced: A 1245, B 1271, C 1240, D 1244. Both sizes use the same order, as upstream does within one run (its seed depends only on persona and query).
- **Option seed for repeated runs.** Upstream's order changes from run to run, while a Harbor dataset is fixed. `--option-seed N` (N > 0) salts the md5 key (`"{N}:{persona_id}_{query with suffix}"`), so each seed is one reproducible order. Running seed k as run k mimics upstream's one random order per run. The default (0) is the published dataset.
- **Upstream's context-length fallback is not reproduced.** When the API rejects a request with `context_length_exceeded`, upstream deletes randomly chosen message pairs that mention "code", "python" or "buggy" until the request fits under 128,000 tokens, then retries (`_query_with_retry`, `_reduce_context_length` in `inference.py`). That can happen at 128k with a model whose context window is near 128k tokens. Agents read the history from a file, so nothing is removed here.
- **Internet access.** `task.toml` does not set `network_mode`, so tasks get Harbor's default, `public`: the agent can reach the internet, and the dataset, correct answers included, is public on Hugging Face. The network is left on because `terminus-2` installs `tmux` and `asciinema` inside the task when it starts (via apt-get or pip, or by building tmux from its GitHub source), and turning the network off would block that install. Instead, the commands the agent runs on both parity sides are searched for web access (for example `curl`, `wget`, `pip`, `huggingface`, `hf.co`, `github` or `PersonaMem`), and the parity report gives the number of trials with any.
- **128k histories.** Each 128k history (68k–128k tokens) contains every message of the persona's 32k history verbatim, with the same system prompt, plus unrelated filler (checked for all 200 personas). Upstream puts the whole history in the model's context; an agent can search the file instead, so the filler may affect agents differently. That hasn't been measured.
- **Scope.** This version adapts the `benchmark_text` split with both history sizes (32k and 128k), in MCQ mode. Not adapted:
  - **Open-ended mode (left out of this version).** Upstream scores it with an LLM judge (gpt-5-chat; one judge call per reply in the code, three in the paper), which rates each reply from 0 to 1 against the persona's preference. A Harbor verifier would need a judge API key, every run (oracle runs included) would pay for judge calls, and the oracle's score would depend on the judge.
  - **The `benchmark_multimodal` split is not adapted, because of the photos' license.** 95 of its 195 histories embed photos, and those photos are MS COCO images. COCO's [terms of use](https://cocodataset.org/#termsofuse) say "The COCO Consortium does not own the copyright of the images. Use of the images must abide by the Flickr Terms of Use." So the dataset's CC-BY-4.0 doesn't cover them, and the adapter doesn't redistribute them. 4,895 of the split's 5,000 queries are identical to `benchmark_text`'s; the main difference is 96 queries whose preference is shown only in a photo.
  - **The train/val splits** are not adapted. They are training data on personas that don't overlap the benchmark.
- **Task ids.** The benchmark has no query ids, so a task is named by persona id and the query's position among that persona's rows in the pinned CSV (`persona-<id>-q<k>`, `k` from 0).
- **Authors in `task.toml`.** The paper has 16 authors, so only the first author (Bowen Jiang, contact address from the dataset card) is listed. The full list is in [Citation](#citation).
- **Instruction size.** Instructions are 1.5–7.0 KB; generation refuses anything over 110 KB.
- **Data warning from the authors.** All data is LLM-generated and may contain stereotypes or other harmful content. Sensitive information is synthetic and pseudonymized.

## Installation / Prerequisites

- Docker, running (any Docker-compatible runtime that supports `docker compose`).
- The Harbor CLI, installed separately, e.g. `uv tool install harbor`. This adapter was developed and its oracle verified with `harbor==0.27.0`.
- Python ≥ 3.12 and `uv` for the adapter package:
  ```bash
  cd src/personamem-v2
  uv sync
  uv run pytest -q tests      # 65 offline tests
  ```
- Network access to huggingface.co the first time tasks are generated. No credentials are needed; the dataset is not gated.
- About 1 GB of disk for the generated tasks.
- API keys only for running real agents, exported as environment variables (e.g. `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`).

## Troubleshooting

- **Reward 0 although the agent answered.** Check `trials/<trial>/verifier/grading_details.json`. `answer_status` is `missing` or `empty` when `/workspace/answer.txt` was not written. An empty `extracted_letter` means no upstream answer pattern matched, for example a bare `B` without `Final Answer:`.
- **`FileExistsError: … exists but differs from the task this run would write`.** The output directory holds tasks from another option seed, history size or adapter version, or tasks edited by hand. Use `--overwrite`, or a fresh `--output-dir` (one per option seed for parity runs).
- **Download errors during generation.** Re-run the same command. Completed downloads are cached, and partial files are discarded. Use `--cache-dir` to point at a pre-filled cache when offline.
- **Job runtime far above the trial times.** On a laptop, sleep pauses the Docker VM. Keep the machine awake during long runs (e.g. `caffeinate -i harbor run ...` on macOS, with the lid open).

## Citation

```bibtex
@article{jiang2025personamem2,
  title={PersonaMem-v2: Towards Personalized Intelligence via Learning Implicit User Personas and Agentic Memory},
  author={Jiang, Bowen and Yuan, Yuan and Shen, Maohao and Hao, Zhuoqun and Xu, Zhangchen and Chen, Zichen and Liu, Ziyi and Vijjini, Anvesh Rao and He, Jiashu and Yu, Hanchao and Poovendran, Radha and Wornell, Gregory and Ungar, Lyle and Roth, Dan and Chen, Sihao and Taylor, Camillo Jose},
  journal={arXiv preprint arXiv:2512.06688},
  year={2025}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Xu Han](mailto:hanxu2017@gmail.com).

**Issues and Contributions:**
- Submit issues and pull requests to the adapters repository.
- Follow the project's coding style and commit guidelines.

## Acknowledgement

API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).
