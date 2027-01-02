# EnvSimBench Adapter

## Overview

This adapter converts **[EnvSimBench](https://github.com/cookieApril/EnvSimBench)** ([arXiv:2605.07247](https://arxiv.org/abs/2605.07247)) into Harbor tasks. EnvSimBench evaluates an LLM's **Environment Simulation Ability** across 400 executor-verified state-transition samples spanning 167 diverse tool environments.

- **Upstream dataset**: [`Louie-CookieApril/EnvSimBench`](https://huggingface.co/datasets/Louie-CookieApril/EnvSimBench) pinned at commit `58314fba466312c8e192cd55674e7f3c39d06acf` (`Benchmark/9.choice_final_combined-167env.json`, SHA-256 `e2d3bb6261f5a73c203c7a6e6f7e414bc7c0034dea8454d960b036217d267b5a`, Hugging Face dataset card license: **`cc-by-4.0`**).
- **Upstream code repository**: [`cookieApril/EnvSimBench`](https://github.com/cookieApril/EnvSimBench) (pinned reference commit `efdb7ac4421b42a6b0ca1db69441138426adfbf5`; README displays an MIT badge, though no standalone `LICENSE` file is committed in the GitHub repo).
- **Task count**: 400 tasks (`--split full`), plus a deterministic 10% stratified 40-task parity split (`--split parity`, IDs recorded in `scope-task-ids.txt`).

## What is EnvSimBench?

EnvSimBench formalizes LLM-based environment simulation as a fully-observable transition prediction task `(s_t, a_t, code(a_t)) -> (o_t, s'_{t})`. Given the Python source code of a tool environment, its initial JSON configuration state (`config_before`), and a single tool call (`action`), the system must predict:

1. The exact textual feedback string returned by the environment (`feedback`), and
2. The complete set of configuration mutations (`config_changes`: `add`, `modify`, `delete`) transitioning `config_before` to `config_after`.

Samples are stratified across 10 categories covering failed calls (`first_success_false`: 20), state-preserving calls (`first_change0_args0`: 40, `first_change0_args1`: 40), simple state changes (`second_simple_1`: 25, `second_simple_2`: 25), medium state changes (`second_medium_3..6`: 50 each), and difficult state changes (`second_difficult_7_12`: 50). Frontier LLMs achieve 99–100% Config Match on state-preserving calls but exhibit a sharp state-change cliff, reaching at most 42.3% overall Config Match (and 10.0–23.0% on state-changing operations).

## Adapter Features

- **Zero external dependencies**: Pure Python standard-library adapter, verifier, and Scenario-3 single-call parity client.
- **Anti-leakage & analytical-only agent container**: `instruction.md` omits benchmark names, paper/dataset identifiers, and evaluation framing. The agent container (`environment/Dockerfile`) uses pinned `alpine:3.21@sha256:bc21487101ae47172509130ee1092cc273a831968d64b617776d1f69c81e42ab` as unprivileged non-root `USER agent` (UID 1000) and **deliberately omits any Python interpreter** (`python`/`python3` absent; `apk add` blocked by non-root permissions), while shipping minimal POSIX/Node prerequisites (`bash`, `ca-certificates`, `curl`, `nodejs`, `npm`, `ripgrep`) for standard CLI agents. Passes `harbor lint --select ALL` with 0 errors and 0 warnings.
- **Separate hardened verifier container**: Uses `verifier.environment_mode = "separate"` with pinned `python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76` and explicit artifact handoff (`artifacts = ["/logs/artifacts/prediction.json"]`). `tests/grade.py` validates allowlisted change types, bounds list-index expansion (`MAX_LIST_INDEX=1024`, `MAX_LIST_GROWTH=256`), refuses symlinks/non-regular/oversized (`>10 MiB`) files, requires `config_changes` (list) and string `feedback`, and emits `/logs/verifier/reward.json` (`reward = joint_match`, `config_match`, `feedback_match`, `joint_match`). `tests/test.sh` invokes `/usr/local/bin/python3` directly without a blanket exit trap so genuine verifier crashes propagate cleanly without masking as `0.0`.
- **Deterministic pinning & offline support**: Downloads from a pinned Hugging Face commit with SHA-256 verification, staged directory rendering, and `--data-file` offline reproduction.
- **Scenario-3 single-call Harbor parity agent**: `envsimbench.parity_agent:EnvsimbenchSingleCallAgent` (`envsimbench-single-call@0.1.0`, with `MODEL_CONNECTION` supporting explicit `base_url` overrides) reconstructs exact upstream `Evaluation/10.eval_model.py` system/user messages from `instruction.md` (120/120 byte-identical `prompt_sha256` verified) and uploads `/logs/artifacts/prediction.json`.
- **Stratified parity split & configurable network policy**: `--split parity` selects 40 deterministic tasks proportionally mirroring all 10 strata (`scope-task-ids.txt`); `--network-mode {public,no-network}` defaults to `public` for cross-platform Docker compatibility (including WSL2 kernels lacking `CONFIG_NFT_FIB_INET`) and supports `no-network` on Linux/cloud backends with Harbor egress control.

## Generated Task Structure

```text
envsimbench/
└── envsimbench-000/
    ├── task.toml
    ├── instruction.md
    ├── environment/
    │   └── Dockerfile
    ├── solution/
    │   └── solve.sh
    └── tests/
        ├── Dockerfile
        ├── test.sh
        ├── grade.py
        └── expected.json
```

Each task uses a stable registry-safe name `envsimbench/envsimbench-{idx:03d}` (`000`–`399`) and credits all seven original benchmark authors in `[task].authors`.

## Run Evaluation / Harness

### Using Harbor Registry (after dataset publication)

```bash
harbor run -d envsimbench/envsimbench -a <agent> -m <model>
```

### Local Oracle, NOP, & Agent Verification

```bash
# Run full 400-task Oracle verification using the reference config
harbor run -c src/envsimbench/run_envsimbench.yaml

# Or run directly against a generated local directory
harbor run -p datasets/envsimbench -a oracle
harbor run -p datasets/envsimbench -a nop

# Run with a standard CLI agent (generalization evaluation)
harbor run -p datasets/envsimbench-parity \
  -a codex -m openai/gpt-5.4-mini-2026-03-17 \
  --ak reasoning_effort=low --ak web_search=disabled

# Run with the Scenario-3 single-call parity agent
PYTHONPATH=src/envsimbench/src harbor run \
  -p datasets/envsimbench-parity \
  --agent envsimbench.parity_agent:EnvsimbenchSingleCallAgent \
  -m openai/gpt-5.4-mini-2026-03-17 \
  --ak reasoning_effort=low \
  --ak max_completion_tokens=16384
```

### Oracle & NOP Verification Summary

- **Full 400/400 Live Harbor 0.32.0 Docker Oracle**: **400/400 = `1.000`** across all 4 metrics (`config_match`, `feedback_match`, `joint_match`, `reward`), **0 exceptions** (`58m 38s`): [Harbor Hub 400/400 Oracle](https://hub.harborframework.com/jobs/0b6eade5-8a7c-4ed8-9859-4e1e0befeaf1).
- **Offline 400/400 Grader Verification**: **400/400 Oracle = 100%**, **400/400 NOP = 0%**.
- **Live Harbor 0.32.0 Docker NOP Verification**: **5/5 edge-case NOP = `0.000`** (`0` exceptions, [Harbor Hub NOP](https://hub.harborframework.com/jobs/b0e5c644-d1e6-4182-aa12-2548cd28c7a0)), plus 1-task live Alpine/hardened NOP smoke (`0.000`, `0` exceptions).

## Usage: Create Task Directories

From `src/envsimbench/`:

```bash
uv sync

# Generate all 400 tasks
uv run envsimbench --output-dir ../../datasets/envsimbench --overwrite

# Generate only the 40-task (10%) stratified parity split
uv run envsimbench --split parity --output-dir ../../datasets/envsimbench-parity --overwrite

# Generate with no-network agent/verifier policy (for Linux/cloud hosts with nft_fib egress control)
uv run envsimbench --network-mode no-network --output-dir ../../datasets/envsimbench-offline --overwrite

# Generate a small subset or specific task IDs
uv run envsimbench --output-dir ../../datasets/envsimbench-sample --limit 5 --overwrite
uv run envsimbench --output-dir ../../datasets/envsimbench-debug --task-ids envsimbench-000 envsimbench-106 --overwrite
```

## Comparison with Original Benchmark (Parity)

Parity was evaluated on the deterministic **40-task (10%) stratified parity split** (`scope-task-ids.txt`, mirroring all 10 official strata) using `envsimbench-single-call@0.1.0` with pinned `gpt-5.4-mini-2026-03-17` (`reasoning_effort=low`, `max_completion_tokens=16384`, returned verbatim on 240/240 calls with `finish_reason="stop"`) across **3 symmetric runs per side** after a 10-task symmetric sanity check (10/10 prompt SHA-256 identity, 10/10 cross-scorer agreement). The Original arm reproduces upstream `Evaluation/10.eval_model.py` prompts byte-for-byte via our parity fork ([`hansontang/EnvSimBench@fb187f7`](https://github.com/hansontang/EnvSimBench/tree/parity)) and `local_checks/run_parity.py`. All run-score ranges overlap on every metric, with **120/120 byte-identical `prompt_sha256`**, **120/120 cross-scorer agreement**, and **0/120 Harbor exceptions**.

### Primary Comparison (Symmetrically Corrected Verifier; 400/400 Oracle = 100%)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- |
| envsimbench-single-call@0.1.0 | gpt-5.4-mini-2026-03-17 | Config Match (%) | 3 | 40 (10% stratified) | 59.17 ± 0.83 | 55.83 ± 1.67 |
| envsimbench-single-call@0.1.0 | gpt-5.4-mini-2026-03-17 | Feedback Match (%) | 3 | 40 (10% stratified) | 72.50 ± 5.00 | 68.33 ± 2.20 |
| envsimbench-single-call@0.1.0 | gpt-5.4-mini-2026-03-17 | Joint Match (%) | 3 | 40 (10% stratified) | 50.83 ± 2.20 | 45.83 ± 1.67 |

Per-run raw scores (`mean ± sample SEM` recomputed directly from raw runs):
- **Config Match (%)**: Original `[57.5, 60.0, 60.0]` vs Harbor `[57.5, 52.5, 57.5]` (ranges overlap: `57.5 >= 57.5`)
- **Feedback Match (%)**: Original `[62.5, 77.5, 77.5]` vs Harbor `[65.0, 72.5, 67.5]` (ranges overlap: `[65.0, 72.5] ⊂ [62.5, 77.5]`)
- **Joint Match (%)**: Original `[47.5, 55.0, 50.0]` vs Harbor `[42.5, 47.5, 47.5]` (ranges overlap: `47.5 >= 47.5`)

### Unmodified Upstream Baseline Re-scoring (`Evaluation/10.eval_model.py:368-384`)

Re-scoring the exact same 120 Original and 120 Harbor archived completions using unmodified upstream `Evaluation/10.eval_model.py` (which fails all 55/400 deleted-key samples including 7 in the parity split, shifting Original Config Match by `-14.17` pp and Joint Match by `-11.67` pp with 0 spurious-mutation escapes) also yields overlapping ranges on all three metrics:

| Metric | Original (Unmodified Upstream, mean ± SEM) | Harbor (Unmodified Upstream, mean ± SEM) | Original Runs | Harbor Runs | Overlap |
| --- | --- | --- | --- | --- | --- |
| Config Match (%) | 45.00 ± 0.00 | 44.17 ± 0.83 | `[45.0, 45.0, 45.0]` | `[45.0, 45.0, 42.5]` | Yes |
| Feedback Match (%) | 72.50 ± 5.00 | 68.33 ± 2.20 | `[62.5, 77.5, 77.5]` | `[65.0, 72.5, 67.5]` | Yes |
| Joint Match (%) | 39.17 ± 0.83 | 36.67 ± 3.00 | `[37.5, 40.0, 40.0]` | `[35.0, 42.5, 32.5]` | Yes |

### Standard CLI Agent Generalization Evaluation (`codex@0.180.0`)

Because parity uses a Scenario-3 custom single-call agent, we separately verified end-to-end generalization with a stock CLI agent inside the Python-free non-root Alpine container (`codex@0.180.0` + `openai/gpt-5.4-mini-2026-03-17`, `reasoning_effort=low`, `web_search=disabled`) across 10 stratified tasks (1 per official category):

| Agent | Model | Dataset Size | Exceptions | Config Match (%) | Feedback Match (%) | Joint Match / Reward (%) | Cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| codex@0.180.0 | gpt-5.4-mini-2026-03-17 | 10 (1 per stratum) | 0 | 50.0 | 50.0 | 40.0 | $0.16 |

Trajectory audit across all 10 trials confirmed **0 external benchmark/URL lookups** and **0 Python executions** (`368,622` input tokens [`210,048` cached], `4,804` output tokens; public job: [Harbor Hub Codex 10-Task](https://hub.harborframework.com/jobs/471ba1f0-9c5b-40f8-af0e-eb2093925c73)).

Links:
- **Original Benchmark Repository**: https://github.com/cookieApril/EnvSimBench
- **Original Parity Fork**: https://github.com/hansontang/EnvSimBench/tree/parity (commit `fb187f7687a2996ac60eeab64c6d8166a9d8094a`)
- **Adapter PR**: https://github.com/harbor-index/adapters/pull/176
- **Dataset PR**: https://github.com/harbor-framework/harbor-datasets/pull/430
- **Parity Results Archive (Harbor-managed HF overflow dataset)**: https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/22
- **Public Harbor Hub Jobs**: [400/400 Live Oracle](https://hub.harborframework.com/jobs/0b6eade5-8a7c-4ed8-9859-4e1e0befeaf1) · [Codex 10-Task Generalization](https://hub.harborframework.com/jobs/471ba1f0-9c5b-40f8-af0e-eb2093925c73) · [Parity Round 1](https://hub.harborframework.com/jobs/172186fb-26fc-4670-a4bb-65aff8d0e69e) · [Parity Round 2](https://hub.harborframework.com/jobs/4a64074f-aa5f-4c8a-8c2d-707f91dc2961) · [Parity Round 3](https://hub.harborframework.com/jobs/aa54a510-3bd7-4d76-91ad-f90fec4fdfd0)

Reproduction steps (Original + Harbor symmetric parity):

```bash
export OPENAI_API_KEY="sk-..."

# 1. Generate the 40-task stratified parity split
cd src/envsimbench
uv run envsimbench --split parity --output-dir ../../datasets/envsimbench-parity --overwrite

# 2. Run 10-task symmetric sanity check (both Original and Harbor)
cd ../..
python src/envsimbench/local_checks/run_parity.py \
  --mode sanity --model gpt-5.4-mini-2026-03-17 --reasoning-effort low

# 3. Run 3 symmetric 40-task parity rounds (Original + Harbor separate verifier)
for r in 1 2 3; do
  python src/envsimbench/local_checks/run_parity.py \
    --mode round --round-idx "$r" --model gpt-5.4-mini-2026-03-17 --reasoning-effort low
done

# 4. Recompute corrected + unmodified upstream summaries, overlap, and cost
python src/envsimbench/local_checks/run_parity.py \
  --mode summarize --model gpt-5.4-mini-2026-03-17
```

## Notes & Caveats

- **Upstream verifier bug fixes & parser hardening applied symmetrically on both parity arms**:
  1. **Deleted-key verification bug (55/400 samples)**: Upstream `Evaluation/10.eval_model.py` deletes keys inside `apply_change(..., "delete")`, then fails its verification loop (`for k in parts: if isinstance(cur, dict) and k in cur:`) on every `removed` entry (55/400 Oracle failures). Our verifier checks full post-state equality `pred_cfg == cfg_after`, properly validating additions, modifications, and deletions while rejecting spurious mutations.
  2. **Dotted dictionary keys (2/400 samples)**: Samples `envsimbench-122` (`translations["terms.of.service"]`) and `envsimbench-173` (`technical_indicators["7203.T"]`, `trend_analysis_results["7203.T"]`) contain literal `.` characters in dictionary keys. Our grader supports list-of-keys paths and greedy dotted-string matching against existing keys. Note: `parity_client.build_upstream_messages()` mirrors upstream's prompt verbatim without list-path guidance, so on full-400 single-call runs a model outputting `"translations.terms.of.service"` for the newly added key in `envsimbench-122` (outside the 40-task parity split) would not match; `instruction.md` documents list-of-keys paths explicitly for general agents.
  3. **Symmetric parser & validation hardening**: Beyond the two bug fixes above, both `grading.py` and `tests/grade.py` attempt direct `json.loads` before fenced-block or outermost `{...}` extraction on the top-level prediction, require whole-string JSON/literal parsing on `feedback` (rejecting prose-wrapped feedback), catch `RecursionError` and `MemoryError` from pathological parser inputs, allowlist change types (`add`, `modify`, `update`, `set`, `delete`, `remove`, `removed`), require an explicit `value` (or `after`) key on mutation types, bound list-index expansion (`MAX_LIST_INDEX=1024`, `MAX_LIST_GROWTH=256`), avoid creating phantom parent dicts on deletion, fail when any `apply_change` returns `False`, require an explicit `config_changes` list, and require string-typed `feedback`. Re-grading all 240 archived parity completions under these strict checks produced 0 score changes relative to the initial parity runs. Note that Python `==` comparison is preserved from upstream `Evaluation/10.eval_model.py` for parity fidelity, so boolean/numeric equivalents (`True == 1`, `False == 0`, `2.0 == 2`) compare equal in both `config_match` and `feedback_match`.
- **Known upstream dataset limitations (preserved verbatim for parity fidelity, flagged in `[metadata]`)**:
  1. **Unprompted wall-clock timestamps and random UUIDs (131/400 tasks; 11/40 in parity split; paper Appendix D.3)**: Because upstream references were collected by live Python execution, 131/400 tasks contain runtime wall-clock timestamps, Unix epochs, or random UUIDs in `config_after` that are not derivable from the prompt (e.g., `completed_at: "1774080132.6552002"` in `envsimbench-125`). As noted in Appendix D.3 of the EnvSimBench paper, exact 100% scores are therefore unreachable by non-oracle agents on the full benchmark (the 11 affected parity tasks scored `0/66` Config Match across all 6 parity runs). Affected tasks are flagged with `has_unprompted_nondeterministic_ref = true` in `task.toml` `[metadata]`.
  2. **Upstream float-to-string export serialization (0 native floats; 49/400 actions, 296/400 configs)**: Upstream's `Benchmark/9.choice_final_combined-167env.json` export serialized all floating-point numbers as strings (0 native JSON floats across all 400 tasks; 49/400 tool-call actions and 296/400 configs contain float-formatted strings). On tasks where `env_code` explicitly enforces `isinstance(..., (int, float))` (e.g., `"price": "129.99"` in `envsimbench-340`), the serialized action contradicts the reference success result recorded before export (upstream `Process Data/1.tra_3458sample.json` retains native numeric types). To preserve exact fidelity with the official published benchmark file for parity, we keep the pinned JSON verbatim and flag the 49 affected action tasks with `has_stringified_float_action = true` in `task.toml` `[metadata]`.
- **Reward definition**: `/logs/verifier/reward.json` reports `config_match`, `feedback_match`, `joint_match`, and `reward = joint_match` so agents cannot earn full reward on the 100 state-preserving tasks simply by outputting `config_changes: []` without predicting `feedback`.
- **Analytical simulation & network policy**: The agent container removes the default Python interpreter and blocks `apk add` via unprivileged non-root `USER agent` (`alpine:3.21`), eliminating casual execution of `env_code` by shell-capable CLI agents. `task.toml` defaults to `network_mode = "public"` so standard CLI agents work across all Docker hosts (including WSL2 kernels lacking `CONFIG_NFT_FIB_INET`); pass `--network-mode no-network` on Linux/cloud hosts with Harbor egress control for strict network isolation.
- **Licensing**: The Hugging Face dataset `Louie-CookieApril/EnvSimBench` declares `cc-by-4.0`; the upstream GitHub repo `cookieApril/EnvSimBench` displays an MIT badge in its README without a standalone `LICENSE` file.
- **Parity subset & cost**: Parity ran on the 40-task (10%) deterministic stratified split (`scope-task-ids.txt`) using self-funded OpenAI `gpt-5.4-mini-2026-03-17` (`reasoning_effort=low`, `2,114,616` prompt tokens [`1,420,928` cached] + `70,462` completion tokens across 240 calls, ~$0.9439 + ~$0.0505 sanity + ~$0.1563 Codex generalization = ~$1.15 USD total). All sanitized artifacts (including all 120 Original and all 120 Harbor raw completions, 400/400 live Docker Oracle results, and 10-task Codex generalization results) are submitted to Harbor's overflow dataset `harbor-index/parity-experiments-1` (#22) because `harborframework/parity-experiments` hit Hugging Face's 1,000,000-file repository cap.

## Installation / Prerequisites

- Python >= 3.11 and [`uv`](https://docs.astral.sh/uv/)
- Docker (for running Harbor container trials)
- Harbor CLI (`uv tool install harbor`, verified on `0.32.0`)

## Troubleshooting

- **Dataset download timeout or offline environment**: Download `Benchmark/9.choice_final_combined-167env.json` from `Louie-CookieApril/EnvSimBench` manually and pass `--data-file /path/to/9.choice_final_combined-167env.json`.
- **Transient Docker Hub 502 errors during image builds**: Pass `--max-retries 3` to `harbor run` (already enabled in `local_checks/run_parity.py`) or resume with `harbor job resume -p <job-dir> -f RuntimeError`.
- **Running with `--network-mode no-network` on Windows Docker Desktop (WSL2)**: WSL2's default kernel lacks `CONFIG_NFT_FIB_INET`, so Harbor's Docker egress sidecar requires Linux hosts with `nft_fib` support; use the default `--network-mode public` on WSL2.
- **Windows line endings**: The adapter writes all generated `.sh` scripts and `Dockerfile`s with Unix LF (`\n`) endings so Linux Docker containers execute cleanly from Windows hosts.

## Citation

```bibtex
@article{liu2026envsimbench,
  title   = {EnvSimBench: A Benchmark for Evaluating and Improving LLM-Based Environment Simulation},
  author  = {Liu, Yi and Hui, TingFeng and Zhang, Wei and Sun, Li and Su, Ningxin and Wang, Jian and Su, Sen},
  journal = {arXiv preprint arXiv:2605.07247},
  year    = {2026}
}
```

## Authors & Contributions

- **Benchmark Authors**: Yi Liu (`louie@bupt.edu.cn`), TingFeng Hui, Wei Zhang, Li Sun, Ningxin Su, Jian Wang, Sen Su.
- **Harbor Adapter Author**: Hanson Tang (`1789543777@qq.com`).
