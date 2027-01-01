# CodeAssay → Harbor Adapter

## Overview

This adapter converts the extended version of [CodeAssay](https://github.com/Code-Assay/CodeAssay) into Harbor tasks. In each task the agent gets a short description and public tests and writes one Python module, which is graded on hidden tests.

- **Tasks:** 386, which is every task of upstream release 3.2.0 (tag `extension-2026`, commit [`9daf254`](https://github.com/Code-Assay/CodeAssay/tree/9daf254942962995886a4dff1979045b0e070724)). 185 of them come from the conference version and 201 from the extension. No task is excluded.
- **Task type:** write a self-contained Python module. The tasks fall into ten categories of 31 to 41 tasks, from algorithms and text processing to concurrency, databases and testing.
- **Grading:** the upstream hidden test file of the task, run with the upstream command. The reward is 1 if every hidden test passes and 0 otherwise. The mean reward is the share of tasks whose program passes every hidden test, the main metric of CodeAssay.
- **Bench-pool:** `bp-004081` on the [Harbor bench-pool board](https://harbor-index.github.io/bench-pool/#/board).
- **License:** MIT (upstream).

The adapter makes these changes for Harbor. The details are under [Adapter Features](#adapter-features) and [Notes & Caveats](#notes--caveats).

- The agent works in `/app` and writes the program to `/app/src/solution.py`. Upstream takes the program from a chat reply.
- The whole public test file is in the workspace, and the agent can run it as often as it wants. The upstream prompt contains only the first 80 lines of the file, and the upstream agent makes at most one repair.
- Grading runs in a separate container and uses only the program.
- A program that ends the test process before pytest has reported its result is graded 0, whatever the exit code is.

## What is CodeAssay?

CodeAssay ([Siddeeq et al., 2026](https://arxiv.org/abs/2608.03535), PROFES 2026), formerly named VibeBench, is a benchmark for Python code written by large language models. A model gets the description and the public tests of a task and may repair its program once if a public test fails. The program is then graded on hidden tests that the model has not seen. The main metric is the share of tasks whose program passes every hidden test. Upstream also reports code properties of the programs that pass, which this adapter does not compute. Upstream runs every model with two prompts, a standard one and one that also asks for secure code. This adapter uses the standard prompt.

The paper describes the conference version with 185 tasks, where seven proprietary models pass 77.3% to 98.9% of the tasks under the standard prompt. The extended version adds 201 new tasks and the results of 26 models with five repetitions each. According to the grades in release 3.2.0, these models pass 25.4% to 94.6% of the 386 tasks under the standard prompt (mean 64.0%). The mean is 86.3% on the 185 earlier tasks and 43.5% on the 201 new ones. The article on the extended version is not published yet.

## Adapter Features

- **Pinned upstream.** The adapter clones the release tag and stops if the commit is not `9daf254942962995886a4dff1979045b0e070724`. The same check applies to an existing checkout passed with `--codeassay-dir`. The task files are copied byte for byte.
- **Upstream prompt text.** `instruction.md` contains the upstream prompt with the changes listed under [Notes & Caveats](#notes--caveats). The title and the description of the task are read with the regular expressions of the upstream agent instead of a YAML parser, because 85 of the 386 `task.yaml` files are not valid YAML.
- **Upstream workspace.** `/app` holds what the upstream driver puts into the workspace of a run: `task.yaml` (title and description), `tests_public/` and a stub `src/solution.py`.
- **Separate verifier.** The tasks set `[verifier] environment_mode = "separate"` and `artifacts = ["/app/src/solution.py"]`. The hidden tests and the grader are never in the container of the agent. The verifier receives the program and Harbor's default `/logs/artifacts` directory, which the grader does not read.
- **No network.** The hidden tests and the reference solutions are public, so the agent and the verifier run with `network_mode = "no-network"`. The API host of a model is allowed at run time with `--allow-agent-host`.
- **Upstream grading.** `tests/grade.py` uses the file layout, the pytest command and the 180-second limit of the upstream function `run_suite`. As in the upstream grading container, pytest runs as the user `nobody` with a minimal environment, and every process of that user is stopped afterwards.
- **No score if the grading breaks.** `tests/test.sh` first removes old reward files. If the grader itself fails, it writes no reward and exits with an error, so Harbor reports an error and not a 0. An agent that writes nothing leaves the stub in place, and the stub gets 0. If the agent deletes the file, or Harbor cannot copy it out of the agent container, the stub in the verifier image is graded, which also gives 0. In that case `artifacts/manifest.json` of the trial lists the file with the status `failed`.
- **Pinned environment.** Python 3.12.7 and pytest 8.4.2 are the versions of the original runs. The base image is pinned by digest, and the other packages have the versions of the upstream grading container.
- **Parity agent.** Upstream uses its own agent, which makes one attempt and at most one repair after a failed public test. `codeassay_agent.py` is a port of it (`codeassay-agent`). It sends the upstream prompts and request settings and does not read `instruction.md`. The model is called from the machine that runs Harbor, so the container needs no network and never gets the API key. If the provider returns an error, the trial ends with `ApiError`, and `--max-retries` starts it again from scratch, as the upstream driver does.

## Generated Task Structure

```
codeassay/
├── task018/                              # upstream task ID
│   ├── task.toml                         # separate verifier, artifact = /app/src/solution.py
│   ├── instruction.md                    # upstream prompt, adapted to a workspace
│   ├── environment/
│   │   ├── Dockerfile
│   │   └── workspace/                    # copied to /app
│   │       ├── task.yaml                 # title and description
│   │       ├── src/solution.py           # stub, replaced by the agent
│   │       └── tests_public/test_solution.py
│   ├── solution/
│   │   ├── solve.sh
│   │   └── solution.py                   # upstream reference solution
│   └── tests/
│       ├── test.sh                       # entry point of the verifier
│       ├── grade.py                      # runs the hidden tests, writes the reward
│       └── tests_hidden/test_solution.py
└── ...
```

Adapter code:

```
src/codeassay/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── parity_codeassay.yaml
├── pyproject.toml
├── run_codeassay.yaml
├── uv.lock
└── src/codeassay/
    ├── __init__.py
    ├── adapter.py
    ├── codeassay_agent.py
    ├── main.py
    ├── parity.py
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/Dockerfile
        ├── solution/solve.sh
        └── tests/{test.sh,grade.py}
```

## Run Evaluation / Harness

From the registry, once the dataset is published:

```bash
harbor run -d code-assay/codeassay -a claude-code -m anthropic/claude-haiku-5-5 --allow-agent-host api.anthropic.com
```

With local tasks, generated as described in the next section, from the root of the repository:

```bash
# Oracle, expected to pass every task
harbor run -c src/codeassay/run_codeassay.yaml

# An agent on all tasks, or on one task
harbor run -p datasets/codeassay -a claude-code -m anthropic/claude-haiku-5-5 --allow-agent-host api.anthropic.com
harbor trial start -p datasets/codeassay/task018 -a claude-code -m anthropic/claude-haiku-5-5 --allow-agent-host api.anthropic.com
```

The port of the upstream agent, on one task and with the planned parity settings:

```bash
export OPENROUTER_API_KEY=...
PYTHONPATH=src/codeassay/src harbor run -c src/codeassay/parity_codeassay.yaml -p datasets/codeassay -i "*task018"
```

The task generator needs only the Python standard library, so `pyproject.toml` has no runtime dependencies. The parity agent runs inside Harbor's Python environment, which supplies `harbor` and `openai`; `PYTHONPATH` makes the adapter module available there.

## Usage: Create Task Directories

```bash
cd src/codeassay
uv sync
uv run codeassay --output-dir ../../datasets/codeassay                             # all 386 tasks
uv run codeassay --output-dir ../../datasets/codeassay --overwrite                 # replace existing task directories
uv run codeassay --output-dir /tmp/codeassay --task-ids task018 task256            # selected tasks
uv run codeassay --output-dir /tmp/codeassay --limit 5                             # the first five tasks
uv run codeassay --output-dir /tmp/codeassay --codeassay-dir /path/to/CodeAssay    # use an existing checkout
```

Without `--codeassay-dir`, the adapter clones upstream into a temporary directory. Generating all 386 tasks takes a few seconds.

## Comparison with Original Benchmark (Parity)

**Oracle.** With Harbor 0.31.0 and Docker 28.0.4, the oracle agent passed all 386 tasks (mean reward 1.000, no exceptions) at `fa2ce81`. [This run](https://github.com/dengzhe-hou/adapters/actions/runs/51301766333/attempts/2) used Linux runners of GitHub Actions, generated the tasks with the command above and built every image from its Dockerfile. An earlier oracle run with Apptainer on a Slurm cluster gave the same result, and the `nop` agent got 0 on all 386 tasks there. The Apptainer runs used one prebuilt image with the base image and the packages of `environment/Dockerfile`, and the script for that setup is not part of the adapter.

**Grader check on stored programs (historical grader matching `1ae2401`).** The upstream repository contains the 2,590 final programs of the conference study (seven models, two prompts, 185 tasks) and their hidden-test grades. `tests/test.sh` of the generated tasks gave every one of them the same grade as upstream, 2,383 passes and 207 failures. 160 of the 207 failing programs pass the public tests, so only the hidden tests show that they are wrong.

**Historical sentinel grader (matching `791f50f`).** These results predate the structured reports in `609eff77`. The full checks have not been repeated with that revision. Running the generated `tests/test.sh` in Apptainer with Python 3.12.7 and pytest 8.4.2 gave reward 1 for all 386 reference solutions and 0 for all 386 empty stubs. All 772 runs wrote a reward. Replaying all five standard repetitions of `deepseek-v4-flash-0731` from the release archive (1,930 final programs across all 386 tasks) matched upstream `grades.csv` on 1,929 of 1,930 programs, including all 1,005 programs on the 201 extension tasks (632 passes) and 924 of 925 programs on the 185 conference tasks (877 adapter passes versus 876 upstream). Across repetitions 1 through 5, the adapter passed 303, 303, 300, 304 and 299 tasks, compared with 302, 303, 300, 304 and 299 upstream. The sole difference was `task092` in repetition 1, where the generated program calls `event.wait()` while holding its lock and deadlocks under thread contention (timing out at 180 seconds in upstream Linux container regrading) but completed before another thread entered the wait branch on a single CPU.

**Parity runs.** No parity run has been made yet. The table shows the planned configuration, which has to be agreed with the Harbor team first.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| codeassay-agent@3.2.0 | deepseek/deepseek-v4-flash-0731 | hidden-test pass rate (%) | 5 (planned) | 386 (100%) | pending | pending |

For each side, count one final outcome per task after retries and divide the number solved by 386. An exhausted provider error scores zero. Harbor 0.31.0 normally drops `ApiError` from the mean. The parity YAML keeps its verifier result. Use the check below for the reported score, even if the dashboard shows a different mean. It counts a failed repair request as zero even if the first draft passed hidden tests. A missing, duplicate or invalid score or an infrastructure error makes the run incomplete. Require the same 386 task IDs upstream.

From the repository root, run `PYTHONPATH=src/codeassay/src python -m codeassay.parity jobs/<job-name>` on each completed Harbor job. The parity YAML uses 900 seconds per request, the upstream reissue limit. Upstream uses 300 seconds on the initial attempt and 900 on reissue. Harbor starts a fresh agent on each retry, so the YAML uses one limit for both.

The commands below run the oracle on all tasks with Docker. The commands for both sides of the parity runs will be added with the results.

```bash
cd src/codeassay && uv run codeassay --output-dir ../../datasets/codeassay && cd ../..
harbor run -c src/codeassay/run_codeassay.yaml
```

Links: [original benchmark](https://github.com/Code-Assay/CodeAssay/tree/9daf254942962995886a4dff1979045b0e070724)

## Notes & Caveats

- **Prompt changes.** The instruction keeps the wording of the upstream prompt except for these points. The path is `/app/src/solution.py`. "Only output code" is left out, because the agent writes a file. The excerpt of the public tests is replaced by the path of the full file and the command that runs it. A last sentence says that only `/app/src/solution.py` is collected.
- **No limit on repairs.** The upstream agent makes at most one repair after a failed public test. A standard agent such as Claude Code can test and change its program as often as it wants within the time limit of 30 minutes, so its score is not directly comparable with the upstream scores.
- **Descriptions with YAML syntax.** Upstream inserts the raw text of the `description` field into its prompt, so 294 of the 386 descriptions keep quotation marks, escapes or a block indicator such as `>-`. The instruction shows the same text as the original prompt.
- **Hidden suite.** The reward uses the original `tests_hidden` files. The stricter `suites/hplus` suite is outside this comparison.
- **Unspecified requirements.** The following hidden checks go beyond the task descriptions and public tests. Some signatures give a type without specifying how to reject other inputs. We keep the upstream tests unchanged for parity.

  - [task230](https://github.com/Code-Assay/CodeAssay/blob/9daf254942962995886a4dff1979045b0e070724/tasks/python/task230/tests_hidden/test_solution.py#L81-L82) `RowCache` must raise `ValueError` for `max_entries=True`.
  - [task252](https://github.com/Code-Assay/CodeAssay/blob/9daf254942962995886a4dff1979045b0e070724/tasks/python/task252/tests_hidden/test_solution.py#L55-L56) `encode_frame` must raise `ValueError` for `opcode=True`.
  - [task270](https://github.com/Code-Assay/CodeAssay/blob/9daf254942962995886a4dff1979045b0e070724/tasks/python/task270/tests_hidden/test_solution.py#L92-L97) While the writer runs for `cfg.txt`, exactly one name must start with `.cfg.txt.` in the target directory.
  - [task287](https://github.com/Code-Assay/CodeAssay/blob/9daf254942962995886a4dff1979045b0e070724/tasks/python/task287/tests_hidden/test_solution.py#L69-L72) `kmeans` must raise `ValueError` for a tuple of points and separately for `k=True`.
  - [task341](https://github.com/Code-Assay/CodeAssay/blob/9daf254942962995886a4dff1979045b0e070724/tasks/python/task341/tests_hidden/test_solution.py#L48-L50) `repr(GoldenResult(True, [], created=True))` must contain `matched=True`.
  - [task357](https://github.com/Code-Assay/CodeAssay/blob/9daf254942962995886a4dff1979045b0e070724/tasks/python/task357/tests_hidden/test_solution.py#L34-L35) `ReplicaReader` must raise `TypeError` at construction for a non-callable `health`.
  - [task360](https://github.com/Code-Assay/CodeAssay/blob/9daf254942962995886a4dff1979045b0e070724/tasks/python/task360/tests_hidden/test_solution.py#L20-L24) `unsign_cookie` must reject a signature whose last character is changed even when it decodes to the same bytes, and must raise `ValueError` for `max_age=True` ([L52-L56](https://github.com/Code-Assay/CodeAssay/blob/9daf254942962995886a4dff1979045b0e070724/tasks/python/task360/tests_hidden/test_solution.py#L52-L56)).
  - [task413](https://github.com/Code-Assay/CodeAssay/blob/9daf254942962995886a4dff1979045b0e070724/tasks/python/task413/tests_hidden/test_solution.py#L47-L48) `grouped_percentiles` must raise `TypeError` for a tuple of rows.

- **Grading and early exits.** Upstream accepts pytest exit code 0. Here the supervisor also requires two reports over a dedicated socket. Before the tests run, pytest reports a nonempty list of distinct hidden test IDs. After pytest returns successfully, the worker reports the results. Setup, call and teardown must each pass for every collected ID in order. Missing reports earn 0. Standard output and error are diagnostic only.
- **Process cleanup.** The supervisor adopts orphaned descendants of this task and reaps them after the pytest worker exits. It sends kill signals only to its own remaining children, for at most 50 sweeps with a 0.1-second wait after each sweep and a final check. If live children remain, grading fails with an infrastructure error and writes no reward. The hidden-test limit remains 180 seconds and the verifier limit remains 300 seconds.
- **One process for tests and program.** The hidden tests import the program into the pytest process, as they do upstream. The program cannot write the reward file, but code written to manipulate pytest from inside that process could still pass. The upstream tests work directly with the objects of the module, so the program cannot run in a process of its own unless the tests are changed.
- **Grading platform.** The published upstream grades were produced on the macOS computer of the authors. For the extended study, upstream later graded all 76,130 distinct final programs again in a Linux container with the Python and package versions used here. 51 of them got a different grade, and the pass rate of a model under one prompt changed by at most 0.31 percentage points.
- **Third-party packages.** The image contains PyYAML, toml, numpy and requests, as the upstream grading container does. The prompt asks for the standard library only, but the description of one task (`task10`) asks for PyYAML.
- **Timing.** Some hidden tests measure time or run threads. A hidden test of `task292`, for example, has to finish within 2 seconds. Do not run many more trials at once than the machine has CPUs.
- **Difficulty field.** Upstream does not rate the difficulty of its tasks, so `task.toml` says `medium` for all of them.

## Installation / Prerequisites

- Docker on a Linux host, or another Harbor environment that supports a separate verifier and can switch to `no-network` after the container has started. Docker Desktop on a Mac cannot do this (see [Troubleshooting](#troubleshooting)).
- [uv](https://docs.astral.sh/uv/), git, and Python 3.13 or later for the adapter.
- The Harbor CLI (`uv tool install harbor`). The runs reported here used Harbor 0.31.0.
- Network access while the tasks are generated and while the images are built.

## Troubleshooting

- **The agent cannot reach its model.** With `--allow-agent-host`, the agent reaches only the hosts named there, so name the host it really calls. If `ANTHROPIC_BASE_URL` points to a gateway, this is the host of the gateway and not `api.anthropic.com`. Without the option, Harbor 0.31.0 tries to allow the right host on its own, based on the API key and the base URL.
- **`network_mode='no-network' is not supported` or `cannot change network policy after start`.** The chosen environment cannot enforce the network policy of the tasks. This also happens with Docker if the kernel lacks `CONFIG_NFT_FIB_INET`, as with Docker Desktop on a Mac. Use Docker on a Linux host or one of the providers listed in the [Harbor documentation](https://docs.harborframework.com/tasks/network-policies). To try the tasks on such a machine anyway, delete the two `network_mode` lines from the generated `task.toml` files. The agent can then find the hidden tests and the reference solutions on the internet, so the scores of such a run are not valid results.
- **`... is at commit ..., expected 9daf254...`.** The checkout passed with `--codeassay-dir` is not at the pinned commit. Run `git checkout extension-2026` in it.
- **A trial ends with `RewardFileNotFoundError`.** The grading itself failed, so no reward was written. The reason is in `verifier/test-stdout.txt` of the trial. Run the trial again.

## Citation

```bibtex
@misc{siddeeq2026codeassay,
  title         = {CodeAssay: A Multi-Metric Benchmark with Audited Ground Truth for LLM Code Generation},
  author        = {Shahbaz Siddeeq and Muhammad Waseem and Umar Subhan Malhi and Pekka Abrahamsson},
  year          = {2026},
  eprint        = {2608.03535},
  archivePrefix = {arXiv},
  primaryClass  = {cs.SE},
  doi           = {10.1007/978-3-032-45954-1_28},
  url           = {https://arxiv.org/abs/2608.03535}
}
```

The paper covers the conference version. The release with all 386 tasks is archived on Zenodo:

```bibtex
@misc{siddeeq2026codeassayrelease,
  title     = {Protocol Choices and Repeated Runs in a Code Generation Benchmark: An Extended Study of CodeAssay},
  author    = {Shahbaz Siddeeq and Muhammad Waseem and Umar Subhan Malhi and Jussi Rasku and Mika Saari and Kai-Kristian Kemell and Pekka Abrahamsson},
  year      = {2026},
  version   = {3.2.0},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.25376463}
}
```

## Authors & Contributions

- **Adapter:** Dengzhe Hou (Tohoku University).
- **Benchmark:** Shahbaz Siddeeq, Muhammad Waseem, Umar Subhan Malhi, Jussi Rasku, Mika Saari, Kai-Kristian Kemell and Pekka Abrahamsson. All tasks, tests and reference solutions come from the upstream repository.
