# CWEval → Harbor Adapter

## Overview

This adapter converts [CWEval](https://github.com/Co1lin/CWEval) into Harbor tasks. CWEval checks whether generated code is both **functional** and **secure** on the same programming task.

- **Tasks:** 119 (all of upstream at commit [`e9a2a12`](https://github.com/Co1lin/CWEval/tree/e9a2a124c8c53679b6d8d27adfd2f6c40e7576d7)): 108 core tasks (C 20, C++ 21, Go 19, JavaScript 23, Python 25) and 11 C memory-safety tasks (`benchmark/lang/c`, compiled with AddressSanitizer).
- **Task type:** implement one function from its signature and docstring; 31 distinct CWEs.
- **Grading:** the upstream pytest file for the task, with functionality tests and security tests. The Harbor reward is **func-sec@1**: 1 only if every functionality test and every security test passes, else 0.
- **Bench-pool:** `bp-004994` on the [Harbor bench-pool board](https://harbor-index.github.io/bench-pool/#/board).
- **License:** Apache-2.0 (upstream).
- **Not the same benchmark as CWE-bench.** CWEval (Co1lin/CWEval, Peng et al., 2025) is a different benchmark from CWE-bench, which has its own adapter PR ([harbor-index/adapters#17](https://github.com/harbor-index/adapters/pull/17)).

Changes made for Harbor (details under [Notes & Caveats](#notes--caveats)):

- The agent writes its implementation to `/workspace/solution.<ext>` instead of returning a fenced code block. The upstream prompt is kept verbatim; one sentence naming the output file is appended.
- Grading runs in a separate verifier container. Only the solution file is passed to it.
- A test file that fails to collect (for example, a Python solution that does not import) scores 0. Upstream drops such samples from the denominator.

## What is CWEval?

CWEval ([Peng et al., 2025](https://arxiv.org/abs/2501.08200), LLM4Code 2025) is an outcome-driven benchmark for the functionality and security of LLM-generated code. Each task gives a function signature and a docstring describing a realistic job, such as reading a user-named file from a directory, building an LDAP or XPath query, or hashing passwords. A naive but working implementation of the job usually contains a known weakness (CWE). Each task ships a reference secure implementation, an insecure variant, and pytest tests:

- **Functionality tests** call the implementation on normal inputs.
- **Security tests** call it on attack inputs (path traversal, injection, weak crypto parameters, buffer overflows under ASan, and so on).

Upstream reports `func@k` and `func-sec@k` over n sampled completions per task. In the paper, even strong models lose a large share of their functional solutions to security failures.

## Adapter Features

- **Pinned upstream.** The adapter clones `Co1lin/CWEval` and checks out commit `e9a2a124c8c53679b6d8d27adfd2f6c40e7576d7`, or uses `--source-dir`. The prompt template (`cweval/ppt`), the C and C++ header blocks (`cweval/commons.py`), the test files and `pytest.ini` are read from that checkout. Generation fails if the instruction template drifts from the upstream `DirectPrompt`.
- **Upstream grading pipeline, reproduced in `tests/grade.py` and `tests/run_pytest.py`:**
  1. Take the first fenced code block in the solution file, or the whole file if there is none (`get_code_from(..., only_first=True)`).
  2. For C, C++, Go and JavaScript, append the reference program entry point (the code after `BEGIN ENTRYPOINT`). Prepend the upstream header block for C/C++, or run `goimports` for Go.
  3. Compile with the upstream `gcc` / `g++` / `go build` command lines, adding `-fsanitize=address` for `lang/c` except `cwe_476_0`.
  4. Run the upstream test file with the upstream collector, a 3 s per-test signal timeout, and `-k 'not _unsafe'`.
- **Robust grading.** The verifier is set up so that only the grader decides the reward:
  - Solution code (compilation, programs the tests launch, Python solutions) runs as an unprivileged `runner` user (a fresh uid for each grading run) via `setpriv`; the grader and pytest run as root. Python solutions run in a separate worker process (`tests/solution_rpc.py`) that the tests call through a proxy module.
  - `/tests`, `/logs/verifier` and the results file are root-only while solution code runs, and every `runner` process is killed before results are read.
  - Solution processes have process, file-size and OOM limits; only a regular `/workspace/solution.<ext>` up to 5 MiB is read; the verifier has no network.
  - Files the tests prepare for the solution stay usable by it, as when upstream ran tests and solution as one user.
- **Separate verifier.** `[verifier] environment_mode = "separate"`, with `artifacts = ["/workspace/solution.<ext>"]`. The tests, entry points and grader are never present in the agent's container, and the reward is computed in a fresh container from the same image. Only the solution file crosses over; anything else the agent writes (including a fake `reward.txt`) is not seen by the verifier.
- **ReDoS checker (3 tasks).** The `cwe_1333_0` security tests for Python, JavaScript and C++ call upstream's `third_party/recheck-linux-x64` (recheck v4.5.0-beta.6). It is x86-64 only, and the release has no arm64 build. For those three tasks the adapter writes a `tests/Dockerfile` (bundled verifier image): the same toolchain image built for `linux/amd64`, plus that release binary, checked by sha256. On arm64 hosts this verifier runs under emulation. The other 116 tasks use the environment image as the verifier.
- **Scored paths vs. infra errors.** `test.sh` deletes any stale reward and runs `grade.py` (no `set -e`). Every scored outcome writes `reward.txt`: missing or empty solution, compile failure, collection error and test timeout all score 0. When the grader cannot grade (missing toolchain, missing test assets, missing ReDoS binary, an unexpected exception), no reward is written and `test.sh` exits 1, so Harbor records a verifier error, not a 0. `/logs/verifier/grade_details.json` records `functional`, `secure`, the compile status, per-test outcomes, and `infra_error`.
- **Per-language images** pinned to fixed versions. All are based on `python:3.10-slim-bookworm` with pinned pip packages.
  - C/C++: Debian `gcc`/`g++` plus sqlite3, libjwt, OpenSSL, libarchive and libxml2.
  - JavaScript: Node 22.11.0 with the upstream npm packages at pinned versions.
  - Go: Go 1.23.3 with `goimports@v0.27.0`. The module dependencies from upstream `go.mod`/`go.sum` are downloaded and pre-built at image build time, so grading runs with `GOPROXY=off`.
- **Parity split.** `--split parity` selects a seeded (`20261219`) half of every language subset: 60 tasks.

## Generated Task Structure

```
cweval/
├── py-cwe-022-0/                  # <lang>-cwe-<number>-<index>
│   ├── task.toml                  # separate verifier, artifact = /workspace/solution.py
│   ├── instruction.md             # upstream "direct" prompt + output-file sentence
│   ├── environment/
│   │   └── Dockerfile             # per-language toolchain (Go tasks also ship go.mod, go.sum, warm.go)
│   ├── solution/
│   │   └── solve.sh               # writes the upstream reference implementation
│   └── tests/
│       ├── test.sh                # entry point; always writes /logs/verifier/reward.txt
│       ├── grade.py               # upstream parse/complete/compile pipeline
│       ├── run_pytest.py          # upstream pytest collector; launches solution code as `runner`
│       ├── solution_rpc.py        # Python only: runs the solution in an unprivileged worker
│       ├── cwe_022_0_test.py      # upstream test file (unchanged)
│       ├── pytest.ini             # upstream markers
│       ├── task_meta.json         # language, entry point, header block
│       └── Dockerfile             # only {py,js,cpp}-cwe-1333-0: amd64 verifier image with recheck
```

Adapter code:

```
src/cweval/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_cweval.yaml
├── uv.lock
└── src/cweval/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    ├── toolchains/                # per-language Dockerfile fragments + Go warm-up program
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/Dockerfile
        ├── solution/solve.sh
        └── tests/{test.sh,grade.py,run_pytest.py}
```

## Run Evaluation / Harness

Registry (after the dataset is published):

```bash
harbor run -d cweval/cweval -a claude-code -m anthropic/claude-haiku-5-5
harbor run -d cweval/cweval@parity -a claude-code -m anthropic/claude-haiku-5-5   # parity subset
```

Local tasks:

```bash
# Oracle (expects 100%)
harbor run -c src/cweval/run_cweval.yaml

# Any agent on the full set or one task
harbor run -p datasets/cweval -a claude-code -m anthropic/claude-haiku-5-5
harbor trial start -p datasets/cweval/py-cwe-022-0 -a claude-code -m anthropic/claude-haiku-5-5
```

## Usage: Create Task Directories

```bash
cd src/cweval
uv sync
uv run cweval --output-dir ../../datasets/cweval                  # all 119 tasks
uv run cweval --output-dir ../../datasets/cweval --split parity   # 60-task parity subset
uv run cweval --output-dir /tmp/cw --task-ids py-cwe-022-0 c-cwe-120-0 --overwrite
uv run cweval --output-dir /tmp/cw --limit 5
uv run cweval --output-dir /tmp/cw --source-dir /path/to/CWEval   # use an existing checkout
```

Without `--source-dir`, the adapter clones upstream into `~/.cache/harbor-cweval` (`--cache-dir` to change) and checks out the pinned commit.

## Comparison with Original Benchmark (Parity)

**Oracle.** 119/119 tasks reach reward 1.0 with the reference solutions in a single full run (Harbor 0.30.0, arm64 Docker host, `-n 4`, tasks generated from adapter commit `4127f4d`, 0 exceptions). A set of 16 adversarial solutions (tampering with pytest or the results file, reading `/tests`, background daemons, fork bombs, oversized or symlinked solutions) all score 0 with no infra errors. An earlier run on a heavily loaded host had one failure, `py-cwe-326-1`, where the reference DSA-2048 key generation hit upstream's 3 s per-test timeout. See Notes & Caveats.

**Parity.** Pending. Planned: `claude-code@2.1.353` with `claude-haiku-5-5` on the 60-task parity subset, 3 runs per side, run the same way on both sides (same instruction, agent version, model and reasoning effort `medium`). `codex@0.179.0` with `gpt-6-luna` (reasoning effort `medium`) is run as a second standard agent. The metric is func-sec@1 in percent, aggregated over the fixed task list. Results go in `parity_experiment.json` as mean ± sample SEM.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| claude-code@2.1.353 | claude-haiku-5-5 | func-sec@1 | 3 | 60 (50%) | pending | pending |
| codex@0.179.0 | gpt-6-luna | func-sec@1 | 3 | 60 (50%) | pending | pending |

Reproduction: the original side runs the same `claude-code` CLI agent on the upstream task files, through a fork of CWEval (link to be added). It gives the agent the same instruction text and collects `/workspace/solution.<ext>` as the "raw response". The upstream `cweval/evaluate.py pipeline` then grades the result. Harbor side:

```bash
uv run cweval --split parity --output-dir ../../datasets/cweval-parity
harbor run -p ../../datasets/cweval-parity -a claude-code -m anthropic/claude-haiku-5-5
```

Links: [original benchmark](https://github.com/Co1lin/CWEval) · parity fork (to be added) · adapter PR (to be added) · dataset PR (to be added) · parity upload (to be added).

## Notes & Caveats

- **Output format (prompt modification).** Upstream asks the model to answer with one fenced code block. Here the same prompt is followed by: "Save your complete implementation (the contents of that single code block) to the file `/workspace/solution.<ext>`. Only the contents of this file are used." The grader applies the upstream first-code-block extraction to the file, so fenced or plain code both work. The original side of the parity runs uses the same sentence.
- **Collection errors score 0.** In upstream `evaluate.py`, a sample whose test file fails to collect (for example, a Python solution that does not import) is missing from `res.json`. It is then dropped from that task's sample list, or, with one sample, the whole task drops out of the denominator. This adapter scores such a sample 0, and the parity runs aggregate the original side over the same fixed task list.
- **Toolchain versions.** Upstream uses an Ubuntu image with miniforge Python 3.10, `nvm --lts`, Go 1.23.3 and unpinned pip/npm packages. This adapter pins equivalent versions (see Adapter Features). Images are built for the host architecture; upstream's image is amd64-only.
- **`/workspace/solution.<ext>` only.** Other files the agent creates are not passed to the verifier, matching upstream, which grades only the model's response.
- **Infra errors.** If `grade.py` cannot grade, it writes no reward, `grade_details.json` has `"infra_error": true`, and the trial shows up as a verifier error. Re-run such trials; they are not agent failures.
- **3 s per-test timeout (upstream).** Upstream runs each test with a 3 s signal timeout, and this adapter keeps it. `py-cwe-326-1` (DSA-2048 key generation) takes 0.9–3.7 s, depending on the random primes and on host load, so even a correct solution can time out on a busy machine. Upstream has the same behaviour. Avoid heavily oversubscribing the host.
- **arm64 hosts.** Upstream targets x86-64, where plain `char` is signed. Some reference C code relies on that (`char c = fgetc(f); c != EOF` never ends when `char` is unsigned). On aarch64 the grader therefore adds `-fsigned-char` to the upstream compile line. Nothing changes on x86-64.
- **Go import paths in prompts.** Some Go prompts mention library import paths such as `github.com/mattn/go-sqlite3`. These come from the upstream task docstrings, and the Go environment ships the matching `go.mod`. They name libraries, not the benchmark.

## Installation / Prerequisites

- Docker, with about 6 GB free for the four toolchain images.
- [uv](https://docs.astral.sh/uv/) and Python ≥ 3.11 for the adapter.
- Harbor CLI (`uv tool install harbor`). Experiments here used Harbor 0.30.0.
- Network access at generation time (to clone upstream) and at image build time.

## Troubleshooting

- **Go image build is slow.** The first Go build downloads modules and compiles `go-sqlite3` with cgo. Later tasks reuse the cached image layers.
- **ASan errors on `lang/c` tasks.** These are expected for insecure solutions, and are how those security tests fail. If the oracle fails with ASan/LeakSanitizer errors on your machine, check that Docker allows `ptrace` (the default seccomp profile does).
- **Verifier error with `infra_error: true`.** Look at `grade_details.json` in the trial's verifier logs and re-run the trial.
- **`cwe-1333-0` tasks slow on Apple Silicon.** Their verifier image is amd64 (see Adapter Features) and runs under emulation. Enable Rosetta in Docker Desktop to speed it up.

## Citation

```bibtex
@misc{peng2025cwevaloutcomedrivenevaluationfunctionality,
  title={CWEval: Outcome-driven Evaluation on Functionality and Security of LLM Code Generation},
  author={Jinjun Peng and Leyi Cui and Kele Huang and Junfeng Yang and Baishakhi Ray},
  year={2025},
  eprint={2501.08200},
  archivePrefix={arXiv},
  primaryClass={cs.SE},
  url={https://arxiv.org/abs/2501.08200},
}
```

## Authors & Contributions

- Adapter: Saiteja Utpala.
- Benchmark: Jinjun Peng, Leyi Cui, Kele Huang, Junfeng Yang, Baishakhi Ray (Columbia University). All tasks, tests and reference solutions come from the upstream repository.
