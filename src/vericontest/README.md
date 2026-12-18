# VeriContest → Harbor Adapter

## Overview

This adapter converts the **ProofGen** task of [VeriContest](https://github.com/HIPREL-Group/VeriContest) into Harbor tasks. Each task gives the agent a Verus program (Rust code plus a formal specification) and asks it to add the proofs that make the program verify, without changing the code or the specification.

- **Tasks:** 1,006, one per VeriContest problem (722 LeetCode, 284 Codeforces). This is every problem of release v2026.10.1; none is excluded.
- **Parity subset:** the 300 problems of [VeriContest Lite](https://github.com/HIPREL-Group/VeriContest/blob/main/leaderboard/LITE.md) (215 LeetCode, 85 Codeforces), the benchmark's own fixed subset, generated with `--split parity`.
- **Language and tools:** Rust with [Verus](https://github.com/verus-lang/verus) 0.2026.04.10.01bf489 (the build bundled with the benchmark) and Rust 1.94.0. Grading runs on CPU only and is deterministic.
- **Source:** VeriContest commit [`d1a02da7`](https://github.com/HIPREL-Group/VeriContest/tree/d1a02da772a4a74d51c15abe186b6a05c301ef37). Its ProofGen inputs (`code_spec.rs`) and reference proofs (`verified.rs`) are byte-identical to release v2026.10.1; the commit only moved them into `benchmarks/verus/`. Code is Apache-2.0 and data CC-BY-4.0.
- **Scope:** ProofGen only. VeriContest's other tasks (SpecGen, CodeGen, End2End) are not adapted; they need the 49 GiB test-case dataset and, for SpecGen, human review.
- **Main adaptation:** the original harness sends one prompt to a model and takes the first code block of its reply. Here the instruction gives the same program, the agent writes its answer to `/workspace/solution.rs`, and `verus` is available in the environment. Grading is unchanged and runs in a separate container (see [Notes & Caveats](#notes--caveats)).

## What is VeriContest?

VeriContest ([paper](https://arxiv.org/abs/2605.08553), NeurIPS 2026 Evaluations & Datasets Track; [leaderboard](https://hiprel-group.github.io/VeriContest/)) is a competitive-programming benchmark for verifiable code generation in Rust. Each of its 1,006 problems pairs a natural-language description with an expert-validated Verus specification, judge-accepted Rust code, a Verus-checked proof, and positive and negative test cases. It evaluates four tasks: SpecGen, CodeGen, ProofGen, and End2End.

In **ProofGen**, the model receives the specification and the executable code (`code_spec.rs`) and must produce the proofs. An answer passes when `lynette compare -t` confirms that its executable code and specification match `code_spec.rs`, and `verus --no-cheating --rlimit 100000` verifies it within 600 seconds. The metric is pass@1, the share of problems that pass. The best published ProofGen result is 13.82% (GPT-5.5) on the full benchmark.

## Adapter Features

- **Upstream grading code, unchanged.** The verifier imports VeriContest's own evaluator (`benchmarks/verus/evaluation/vceval`) and runs the same two checks as `score.py` for ProofGen, `checks.preserved` (lynette, built from the pinned upstream revision with the benchmark's patch) followed by `checks.verify` (Verus with the pinned flags and limits).
- **Separate verifier.** Grading runs in its own container (`[verifier] environment_mode = "separate"`), built from `tests/Dockerfile` like the upstream evaluation image: Ubuntu 22.04, Rust 1.94.0, the pinned Verus toolchain, VeriContest's evaluator, and lynette built by its `setup_tools.sh`. The only thing passed from the agent's container is `/workspace/solution.rs` (`artifacts` in `task.toml`), so nothing the agent does to its own container (files on `PATH`, a replaced `python3`, `verus` or lynette) affects grading. The verifier container has no network, as upstream scores answers with `--network none`.
- **Agent environment.** `environment/Dockerfile` has Ubuntu 22.04, Rust 1.94.0 and the pinned Verus toolchain at `/opt/verus`, and nothing else from the benchmark: no evaluator, no problem folders, no reference proofs.
- **No route to the reference proofs.** The reference proofs are public on GitHub, so while the agent runs, its network is limited to model APIs (`[agent] network_mode = "allowlist"`: `api.anthropic.com`, `api.openai.com`, `api.deepseek.com`, plus the inference host Harbor adds for the agent's model). Agent installation, which happens before that phase, keeps network access.
- **One image per role for all tasks.** Every task has the same `environment/` and `tests/` folders: the program to verify is in `instruction.md`, and the verifier selects the problem through `VERICONTEST_PROBLEM_ID` in `[verifier.env]`. The verifier image holds the `code_spec.rs` of all 1,006 problems (no other problem files) from the pinned commit. Docker and providers such as Daytona therefore build one agent image and one verifier image for the whole dataset.
- **Oracle.** `solve.sh` copies the benchmark's reference proof (`verified.rs`).
- **Splits.** `--split full` (default), `lite` / `parity` (VeriContest Lite), `leetcode`, `codeforces`.
- **Stable task names.** `hiprel-group/vericontest-proofgen-<problem>`, from the upstream folder name lowercased (for example `cf1036D` becomes `vericontest-proofgen-cf1036d`).
- **Metadata.** `difficulty` comes from the upstream `tags` file: the LeetCode label, or for Codeforces the rating (≤ 1200 easy, ≤ 1900 medium, above that hard). The label or rating is also kept as a tag.

## Generated Task Structure

```
datasets/vericontest/
├── vericontest-proofgen-lc1/
│   ├── task.toml                 # Task configuration, metadata, separate verifier, network policy
│   ├── instruction.md            # ProofGen instructions and the program to verify
│   ├── environment/
│   │   └── Dockerfile            # Agent image: Ubuntu 22.04 + Rust 1.94.0 + Verus (same for every task)
│   ├── solution/
│   │   ├── solve.sh              # Oracle: copies verified.rs to /workspace/solution.rs
│   │   └── verified.rs           # Reference proof
│   └── tests/
│       ├── Dockerfile            # Verifier image: Verus + upstream evaluator + lynette (same for every task)
│       ├── test.sh               # Runs score_proofgen.py, writes /logs/verifier/reward.txt
│       └── score_proofgen.py     # Upstream ProofGen checks (vceval.checks)
├── vericontest-proofgen-cf1036d/
│   └── ...
└── ...
```

Adapter code:

```
src/vericontest/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_vericontest.yaml
└── src/vericontest/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    ├── parity_agent.py           # Single-shot parity agent (upstream's ProofGen request)
    ├── prompts/
    │   └── spec_code2proof.md    # Upstream ProofGen prompt, vendored verbatim (SHA-256 checked)
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/
        │   └── Dockerfile
        ├── solution/
        │   └── solve.sh
        └── tests/
            ├── Dockerfile
            ├── score_proofgen.py
            └── test.sh
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset is published:

```bash
# Oracle (reference proofs)
harbor run -d hiprel-group/vericontest

# A specific agent and model
harbor run -d hiprel-group/vericontest -a <agent_name> -m "<model_name>"

# The 300-task parity subset (VeriContest Lite)
harbor run -d hiprel-group/vericontest@parity -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

From the adapters repository root, after generating the tasks into `datasets/vericontest` (see [Usage](#usage-create-task-directories)):

```bash
# Oracle by default; edit the agents block in the config to switch agents
harbor run -c src/vericontest/run_vericontest.yaml

# Or run directly against the local dataset path
harbor run -p datasets/vericontest -a <agent_name> -m "<model_name>"

# Resume a previously started job
harbor job resume -p /path/to/jobs/directory
```

Results are saved in `jobs/` by default.

### Running Individual Trial

```bash
# One task with the oracle
harbor trial start -p datasets/vericontest/vericontest-proofgen-lc1

# One task with a specific agent and model
harbor trial start -p datasets/vericontest/vericontest-proofgen-lc1 -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

```bash
cd src/vericontest
uv sync

# All 1,006 tasks (clones VeriContest at the pinned commit into a temporary directory)
uv run vericontest --output-dir ../../datasets/vericontest

# The 300-task parity subset
uv run vericontest --split parity --output-dir ../../datasets/vericontest-parity

# From an existing checkout (must be at the pinned commit)
uv run vericontest --source /path/to/VeriContest --output-dir ../../datasets/vericontest
```

Flags:

- `--output-dir`: where to write tasks (default: `datasets/vericontest` at the repository root)
- `--limit N`: only the first N tasks of the split
- `--overwrite`: replace existing task directories
- `--task-ids`: only these tasks; accepts upstream ids (`leetcode/lc1`), folder names (`lc1`, `cf1036D`) or Harbor task names (`vericontest-proofgen-lc1`)
- `--split`: `full` (default), `lite`, `parity`, `leetcode`, `codeforces`
- `--source`: an existing VeriContest checkout instead of a fresh clone
- `--upstream-commit`, `--allow-other-commit`: pin a different VeriContest commit (both generated Dockerfiles follow it)

## Comparison with Original Benchmark (Parity)

**Oracle:** all 1,006 reference proofs pass the task verifier. Each task's `tests/test.sh` was run on its `solution/verified.rs` inside the task environment (an Apptainer image built with the same steps as the Dockerfile), giving reward 1 on 1,006 of 1,006 tasks. A full oracle run through Harbor 0.28.0 (singularity environment on an HPC node without Docker) gave 1,000 of 1,006. Five of the six failures were container start-up errors of that local setup (two concurrent containers on the same port). The sixth, lc667, exceeded the 8 GB memory limit the tasks had at the time; it now requests 16 GB. A full Harbor oracle run with Docker or Daytona is pending.

**Parity:** pending. The plan below is a proposal to be agreed with the Harbor team before any run, as the adapter guide requires.

- **Harbor-side agent:** `vericontest-single-shot` ([`parity_agent.py`](src/vericontest/parity_agent.py)), a custom agent that mirrors upstream's Model track (Scenario 2/3 of the adapter guide). It rebuilds upstream's exact ProofGen prompt from the task (the vendored `spec_code2proof.md`, SHA-256 checked, with the task's `code_spec.rs` substituted verbatim; for all 1,006 tasks the result is byte-identical to upstream's `build_prompt()`), sends one OpenAI-compatible Chat Completions request with upstream's parameters, retries transport errors up to 8 times without ever resampling a returned response, applies upstream's `extract_program(..., "first")`, and writes the result to `/workspace/solution.rs`. It logs the prompt's SHA-256 next to the request and raw response, for comparison with upstream's `prompt_sha256`.
- **Original side:** rerun at commit `d1a02da7` (not the published 16/300), with the same endpoint, the same dated model ID, `--max-output-tokens 16384`, `--temperature 0` and thinking disabled through `--extra-body`.
- **Runs:** a 10-task check on both sides first, then at least 2 runs per side (3 preferred) on VeriContest Lite (300 tasks). Container start-up failures are rerun and reported separately, not scored 0.
- **Standard agent:** one additional run with a CLI agent (codex or claude-code) on Lite, to show the tasks work with agents that can use `verus`.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| TBD | TBD | pass@1 | TBD | 300 of 1,006 (29.8%) | TBD | TBD |

Reproduction (to be completed with the parity runs):

- Original side: VeriContest at commit `d1a02da7`, `benchmarks/verus/evaluation/generate.py --task ProofGen --input-mode code_spec --split lite`, then `score.py` with the same arguments.
- Harbor side:
  ```bash
  cd src/vericontest && uv run vericontest --split parity --output-dir ../../datasets/vericontest-parity
  cd ../.. && PYTHONPATH=src/vericontest/src harbor run -p datasets/vericontest-parity \
      --agent-import-path vericontest.parity_agent:VeriContestSingleShotAgent \
      -m deepseek/<exact-model-id> \
      --ak api_base_url=https://api.deepseek.com --ak api_key_env=DEEPSEEK_API_KEY \
      --ak max_output_tokens=16384 --ak temperature=0 \
      --ak 'extra_body={"thinking": {"type": "disabled"}}'
  ```
- Metric: pass@1, the share of tasks with reward 1. A task scores 1 when lynette confirms the code and specification are unchanged and Verus verifies the program.

## Notes & Caveats

- **Prompt adaptation.** The instruction keeps the upstream ProofGen prompt (`spec_code2proof.md`): the same task statement, the same requirement ("Preserve the original executable Rust code and specification."), and the same worked example. It adds no rules of its own about which proof constructs are allowed. Two things differ. The output form: the answer is the content of `/workspace/solution.rs` rather than the first fenced code block of a reply. And a short "How your answer is checked" section states the two checks and the Verus command (`verus --no-cheating --rlimit 100000`), since `verus` is installed and an agent can check its work. The original harness is single-shot with no feedback. A single-shot parity agent would send upstream's prompt unchanged.
- **Grading is not reimplemented.** `tests/score_proofgen.py` calls `vceval.checks.preserved` and `vceval.checks.verify` from the pinned commit, as `vceval/score.py` does for ProofGen. The one difference is extraction: upstream takes the first fenced block of a model's reply; here the file is used whole.
- **Isolation.** The agent and the verifier run in different containers. Only `/workspace/solution.rs` crosses over; Harbor copies it as a regular file (symlinks and special files are dropped). Upstream likewise scores untrusted answers in a separate container with no network. A missing answer file scores 0; a verifier that cannot run (lynette or Verus missing, or the original program not found) writes no reward, so the trial is reported as an error instead of a 0, as upstream's `score.py` refuses to score without lynette.
- **Network.** During the agent phase only model APIs are reachable (see Adapter Features). To use another provider, pass `--allow-agent-host <host>` to `harbor run`. Environments must support per-phase network policies; Docker (with egress control) and Daytona do, and Harbor stops with an error on environments that cannot enforce the policy.
- **Image build.** The first build of each image installs Rust and checks out Verus from the pinned commit; the verifier image also compiles lynette from source. Builds take several minutes and need network access to GitHub and crates.io. `build_timeout_sec` is 1800 for both.
- **Timeouts and resources.** Verifier 900 s (upstream limits: lynette 30 s, Verus 600 s). Agent 3600 s. 2 CPUs per task. Memory is 8 GB per task, except 16 GB for `vericontest-proofgen-lc667`. Upstream sets no memory limit, so the limits were chosen from measurements: verifying each reference proof (24 verifications in parallel on a 64-core node) took a median of 3.5 s and 0.28 GB. The slowest were lc667 (279 s) and lc523 (252 s), both well under the 600 s Verus limit. Peak memory (total PSS of the container's processes) was at most 1.2 GB for every problem except lc667, which reached 9.1 GB. lc667 is not in the Lite parity subset.
- **Difficulty field.** VeriContest does not rate proof difficulty. `difficulty` reflects the source problem's difficulty, as described under Adapter Features.

## Installation / Prerequisites

- [Harbor](https://github.com/harbor-framework/harbor) (`uv tool install harbor`)
- Docker (or another Harbor environment such as Daytona)
- Python 3.12+ and [uv](https://docs.astral.sh/uv/) for task generation; the adapter has no third-party dependencies:
  ```bash
  cd src/vericontest
  uv sync
  ```
- git and network access to GitHub (task generation clones VeriContest; the image build clones it and the lynette source)
- API keys for the agent's model, exported as environment variables

## Troubleshooting

- **Image build fails while building lynette:** the build needs network access to GitHub and crates.io. Retry, or raise `build_timeout_sec` on slow machines.
- **`--source is at ..., but the tasks pin ...`:** check out the pinned commit in your VeriContest clone, or omit `--source` to clone it.
- **Trial error with no reward, `scorer error` in the verifier output:** the verifier image is incomplete (for example lynette was not built). Rebuild it; `/logs/verifier/result.json` has the details.
- **Agent cannot reach its model API:** add the host with `--allow-agent-host <host>`.
- **Reward 0 with `/workspace/solution.rs does not exist`:** the agent did not write its answer to that path.
- **Reward 0 with `unsafe code or spec change`:** lynette found a change to the executable code or specification. `result.json` holds the full check results.
- **Verus timeouts:** verification is limited to 600 s by the upstream evaluator. Slow or heavily loaded machines can push long proofs over the limit.
- **`vericontest-proofgen-lc667` killed for memory:** its reference proof needs about 9.1 GB, and the task requests 16 GB. Environments that cap memory below that cannot run this one task.

## Citation

```bibtex
@article{xie2026vericontest,
  title={{VeriContest}: A Competitive-Programming Benchmark for Verifiable Code Generation},
  author={Xie, Zichen and Pawagi, Mrigank and Liu, Yuxin and Rai, Aaditi and Shao, Lize and Berberian, Jr., John and Che, Sicong and Wang, Wenxi},
  journal={arXiv preprint arXiv:2605.08553},
  year={2026}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Ming Liu](mailto:pkulium@gmail.com).

**Issues and Contributions:**
- Submit issues and pull requests to the [harbor-index/adapters](https://github.com/harbor-index/adapters) repository.
- Benchmark issues (problems, reference proofs, evaluator) belong upstream in [HIPREL-Group/VeriContest](https://github.com/HIPREL-Group/VeriContest).

## Acknowledgement

API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).
