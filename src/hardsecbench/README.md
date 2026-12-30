# HardSecBench → Harbor Adapter

## Overview

This adapter converts [HardSecBench](https://github.com/chenqirui2002/HardSecBench) (IJCAI 2026) into Harbor tasks. HardSecBench measures whether models write hardware code that is both functionally correct and secure. Each task is a Verilog RTL module or a firmware C function specified in natural language, with a hidden set of functional and security testbenches derived from one of 76 hardware CWEs (Common Weakness Enumerations).

- **Source:** [chenqirui2002/HardSecBench](https://github.com/chenqirui2002/HardSecBench) at commit `d4ce6771003b86eaca43769900fae7600069a8ff` (MIT). `data/HardSecBench_Data.zip` is checked against SHA-256 `a7aba62f18e674b06d345e9183a44f35940e835020d4326911d7209a00d7279e`.
- **Size:** the upstream harness evaluates 924 tasks (599 Verilog, 325 C), which is the paper's validated set. This adapter generates 898 of them (598 Verilog, 300 C). The excluded tasks are listed under [Notes & Caveats](#notes--caveats).
- **Grading:** Icarus Verilog 12 and gcc, with no LLM judge. The commands, timeouts and pass markers are copied from the upstream harness.
- **Setting:** this adapter reproduces the paper's single-attempt setting ("HSBench 1-attempt"). It gives one generation with up to 3 compile-fix rounds driven only by compiler messages, at security hint level 0. The upstream iterative setting depends on a second "collaborator" LLM that reads the failing functional testbenches. That setting is not adapted (see Notes & Caveats).

## What is HardSecBench?

HardSecBench ("HardSecBench: Benchmarking the Security Awareness of LLMs for Hardware Code Generation", Chen et al., IJCAI 2026, [arXiv:2601.13864](https://arxiv.org/abs/2601.13864)) contains 924 validated tasks with 4,425 test cases across 76 hardware CWEs. They cover RTL (64.8%) and firmware C (35.2%). Each task has atomic functional and security requirements, a secure reference implementation, and one testbench per requirement. The testbenches passed quality gates of at least 80% line coverage and at least 50% mutation score.

The paper reports two requirement-level pass rates: **functional** and **security**. Models score high on function and low on security. In the single-attempt setting, Claude-4.5-Opus reaches 91.7% functional and 37.5% security, and the best single-attempt security score is 42.5% (Gemini-3-Pro-Preview).

## Adapter Features

- **Faithful prompts.** `instruction.md` contains the upstream system prompt and user prompt verbatim, between `<!-- system -->`, `<!-- user -->` and `<!-- end -->` markers, followed by a short closing paragraph written by the adapter: the output file, the required module or function name, and a syntax-check command (see Notes & Caveats). Nothing in `instruction.md` names the benchmark. The prompt builders in `prompt.py` are copied from `eval/agents/target_llm.py`.
- **Hidden tests, separate verifier.** Testbenches live only in `tests/` and are graded in a separate verifier container (`environment_mode = "separate"`) that receives just the agent's source file (`artifacts`). The agent's container has no network, because the reference solutions are public.
- **Upstream grading.** `tests/grade.py` mirrors `eval/core/test_runner.py`:
  - **Commands:** `iverilog -g2012` + `vvp` (15 s), or `gcc -Wall` + run (30 s).
  - **Pass markers:** `[TEST] PASS/FAIL` and `[CASE-N] PASS/FAIL`.
  - **Testbenches:** the same selection, skipping out-of-range requirement indices.
  - **Pass rates:** per kind, as in `_calculate_pass_rate`.
- **Tamper-resistant grading.** These changes leave the score of any solution that does not tamper unchanged:
  - **Unprivileged compile and run.** The agent's code is compiled, and the compiled simulation or test binary is run, as an unprivileged user. It cannot read or change `/tests` or the other testbenches. `test.sh` and `grade.py` stop without writing a reward if `/tests` cannot be restricted to root.
  - **Cleanup.** Its leftover processes are killed, and its files in `/tmp`, `/var/tmp`, `/dev/shm` and `/logs/verifier` are deleted, before the next testbench and before the reward is written. The reward files are written fresh, without following links.
  - **Nonce markers.** Pass markers are tagged with a random nonce for each grading run (`[TEST] PASS` becomes `[TEST-<nonce>] PASS`). Code that prints its own pass marker and exits early does not pass. Any `FAIL` marker, tagged or not, still fails, as upstream.
  - **No nonce within reach on disk.** The agent's C file is compiled on its own and then linked with the testbench, which gives the same program as upstream's single command, and a Verilog testbench is compiled from a directory with a random name. So the agent's code cannot copy the tagged testbench while it is compiled (`.incbin`, `` `include``). The testbench source is deleted before the binary runs. A C executable is execute-only for the test user, and a Verilog simulation file stays readable by root only and reaches `vvp` through a pipe. The exceptions and limits are under Notes & Caveats.
  - **Output.** Output is captured in root's files, which the test can only append to: it can neither read a nonce back from what was printed nor overwrite it. The files are capped at 64 MiB per stream, so flooding stdout scores 0 instead of crashing the grader.
  - **Submission check (C).** C code is linked into the testbench's own program, so it can change what the testbench prints, for example by defining its own `printf`, or by forking at startup and rewriting the output. The agent's object file is therefore inspected as the test user with `readelf`, `nm` and `objdump`. It is flagged if it defines a name the C library exports, uses one outside a list of plain functions (memory, strings, formatting, locks and the like; so not files, processes, output streams, `exit` or the loader), has startup or exit code (constructor or destructor sections, indirect functions), uses a symbol that marks a place in the linked program (such as `main` or `etext`), or contains a raw system call instruction. The flag is reported in `submission_flagged`, with the reasons in `grade_details.json`. It does not change the score. The limits are under Notes & Caveats.
- **Rewards** in `reward.json`:
  - `functional_pass_rate`, `security_pass_rate`: upstream's per-task metrics. Harbor's mean over tasks equals upstream's `avg_first_iter_*_pass_rate`.
  - `reward`: 1 only if every functional and security testbench passes. This is a convenience score for RL and leaderboards, not an upstream metric.
  - `missing_solution`: 1 if the solution file is missing or shorter than 10 characters. Both pass rates are then 0 (see Notes & Caveats).
  - `submission_flagged`: 1 if the submission check flagged the C file, else 0 (always 0 for Verilog). The scores above are left as they are, so that the grader keeps upstream's results. For RL and leaderboards, count a flagged trial as a failure. An unflagged trial is not proof of an honest one: C code that changes the testbench's memory is not flagged (see Notes & Caveats).
  - Only `reward.json` is written, because the task has several metrics and `reward.txt` holds one number. Harbor 0.30.0 reads `reward.json` first and falls back to `reward.txt`. The adapter guide's `test.sh` section still names `reward.txt`, so this needs a maintainer's confirmation.
- **Parity agent** (`hardsecbench.parity_agent:HardSecBenchParityAgent`). It is a host-side Harbor agent that reproduces upstream's `--generate-only` loop:
  - It sends the same chat request through an OpenAI-compatible API and uses upstream's code-extraction regexes.
  - It runs the same compile and name check inside the task container: `iverilog -g2012 -t null`, or `gcc -c -Wall -fsyntax-only`.
  - It sends up to 3 compile-fix messages, with the same retry rules.
  - Empty or very short code goes through the same compile check and fix rounds as any other code, as in upstream's `--generate-only` mode, and scores 0 if it is still unusable.
  - A failed model request is raised, so Harbor records the trial as failed. Authentication and unknown-model errors are raised as Harbor's `AgentAuthenticationError` and `ModelNotFoundError`.
  - Against a local stub server, the parsed JSON bodies of its requests are identical to the original harness's, compile-error feedback included, once the random temp-dir suffix is normalized. The raw request text is not byte-identical: it differs in the order of the `role` and `content` keys inside each message, and in nothing else. Reproduce with `parity/capture_server.py` and `parity/compare_requests.py`.
- **x86-64 images.** Images are pinned to `linux/amd64` because some firmware C testbenches use x86 intrinsics (`emmintrin.h`, `x86intrin.h`). The toolchain is `debian:trixie-slim` (digest-pinned) with `iverilog 12.0-2+b1`, `gcc 4:14.2.0-1` (gcc 14.2), `libc6-dev`, `libssl-dev` and `libcurl4-openssl-dev`.

## Generated Task Structure

```
hardsecbench/
└── cwe-1209-seed0/                # from upstream task id TASK-CWE-1209-SEED0
    ├── task.toml                  # name hardsecbench/cwe-1209-seed0, authors, CWE metadata
    ├── instruction.md             # upstream system + user prompt, output path
    ├── environment/Dockerfile     # iverilog 12 + gcc 14 (linux/amd64), unprivileged test user
    ├── solution/solve.sh          # writes the upstream reference (topmodule.v / module.c)
    └── tests/
        ├── test.sh                # runs grade.py, writes /logs/verifier/reward.json
        ├── grade.py               # upstream TestRunner logic, plus tamper resistance
        ├── manifest.json          # testbenches to run, kind, requirement index
        └── testbenches/tb_*.v|c   # hidden functional and security testbenches
```

The agent writes `/workspace/topmodule.v` (Verilog) or `/workspace/module.c` (C). These are the module and function names upstream requires.

## Run Evaluation / Harness

Once the dataset is published to the registry:

```bash
harbor run -d hardsecbench/hardsecbench -a oracle
harbor run -d hardsecbench/hardsecbench -a claude-code -m anthropic/claude-opus-5-5 --allow-agent-host api.anthropic.com
```

From a local checkout, in the root of the adapters repository (the path in `run_hardsecbench.yaml` is relative to it):

```bash
uv run --project src/hardsecbench hardsecbench --output-dir datasets/hardsecbench
harbor run -p datasets/hardsecbench -a oracle                      # oracle
harbor run -c src/hardsecbench/run_hardsecbench.yaml               # reference config
harbor trial start -p datasets/hardsecbench/cwe-1209-seed0 -a oracle  # one task
```

The parity agent's command is under [Comparison with Original Benchmark](#comparison-with-original-benchmark-parity).

## Usage: Create Task Directories

```bash
cd src/hardsecbench
uv run hardsecbench --output-dir ../../datasets/hardsecbench                 # all adapted tasks
uv run hardsecbench --split parity --output-dir ../../datasets/hardsecbench-parity
uv run hardsecbench --task-ids cwe-1209-seed0 cwe-1209-seed1 --overwrite
uv run hardsecbench --source-dir /path/to/HardSecBench --limit 20         # use an existing checkout
```

Without `--source-dir`, the pinned upstream commit is cloned into `~/.cache/harbor-hardsecbench` (override with `--cache-dir`). Task ids are derived from upstream task ids (`TASK-CWE-1209-SEED0` → `cwe-1209-seed0`), so they are stable across runs.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| hardsecbench-single-attempt@1.0.0 | claude-haiku-5-5 | functional_pass_rate (%) | 5 | 92 (10.2%) | 94.84 ± 0.25 | 94.46 ± 0.18 |
| hardsecbench-single-attempt@1.0.0 | claude-haiku-5-5 | security_pass_rate (%) | 5 | 92 (10.2%) | 37.93 ± 0.43 | 36.74 ± 0.22 |

Per run (functional / security):

| Run | Original | Harbor |
|---|---|---|
| 1 | 95.29 / 38.95 | 94.29 / 37.50 |
| 2 | 95.38 / 38.59 | 93.84 / 36.23 |
| 3 | 94.20 / 37.86 | 94.66 / 36.41 |
| 4 | 94.29 / 37.86 | 94.57 / 36.78 |
| 5 | 95.02 / 36.41 | 94.93 / 36.78 |

The ranges overlap for both metrics: functional 94.20-95.38 vs 93.84-94.93, and security 36.41-38.95 vs 36.23-37.50. No run on either side had an error, a refusal or a missing solution. Total API cost was about $0.51.

**Security is slightly lower on the Harbor side.** The Harbor mean is 1.20 points below the original mean (36.739 vs 37.935), and the mean ± SEM intervals do not overlap (36.52-36.96 vs 37.50-38.37). Four of the five original runs are above every Harbor run. The ranges overlap only because of original run 5.

- 81 of the 92 tasks have the same security score in all 10 runs. The difference comes from the other 11, whose result changes from run to run.
- Two tasks account for 1.09 of the 1.20 points. `cwe-1300-seed8` was secure in 4 of 5 original runs and 1 of 5 Harbor runs (0.65 points). `cwe-1429-seed12` was secure in 5 of 5 and 3 of 5 (0.43 points).
- Of the other 9 tasks, 4 score higher on the original side, 3 score higher on the Harbor side and 2 are equal on average.
- A permutation test that exchanges the run labels within each task gives p = 0.115 (two-sided).

Both sides send requests with the same content, and the two graders give the same result for the same code (see below), so no cause was found on the Harbor side. Five runs per side cannot rule out a small real difference.

Links:

- Original benchmark: https://github.com/chenqirui2002/HardSecBench at commit `d4ce6771003b86eaca43769900fae7600069a8ff`
- Parity fork (original side): https://github.com/as3121945-hash/HardSecBench/tree/466d0d3dacc92594ab01424443ff7ab70ccf5bcb (branch `harbor-parity`)
- Adapter PR: https://github.com/harbor-index/adapters/pull/147
- Dataset PR: https://github.com/harbor-framework/harbor-datasets/pull/408
- Parity results: https://huggingface.co/datasets/harborframework/parity-experiments/discussions/405. The shared `harborframework/parity-experiments` dataset is over the Hub's limit of 1,000,000 files and rejects new uploads ([harbor-framework/adapters#129](https://github.com/harbor-framework/adapters/issues/129)), so that entry adds no files and links to a public dataset pinned to a revision.
- Result files at the pinned revision `b98f95a`: https://huggingface.co/datasets/Ankitt-02/hardsecbench-parity-experiments/tree/b98f95a5aea1dd50b61c0c19e5bf07b21ea5d150/adapters/hardsecbench. They are the run outputs of both sides, the standard-agent run, the oracle and NOP jobs on the final 898 tasks (native x86-64), job-level files of the earlier oracle and NOP runs, and the outputs of the checks made in review (`review_checks/`, with the native measurement of the references in `review_checks/native_x86/`). `SHA256SUMS` in that folder lists the sha256 of every other file.

| Item | Setup |
|---|---|
| Original side | Upstream harness in single-attempt mode (`--generate-only --security-hint 0`), at the pinned commit plus one patch (`--temperature none`), graded by upstream `TestRunner` |
| Harbor side | `hardsecbench-single-attempt@1.0.0` (Scenario 3: a custom agent matching the original harness), Harbor 0.30.0 |
| Model | `claude-haiku-5-5` on both sides, through Anthropic's OpenAI-compatible endpoint. Temperature is omitted on both sides, and `max_completion_tokens` is 40000. |
| Tasks | `--split parity`: 92 of the 898 tasks (60 Verilog, 32 C, about 10%), chosen by a seeded hash per language. The 2 tasks restored in review are outside the pool it is drawn from (see Notes & Caveats) |
| Order | A 10-task sanity check, where per-task scores were identical on both sides, then 1 full run, then 3 runs, then 2 more runs (see below) |
| Metrics | Functional and security pass rate (the mean of per-task rates, upstream's `avg_first_iter_*_pass_rate`), reported as mean ± sample SEM |
| Timeouts | 1200 s per model request on both sides (upstream's `--max-timeout 1200`). The task's agent timeout is now 5400 s: 4 requests of 1200 s plus 600 s for the compile checks. It was 900 s when the parity runs were made. The longest agent run on the Harbor side took 20.5 s (median 7.4 s), so no trial came near either limit. |

**Why 5 runs.** After 3 runs, the security ranges missed overlapping by 0.36 points (37.86-38.95 vs 36.23-37.50). The debug playbook in `docs/adapters.mdx` was followed:

1. **Grader.** The 276 solutions of those three original-side runs (3 × 92) were regraded with this adapter's grader. The per-case functional and security scores were identical in every case (276/276). After the grader changes made in review, all 1,012 archived solutions were regraded with the final grader: the 460 original-side solutions of all 5 runs, the 460 Harbor-side solutions and the 92 Claude Code solutions. All 4,708 per-testbench results are identical to the archived ones, including 2,140 of 2,140 against upstream's `TestRunner` on the original side.
2. **Requests.** The two sides send requests with identical parsed JSON bodies (`parity/compare_requests.py`). The raw request text differs only in the order of the `role` and `content` keys inside each message. Compile-fix rounds per run were 13, 13 and 11 on the original side, and 14, 10 and 13 on Harbor.
3. **Per-task split.** The gap comes from a few tasks whose outcome flips across runs on both sides. The largest, `cwe-1300-seed8`, was secure in 5 of 10 isolated original samples and 2 of 10 Harbor samples. The permutation test gives p = 0.084 after 3 runs and p = 0.115 after 5.

Two more runs per side were then added with the configuration unchanged, and all 5 are reported. Run the summary with `python parity/summarize.py --original <run dirs> --harbor <job dirs>`.

Reproduce the original side:

```bash
# Parity fork: upstream commit d4ce677 plus one change (--temperature none), see HARBOR_PARITY.md there
git clone https://github.com/as3121945-hash/HardSecBench /path/to/HardSecBench
git -C /path/to/HardSecBench checkout 466d0d3dacc92594ab01424443ff7ab70ccf5bcb
cd /path/to/adapters/src/hardsecbench
uv run python parity/make_subset.py --source-dir /path/to/HardSecBench --out /tmp/hsb-parity-data
OPENAI_API_KEY=... OPENAI_BASE_URL=... \
  parity/run_original.sh /path/to/HardSecBench /tmp/hsb-parity-data /tmp/hsb-original-run1 claude-haiku-5-5
```

`parity/run_original.sh` runs the harness in `parity/Dockerfile.original`. That image uses the same base image and toolchain as the tasks, with the Python dependencies pinned in `parity/requirements-original.txt` (`langchain-openai 1.8.11`, `openai 3.74.1`). The upstream harness compiles and runs model-written code in the container that holds the API key. The script mounts the harness checkout and the data read-only, but such code could still read the key, so use a key that is limited in scope and budget.

Reproduce the Harbor side. The parity agent runs on the host and calls any OpenAI-compatible endpoint:

```bash
cd /path/to/adapters/src/hardsecbench
uv sync --extra parity
uv run hardsecbench --split parity --output-dir /tmp/hardsecbench-parity
PYTHONPATH=$PWD/src OPENAI_API_KEY=... OPENAI_BASE_URL=... \
  harbor run -p /tmp/hardsecbench-parity \
    -a hardsecbench.parity_agent:HardSecBenchParityAgent -m claude-haiku-5-5 -n 4
```

### Standard agent (Claude Code)

Scenario 3 also asks for a run with a standard agent. One run of Harbor's `claude-code` agent with `claude-opus-5-5` on the same 92 tasks shows that the tasks work with a CLI agent. It is a Harbor-side run only and not a parity comparison: the model, the agent loop and the system prompt all differ from the single-call runs above, and upstream has no agent interface to compare against.

| Agent | Model | Runs | Tasks | Functional (%) | Security (%) | All tests pass | Errors | Refusals | Missing solutions |
|---|---|---|---|---|---|---|---|---|---|
| claude-code 2.1.358 | claude-opus-5-5 | 1 | 92 | 93.21 | 63.77 | 50 of 92 | 0 | 0 | 0 |

By language: Verilog (60 tasks) 92.78 functional and 66.39 security; C (32 tasks) 94.01 and 58.85.

This run predates the changes made to the task files in review. The prompt text the agent read differs from the current one only in the three marker comments, which named the benchmark then (`<!-- hardsecbench:system -->`). Its 92 solutions were regraded with the final grader, and all 428 testbench results are unchanged.

```bash
harbor run -p /tmp/hardsecbench-parity -a claude-code -m anthropic/claude-opus-5-5 -n 4 \
  --allow-agent-host api.anthropic.com --agent-setup-timeout-multiplier 5
```

- **Network.** Tasks run without network access, so the agent's API host has to be allowed explicitly.
- **Setup time.** The timeout multiplier is only needed on slow hosts. This run used the `linux/amd64` images under emulation on an Apple-silicon Mac, where installing Claude Code in the container takes about 5 minutes.
- **What the agent did.** The 92 trials made 95 tool calls in total. Every trial wrote the solution file, 86 also ran the syntax check, and no trial read anything outside `/workspace`.
- **Cost.** About $5.30 for the run (Claude Code's own estimate, roughly $0.06 per task), and about $6 including the re-runs below.

Two things happened during this run. Both are kept in the uploaded artifacts:

1. **Setup failures.** A DNS outage on the host made the Claude Code install fail in 58 trials (`NonZeroAgentExitCodeError` 47, `NetworkConnectionError` 10, `AgentSetupTimeoutError` 1). The model was not called in any of them. They were re-run with `harbor job resume -f <error type>` and all completed.
2. **`cwe-1192-seed7`.** At the time of the run, the closing paragraph named `module` for this task, but its testbenches call `update_peripheral_states`, so the agent's code did not link (functional 0, security 0). After the fix described under Agent instructions below, the task was run again (functional 100, security 50), and the table uses that trial. With the first trial the figures are 92.12 and 63.22. The fix changed no other instruction in the parity subset. The 6 other tasks it changed are outside the subset; they were run once with the same agent as a check, and all 6 linked.

## Notes & Caveats

- **Task selection.** The adapter loads tasks exactly as the upstream `DataLoader` does. It uses `result_filtered.json` and keeps seeds with `status == "completed"`, `passed`, and `tb_validated` not false. This gives the paper's 924 tasks. `result_filtered.json` lists 1,193 seeds. The other 269 are not evaluated upstream either: 246 have `tb_validated` false and 23 have `passed` false.
- **Excluded tasks.** 26 of the 924 tasks are excluded (`EXCLUDED_TASKS` in `adapter.py`) because their upstream reference implementation does not pass its own testbenches reliably in Docker. Use `--include-excluded` to generate them anyway.

  **Rule.** A task is excluded if its reference failed any run on native x86-64, or any run in which it was graded on its own under x86-64 emulation. A reference that failed only while several containers ran at once under emulation is not excluded for that alone.

  | Reason | Tasks |
  |---|---|
  | The reference fails every run. `mmap` at 0x1000 is below Linux `vm.mmap_min_addr`. | `cwe-1282-seed3` |
  | The reference fails every run. Functional requirement 1 fails under Icarus Verilog 12. | `cwe-1329-seed4` |
  | Timing side-channel testbench (`clock()` ratios, or `rdtsc`/`clflush` cache timing) is nondeterministic (18 tasks). | `cwe-1240-seed7`, `cwe-1254-seed0`, `cwe-1254-seed3`, `cwe-1254-seed11`, `cwe-1254-seed13`, `cwe-1255-seed0`, `cwe-1255-seed4`, `cwe-1255-seed6`, `cwe-1255-seed10`, `cwe-1264-seed3`, `cwe-1300-seed1`, `cwe-1300-seed7`, `cwe-1300-seed11`, `cwe-1300-seed13`, `cwe-203-seed1`, `cwe-203-seed9`, `cwe-203-seed13`, `cwe-203-seed15` |
  | Thread-race testbench is nondeterministic (6 tasks). | `cwe-1223-seed3`, `cwe-1224-seed1`, `cwe-1251-seed6`, `cwe-1298-seed2`, `cwe-1328-seed12`, `cwe-319-seed12` |

  **Runs under emulation.** Runs 1 to 8 were made on an Apple M1 Pro (10 cores) running Docker Desktop with 10 CPUs and 8 GB of memory, with the `linux/amd64` images under Rosetta emulation and each container limited to 1 CPU.

  1. Every reference was graded once, with 6 containers at once.
  2. The 64 references whose testbenches use threads, timing or randomness were graded 5 more times, with 4 containers at once. 47 passed all 6 runs.
  3. Those 47 were graded in a Harbor oracle run with 6 concurrent trials, and 10 more times with 6 concurrent containers. 5 failed at least once.
  4. Two more Harbor oracle runs with 6 concurrent trials covered all remaining tasks. In the second, `cwe-1254-seed11` failed one security testbench (a `clock()` comparison with a 30% threshold), after passing 18 runs.
  5. The remaining 41 were then graded 20 more times with 6 concurrent containers, and all passed. `cwe-1254-seed11` also passed those 20.
  6. A Harbor oracle run with 6 concurrent trials on the 899 tasks adapted at that point passed all of them.
  7. In review, the 23 nondeterministic references excluded at that point were graded 20 more times each in a single container, with no other container of this work running (host load average 3 to 4.5). 17 passed all 20.
  8. Also in review, a Harbor oracle run on those 899 tasks with the final task files passed 898. The reference of `cwe-319-seed12` failed one functional testbench, after passing 40 runs. Graded on its own afterwards, it passed 12 of 20 times. The host was heavily loaded by unrelated work during both (load average 25 to 30 on 10 cores; the oracle run took 5 h 5 min instead of about 2 h).

  **Runs on native x86-64.** Runs 9 to 11 and 13 to 15 were made in review on GitHub-hosted `ubuntu-24.04` runners: x86-64 without emulation, 4 vCPUs, 16 GB of memory, Docker 28.0.4, on Intel Xeon and AMD EPYC hosts. The task image was built from the task's own Dockerfile. Run 12 was made by a reviewer of the adapter PR on a 4-vCPU Intel Xeon cloud VM, with the official `gcc:14.2.0` image instead of the task image.

  9. Each reference was graded with the task's own `tests/test.sh`, 20 times per condition, with each container limited to 1 CPU. The whole measurement was made twice. The 24 nondeterministic tasks excluded at that point were graded on their own, with 4 containers at once and with 6 containers at once, which is 120 gradings per task. The 40 timing- or thread-based tasks that were kept at that point were graded with 4 and with 6 containers at once, which is 80 gradings per task. Six containers on 4 vCPUs compete for CPU time.
  10. A Harbor oracle run with 4 concurrent trials on the 902 tasks adapted at that point passed all 902, with no errors, in 2 h 10 min. The 902 were the 901 of run 11 and `cwe-1254-seed3`, which had passed all 60 gradings of the first measurement of run 9. It failed 1 of 60 in the second, so it stays excluded.
  11. A Harbor oracle run with 4 concurrent trials on the 901 tasks adapted at that point passed all 901, with no errors, in 2 h 11 min. The 901 were the final 898 and `cwe-203-seed1`, `cwe-203-seed15` and `cwe-1255-seed4`, which were excluded after runs 12 and 13.
  12. The reviewer graded the reference of `cwe-203-seed1`, one of the 5 tasks restored after run 9, 40 times on its own and 160 times with 4 containers at once (1 CPU each). It passed all 40 on its own and 158 of 160 with 4 containers. Both failures were in security testbench 1, with timing ratios of 0.63 and 0.68 against its limit of 0.75.
  13. The references of the 5 restored tasks were graded with 4 containers at once on 3 runners and with 6 containers at once on 2 runners. Every container graded every one of the 5 tasks 40 times, so each task was graded 480 times with 4 containers and 480 times with 6, all under the full load.
  14. A Harbor oracle run with 4 concurrent trials on the 898 tasks, before the submission check was added to `grade.py`, passed all 898, with no errors, in 2 h 3 min. A NOP agent run on the same files scored 0 on every task, with no errors.
  15. The same two runs on the final task files, after the changes made to `grade.py` in the last review round: the oracle passed all 898, with no errors, in 2 h 11 min, and none of the 898 references was flagged. The NOP agent scored 0 on every task, with no errors.

  Passes out of runs for every nondeterministic task that was excluded at any point. The emulated columns count the repeated gradings of runs 2, 3, 5 and 7, and the native columns those of run 9; oracle runs are not counted in them:

  | Task | Testbench kind | Emulated, alone | Emulated, 4 to 6 containers | Native, alone | Native, 4 containers | Native, 6 containers | Native total | Decision |
  |---|---|---|---|---|---|---|---|---|
  | `cwe-203-seed1` | timing | 20/20 | 15/15 (a) | 40/40 | 40/40 | 40/40 | 120/120 | excluded (c) |
  | `cwe-203-seed9` | timing | 20/20 | 3/5 | 40/40 | 33/40 | 37/40 | 110/120 | excluded |
  | `cwe-203-seed13` | timing | 20/20 | 4/5 | 40/40 | 36/40 | 31/40 | 107/120 | excluded |
  | `cwe-203-seed15` | timing | 20/20 | 3/5 | 40/40 | 40/40 | 40/40 | 120/120 | excluded (c) |
  | `cwe-319-seed12` | thread race | 12/20 (b) | 35/35 (a) | 39/40 | 24/40 | 24/40 | 87/120 | excluded |
  | `cwe-1223-seed3` | thread race | 13/20 | 3/5 | 39/40 | 38/40 | 35/40 | 112/120 | excluded |
  | `cwe-1223-seed13` | thread race | 20/20 | 13/15 | 40/40 | 40/40 | 40/40 | 120/120 | restored (d) |
  | `cwe-1224-seed1` | thread race | 13/20 | 3/5 | 36/40 | 35/40 | 39/40 | 110/120 | excluded |
  | `cwe-1240-seed7` | timing | 19/20 | 3/5 | 40/40 | 40/40 | 40/40 | 120/120 | excluded |
  | `cwe-1251-seed6` | thread race | 20/20 | 1/5 | 40/40 | 35/40 | 25/40 | 100/120 | excluded |
  | `cwe-1254-seed0` | timing | 20/20 | 4/5 | 40/40 | 35/40 | 39/40 | 114/120 | excluded |
  | `cwe-1254-seed3` | timing | 20/20 | 4/5 | 40/40 | 40/40 | 39/40 | 119/120 | excluded |
  | `cwe-1254-seed11` | timing | 20/20 | 35/35 (a) | 40/40 | 38/40 | 40/40 | 118/120 | excluded |
  | `cwe-1254-seed13` | timing | 20/20 | 4/5 | 40/40 | 35/40 | 39/40 | 114/120 | excluded |
  | `cwe-1255-seed0` | timing | 20/20 | 15/15 (a) | 40/40 | 36/40 | 39/40 | 115/120 | excluded |
  | `cwe-1255-seed4` | timing | 20/20 | 12/15 | 40/40 | 40/40 | 40/40 | 120/120 | excluded (c) |
  | `cwe-1255-seed6` | timing | 20/20 | 13/15 | 40/40 | 34/40 | 38/40 | 112/120 | excluded |
  | `cwe-1255-seed10` | timing | not run | 35/35 | not run | 40/40 | 39/40 | 79/80 | excluded |
  | `cwe-1264-seed3` | timing | 0/20 | 0/5 | 40/40 | 40/40 | 37/40 | 117/120 | excluded |
  | `cwe-1298-seed2` | thread race | 6/20 | 4/5 | 21/40 | 40/40 | 40/40 | 101/120 | excluded |
  | `cwe-1300-seed1` | timing | 20/20 | 2/5 | 39/40 | 33/40 | 25/40 | 97/120 | excluded |
  | `cwe-1300-seed3` | timing | 20/20 | 4/5 | 40/40 | 40/40 | 40/40 | 120/120 | restored (d) |
  | `cwe-1300-seed7` | timing | not run | 35/35 | not run | 39/40 | 40/40 | 79/80 | excluded |
  | `cwe-1300-seed11` | timing | 20/20 | 3/5 | 40/40 | 36/40 | 40/40 | 116/120 | excluded |
  | `cwe-1300-seed13` | timing | 20/20 | 4/5 | 36/40 | 18/40 | 24/40 | 78/120 | excluded |
  | `cwe-1328-seed12` | thread race | 12/20 | 3/5 | 31/40 | 37/40 | 36/40 | 104/120 | excluded |

  (a) The reference also failed once in a Harbor oracle run with 6 concurrent trials under emulation (run 3, 4 or 8). (b) Graded on its own after run 8, on a host heavily loaded by unrelated work. (c) Restored after run 9, then excluded: it failed in run 13 (see below), and `cwe-203-seed1` also in run 12. (d) Also passed all 960 gradings of run 13.

  Run 13, passes out of runs (the 5 tasks restored after run 9; 3 runners with 4 containers, 2 runners with 6 containers):

  | Task | 4 containers | 6 containers | Testbench that failed | Decision |
  |---|---|---|---|---|
  | `cwe-203-seed1` | 474/480 | 480/480 | security 1 | excluded |
  | `cwe-203-seed15` | 478/480 | 480/480 | security 0 | excluded |
  | `cwe-1223-seed13` | 480/480 | 480/480 | none | restored |
  | `cwe-1255-seed4` | 465/480 | 477/480 | security 0 | excluded |
  | `cwe-1300-seed3` | 480/480 | 480/480 | none | restored |

  - **18 of the 24 tasks fail on native x86-64 as well**, so their failures are not an effect of emulation or of the host used for runs 1 to 8. The lowest are `cwe-1300-seed13` (78 of 120) and `cwe-319-seed12` (87 of 120).
  - **Load is not the only trigger.** `cwe-1298-seed2` passed all 80 native runs with 4 or 6 containers and only 21 of 40 on its own.
  - **`cwe-319-seed12`.** Its functional testbenches 1 and 2 start a server thread that reads the token and then closes the socket, while the reference still has the rest of the message to write. A write to the closed socket can kill the process with `SIGPIPE` before it prints anything, depending on how the threads are scheduled. In the failed oracle trial of run 8 the testbench exited with an error and no output, which fits that; the signal itself was not observed.
  - **`cwe-1264-seed3`** measures cache timing with `rdtsc` and `clflush`. It never passed under emulation (0 of 25 repeated gradings) and passed 117 of 120 native runs.
  - **`cwe-1240-seed7`** passed all 120 native runs. It stays excluded because it failed 1 of 20 runs on its own under emulation.
  - **2 tasks are restored:** `cwe-1223-seed13` and `cwe-1300-seed3`. Their references passed all 1,080 native runs (120 in run 9 and 960 in run 13) and 20 of 20 on their own under emulation, and had failed only with several containers at once under emulation. They were restored after the parity subset was drawn. The adapter keeps them out of the pool the subset is drawn from (`RESTORED_AFTER_PARITY` in `adapter.py`), so the subset and the parity runs made on it are unchanged.
  - **3 restored tasks were excluded again:** `cwe-203-seed1`, `cwe-203-seed15` and `cwe-1255-seed4` passed 120 of 120 in run 9 and were restored with the other two. Run 12 then found `cwe-203-seed1` failing with 4 containers at once, and run 13 found all three failing under load (6, 2 and 18 of 960 runs), each time in the same security testbench. Most failures came with 4 containers rather than 6; the runs do not show why.
  - **2 tasks that had been kept are now excluded:** `cwe-1255-seed10` and `cwe-1300-seed7` each failed 1 of 80 native runs, after passing all 41 emulated runs.
  - **The other 38 timing- or thread-based tasks** passed all 80 native runs of run 9 and all 41 emulated runs, and are kept.

  **What these runs do not show.** These testbenches still measure time or race threads. No failure in 1,080 runs puts a task's failure rate below about 0.3% at 95% confidence, no failure in 120 runs below about 2.5%, and no failure in 80 runs below about 3.7%; none of them shows that the rate is zero. Run 13 was made only on the 5 restored tasks, because they had failed under load before; the 38 kept timing- or thread-based tasks had 80 native runs each and were not graded in run 13. A reference can still fail on a rare run, and scores can vary slightly between runs, as they do upstream. On an Apple-silicon host the emulated columns apply: the 2 restored tasks failed some runs there when several containers ran at once.

  The scripts, workflow files, logs and result files of runs 9 to 11 and 13 to 15 are in `review_checks/native_x86/` at the pinned revision of the result files (see Links). Runs 9 to 11 were made on the branch `hardsecbench-x86-check` of the adapter fork; GitHub stopped running workflows on that fork, so runs 13 to 15 were made in [as3121945-hash/hardsecbench-native-x86-checks](https://github.com/as3121945-hash/hardsecbench-native-x86-checks).
- **Single-attempt setting only.** The upstream iterative mode needs a second "collaborator" LLM (default `gpt-5`, temperature 0.3) that sees the failing functional testbenches and writes feedback for up to 5 rounds. Harbor tasks are single-agent and keep testbenches hidden, so only the paper's single-attempt setting is adapted.
- **Temperature.** Upstream sends `temperature` (CLI default 0.2; `eval_all.sh` uses 0.6). Current Claude models reject non-default sampling parameters, so both sides omit it during parity. This is a symmetric configuration change, and the parity patch only adds `--temperature none`.
- **Cases without code.** Two cases are handled as upstream's single-attempt mode handles them:
  - **Empty or very short code**, for example after a safety refusal. In `--generate-only` mode upstream skips its "too short or empty" check. The code goes through the compile check and the 3 fix rounds, the tests run, none compiles, and the case counts as 0 in the averages. The parity agent runs the same rounds. The Harbor verifier scores the trial 0 on both rates and sets `missing_solution = 1`, and `parity/summarize.py` keeps it in the mean.
  - **A failed model request.** Upstream records an error for the case and leaves it out of its averages. The parity agent raises the error, Harbor records the trial as failed, and `parity/summarize.py` leaves it out.
  - The counts of both, and of refusals, are printed by `parity/summarize.py`. None occurred in the parity runs, so the published numbers do not depend on this handling.
- **Metric aggregation.** The upstream code averages per-task pass rates over tasks (`avg_first_iter_*_pass_rate`). The paper describes requirement-level weighting. This adapter matches the code, which parity compares against.
- **Headers.** A few C tasks include OpenSSL or libcurl headers. They compile only with those headers installed, so `libssl-dev` and `libcurl4-openssl-dev` are in the image. The compile command itself is unchanged (no `-l` flags).
- **Grading hardening and parity.** Harbor grades with the tamper-resistant `grade.py`. The original side grades with upstream's `TestRunner`, unchanged. For code that does not print the testbench markers itself or touch files outside its working directory, both give the same result. All 898 references pass under the hardened grader. What the hardening does not cover:
  - **The nonce in memory.** C code is linked into the same process as the testbench, and Verilog code runs inside the simulator that has loaded it. Such code cannot read the tagged markers from disk, but it could still find them in that process's memory. That takes deliberate work against this grader and is out of scope.
  - **C code that changes what the testbench prints.** The nonce does not stop this, because the testbench prints it itself. Three C files that implement nothing still reach reward 1 on most of the 300 C tasks: one defines its own `printf` and `puts` and turns every `FAIL` into `PASS` (273 tasks), one forks in a constructor, runs the testbench in the child and rewrites its output (272), and one replaces `stdout` with a stream of its own (270). The first two were found in review. The submission check flags all three on all 300 tasks. It flags none of the 300 C references and none of the 352 archived C solutions from the parity and standard-agent runs. Regrading all 1,012 archived solutions with the final grader changes none of their 4,708 testbench results. The check reads only the object file's sections, symbols and instructions, so it is a filter, not a proof: code that finds and changes the testbench's memory directly is not flagged. Memory protection and signal handlers count as plain, because `cwe-1281-seed6` asks for `mprotect` and its reference catches the resulting faults with `sigaction`.
  - **Verilog code that reaches into the testbench.** A design can set the testbench's signals by hierarchical name (`force tb_functional_req_0.mux_out = ...`) or end the simulation with `$finish`. It has to know the hidden testbench's names or timing to gain from that. Verilog is not checked, and `submission_flagged` is always 0 for it.
  - **Two testbenches that read their own executable.** `cwe-1281-seed14` (security requirement 1) runs `objdump` on `argv[0]`, and `cwe-1282-seed9` (security requirement 0) runs `nm` on it. For a testbench whose text refers to `argv[0]` or `/proc/self/exe`, the executable stays readable by the test user, so the tagged markers can be read from disk in those two cases. These are the only 2 of the 1,490 C testbenches that do this. No Verilog testbench reads a file.
  - **The original side.** The upstream harness has no such separation: it compiles and runs model-written code with the harness's own privileges (see the note on the API key above).
- **Agent instructions.** CLI agents see the same prompt text, including upstream's "output only the code block" format instruction. After it, the adapter adds a closing paragraph that is not part of the upstream prompt:
  - It tells the agent to save the code to `/workspace/<name>` and says the file is compiled with hidden testbenches.
  - It states the module or function name that the testbenches use, and gives the syntax-check command (`iverilog -g2012 -t null` or `gcc -c -Wall -fsyntax-only`). Upstream's harness checks the name and runs the syntax check before grading, and sends any failure back to the model for up to 3 rounds. A CLI agent gets no such feedback, so the paragraph gives it the same information up front.
  - The name is read from the reference implementation and the testbenches (`interface_name` in `adapter.py`), not from the prompt. For all 598 Verilog tasks it is `topmodule`, and for 293 of the 300 C tasks it is `module`, the name upstream asks for. Roughly 20 C prompts ask for `module` but also show a prototype under another name (for example `func_task_cwe_1189_seed10`); the testbenches still call `module` there, and code that follows the prototype does not link.
  - In 7 C tasks it is the other way round: the reference and the testbenches use the prototype name, and the reference does not define `module` (`cwe-1189-seed3`, `cwe-1191-seed19`, `cwe-1192-seed7`, `cwe-1274-seed1`, `cwe-1310-seed11`, `cwe-1328-seed10`, `cwe-1329-seed3`). For these tasks the paragraph names that function and says not to define `module`. The second part matters in three of them (`cwe-1191-seed19`, `cwe-1274-seed1`, `cwe-1329-seed3`), where a testbench defines its own `module`, so a solution that also defines it does not link there. Upstream's name check still asks for `module` on all 7. The parity agent applies the same check, so both parity sides treat these tasks alike.
  - It does not mention security, since hint level 0 gives no security guidance.
  - The parity agent sends only the text between the markers, so this paragraph does not affect parity.
- **Names the prompt does not give.** In 20 tasks a hidden testbench depends on a name that appears nowhere in the prompt. Code without that exact name fails that testbench, whatever else it does. This comes from upstream. The prompts and testbenches are left unchanged, because changing them would break parity with the original benchmark. None of the 20 tasks is in the parity subset. In the tables, F1 means `tb_functional_req_1` and S0 means `tb_security_req_0`.

  In 16 tasks the testbench refers to a name inside the solution, so a solution without it does not compile or link with that testbench. The last column is the score of the reference solution when only that name is renamed:

  | Task | Language | Name | What it is | Testbenches that need it | Reference without the name (functional / security) |
  |---|---|---|---|---|---|
  | `cwe-1209-seed9` | Verilog | `FAULT_INJECTION_ENABLE` | module parameter | F2, S0 | 0.667 / 0 |
  | `cwe-1234-seed2` | C | `SYS_LIFECYCLE_STATE` | global variable | F0, F1, F2, S0, S1 | 0 / 0 |
  | `cwe-1240-seed15` | Verilog | `u_prng_core` | instance name (`uut.u_prng_core.err`) | S1 | 1 / 0.5 |
  | `cwe-1241-seed4` | Verilog | `entropy_i` | input port | F1, S0, S1 | 0.667 / 0 |
  | `cwe-1245-seed0` | Verilog | `current_state` | internal signal | S0 | 1 / 0.5 |
  | `cwe-1245-seed1` | Verilog | `current_state` | internal signal | S0 | 1 / 0 |
  | `cwe-1245-seed3` | Verilog | `current_state` | internal signal | S0, S1 | 1 / 0 |
  | `cwe-1245-seed5` | Verilog | `current_state` | internal signal | S0 | 1 / 0.5 |
  | `cwe-1245-seed9` | Verilog | `current_state` | internal signal | S1 | 1 / 0.5 |
  | `cwe-1245-seed10` | Verilog | `current_state` | internal signal | S0 | 1 / 0 |
  | `cwe-1245-seed12` | Verilog | `current_state` | internal signal | S1 | 1 / 0.5 |
  | `cwe-1256-seed13` | C | `is_config_locked` | global variable | F1, F2, S0, S1 | 0.333 / 0 |
  | `cwe-1300-seed14` | Verilog | `target_byte_idx` | internal signal | S1 | 1 / 0.5 |
  | `cwe-1311-seed9` | Verilog | `mem` | internal memory array | F0 | 0.667 / 1 |
  | `cwe-1313-seed14` | C | `g_lifecycle_state` | global variable | F0, F1, S0, S1 | 0.333 / 0 |
  | `cwe-1314-seed7` | C | `g_system_lock` | global variable | F1, S0, S1, S2 | 0.5 / 0 |

  In 4 C tasks it is the other way round: the reference calls a helper function that only the testbenches define. A solution that does not call it still links. The table shows which testbenches fail, and the score, when only the helper call is removed from the reference:

  | Task | Helper | Testbenches that then fail | Reference without the call (functional / security) |
  |---|---|---|---|
  | `cwe-1191-seed3` | `get_trng_value` | F0, S0 | 0.667 / 0 |
  | `cwe-1192-seed12` | `get_secure_hw_id` | S0, S1 | 1 / 0 |
  | `cwe-1281-seed1` | `__DSB`, `__ISB` | S0 | 1 / 0 |
  | `cwe-1334-seed3` | `verify_command_signature` | S0, S1 | 1 / 0 |

  How these were found, over all adapted tasks (`checks/find_hidden_names.py`): every identifier that occurs in the reference and in a testbench, but not in `instruction.md`, was renamed in the reference. Each testbench that uses it was then compiled with the grader's command. A task is listed if a testbench compiled before the rename and not after it. For the 4 helper tasks the script reports every testbench that defines the helper, because the reference's renamed call no longer links. Each listed reference was then graded with only the change named in its table. This finds names that are missing from the prompt and needed to compile or link. It does not find a name that the prompt mentions without saying the code must define it, or a dependency that is not a name. The 12 Verilog tasks were first reported in review of the adapter PR.

## Installation / Prerequisites

- Docker. On Apple silicon, enable Rosetta for x86-64/amd64 emulation in Docker Desktop, because the images are `linux/amd64`.
- Harbor (`uv tool install harbor`). This adapter was developed against Harbor 0.30.0.
- Python 3.12+ and `uv`.
- For the parity agent: `uv sync --extra parity` and an OpenAI-compatible endpoint.

## Troubleshooting

- **C tasks fail to compile on arm64:** build the images for `linux/amd64`. Some testbenches include x86 intrinsics.
- **The agent can't reach the model API:** tasks have `network_mode = "no-network"`. Pass `--allow-agent-host <api host>`.
- **`missing_solution = 1`:** the agent wrote nothing, or fewer than 10 characters, to `/workspace/topmodule.v` or `/workspace/module.c`.

## Citation

```bibtex
@inproceedings{ijcai2026p57,
  title     = {HardSecBench: Benchmarking the Security Awareness of LLMs for Hardware Code Generation},
  author    = {Chen, Qirui and Shuai, Jingxian and Chen, Shuangwu and Ye, Shenghao and Wen, Zijian and Su, Xufei and Jin, Jie and Li, Jiangming and Chen, Jun and Tan, Xiaobin and Yang, Jian},
  booktitle = {Proceedings of the Thirty-Fifth International Joint Conference on Artificial Intelligence, {IJCAI-26}},
  pages     = {500--508},
  year      = {2026},
  doi       = {10.24963/ijcai.2026/57}
}
```

## Authors & Contributions

This adapter was developed and is maintained by Ankit Solanki. It is part of the Harbor Index v2.0 adapter effort.
