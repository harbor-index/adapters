# Harbor Adapter for Robust-KBench

## Overview
This package is the Harbor adapter for **Robust-KBench** ([SakanaAI/robust-kbench](https://github.com/SakanaAI/robust-kbench), pinned at upstream commit `078f5bab29934a822268d59a4e707d449abf9b4e`; paper: *Towards Robust Agentic CUDA Kernel Benchmarking, Verification, and Optimization*, [arXiv:2509.14279](https://arxiv.org/abs/2509.14279)). It generates 13 curated CUDA-kernel tasks (`robust-kbench/robust-kbench__<operator>__<pass>`).

## What is Robust-KBench?
Existing CUDA kernel generation benchmarks evaluate kernels on a single fixed input shape and default initialization, allowing brittle kernels or hardcoded dimensions to pass. Robust-KBench enforces **multi-input tensor shape checks** (`multi_input_configs`) and **multi-initialization variance checks** (`multi_init_configs`) across both forward and backward operators before measuring runtime speedup.

## Adapter Features
- **Strict Robustness Verification**: Runs upstream `primitives/{forward,backward}/cuda_correct.py` with `multi_input_settings=True`, `multi_init_settings=True`, `op_atol=1e-3`, `op_rtol=1e-3`, `num_correct_trials=5` (the same arguments upstream `correct_cuda_kernel` passes).
- **Correctness Before Speedup**: `tests/grade.py` checks compilation, then correctness (`reward = 1` only if all multi-input/init checks pass), then measures single-config CUDA-event speedup (upstream `cuda_eval.py` vs `torch_eval.py`, `warmup=25`, `rep=2000`; `torch.compile` baseline for `layernorm__forward`, eager PyTorch otherwise) and records `compiled`, `correct`, `fast_1` and `speedup` in `/logs/verifier/reward.json`.
- **Separate, Sandboxed Verifier**:
  - `[verifier] environment_mode = "separate"` collects only `/app/kernel.cu` as an artifact, so agents cannot tamper with reference code or grading state.
  - `[verifier] network_mode = "no-network"`.
  - Candidate code is never loaded in the root grader process. Compile, correctness and timing each run in a fresh, bounded-timeout subprocess dropped to UID/GID `65534` (no supplementary groups), inside a private per-stage directory under a root-owned workspace in `/tmp`. `HOME`, `TMPDIR`, `TORCH_EXTENSIONS_DIR` and the Triton/Inductor caches all point into that directory.
  - The upstream IPC files (`eval_results/*.json`) are written there, never under `/app`. Root reads them back with `O_NOFOLLOW` plus type and size checks.
  - After every stage, all processes owned by UID 65534 are killed (`kill(-1, SIGKILL)` issued as that UID, then a `/proc` sweep). If any survive, grading stops with a verifier error. Root writes the kernel copy into a stage directory before handing it to UID 65534, and afterwards only reads from it with `O_NOFOLLOW`.
  - The timing stage reuses the correctness stage's directory, so the extension built during correctness is not rebuilt.
  - `test.sh` makes `/tests`, `/logs` and `/logs/verifier` non-writable by that UID, and `grade.py` refuses to run if they are still writable.
  - The PyTorch baseline does not load candidate code. It runs as root on a root-only copy of the task files with private caches.
- **No Open Web During the Agent Phase**: `[agent] network_mode = "allowlist"` with `allowed_hosts = []`. Harbor adds the agent's inference host automatically, and agent installation runs before the agent phase. Upstream publishes the reference kernels at `highlighted/<task>/<pass>/kernel.cu`, and those kernels are the oracles for 12 of the 13 tasks, so with open web access an agent could download the oracle instead of writing a kernel.
- **No Silent Zeros on Infrastructure Failure**: No reward is pre-seeded. If CUDA is unusable by the sandbox UID, permissions are insecure, the baseline fails, or the grader itself crashes, `grade.py` writes only `details.json` and exits non-zero (`test.sh` uses `set -o pipefail` and propagates the exit status), so Harbor reports a verifier error instead of `reward = 0`.
- **Time Budget Aligned with `verifier.timeout_sec`**: Stage caps (compile 300 s, correctness 600 s, baseline 600 s, timing 600 s) are additionally clipped to a global budget of `900 − 60 = 840 s`. The grader therefore always finishes before Harbor's 900 s verifier timeout. A correctness timeout scores 0, and a timing timeout keeps `reward = 1` with `speedup = 0`.
- **Pinned Reproducible Environment**: Pinned PyTorch CUDA devel image (`pytorch/pytorch:2.9.1-cuda12.8-cudnn9-devel@sha256:39236c0ad9c66baecf01bb2e4f5562543c5b336c0c785887798775d6d6fdbf9a`), `TORCH_CUDA_ARCH_LIST="9.0+PTX"`, `NVIDIA_TF32_OVERRIDE=0`, and `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE=0`.

## Generated Task Structure
Each generated Harbor task directory (`robust-kbench__<operator>__<pass>/`) contains:
- `task.toml`: Task metadata, the 6 paper authors, hardware limits (1x H100 GPU, 4 CPUs, 16 GB RAM), `artifacts = ["/app/kernel.cu"]`, and `[verifier] environment_mode = "separate"`, `network_mode = "no-network"`, `timeout_sec = 900`, and `[agent] network_mode = "allowlist"` with `allowed_hosts = []`.
- `instruction.md`: Prompt specifying `/app/kernel.cu`, the required PyBind11 export (`forward` or `backward`), signature rules, H100 target, and grading policy.
- `environment/Dockerfile` & `environment/docker-compose.yaml`: Pinned PyTorch 2.9.1 / CUDA 12.8 environment reserving 1 NVIDIA GPU per trial. `func.py` and `config.json` are copied to `/app`.
- `tests/test.sh`: Verifier entry point. It locks down permissions, runs `grade.py`, and propagates its exit status.
- `tests/grade.py`: Sandboxed grader. It writes `/logs/verifier/reward.json`, `reward.txt` and `details.json`.
- `tests/compile_kernel.py`: Compile-only stage that wraps upstream `cuda_compile()` and adds backward-task support.
- `tests/robust_kbench/`: The vendored upstream package.
- `tests/task_files/`: The task's `func_<pass>.py` and `config_<pass>.json`.
- `solution/solve.sh` & `solution/reference.cu`: Oracle solution deploying the reference kernel to `/app/kernel.cu`.

## Run Evaluation / Harness
Once the dataset is published ([harbor-framework/harbor-datasets#326](https://github.com/harbor-framework/harbor-datasets/pull/326)), run it from the registry:
```bash
harbor run -d robust-kbench/robust-kbench -a oracle -n 1
```

Before publication, or to test local changes, generate the tasks and run them from a path:
```bash
# 1. Generate the 13 curated tasks
cd src/robust-kbench
uv run robust-kbench --output-dir ../../datasets/robust-kbench
cd ../..

# 2. Run with the reference YAML config (defaults to oracle, n_concurrent_trials: 1)
harbor run -c src/robust-kbench/run_robust-kbench.yaml

# Or invoke harbor run directly on the generated directory
harbor run -p datasets/robust-kbench -a oracle -n 1
```

## Usage: Create Task Directories
Inside `src/robust-kbench`:
```bash
# Sync dependencies (pure Python standard library, no GPU deps needed on host)
uv sync

# Generate all 13 curated tasks
uv run robust-kbench --output-dir datasets/robust-kbench

# Generate specific tasks / a subset / regenerate
uv run robust-kbench --output-dir datasets/robust-kbench --task-ids layernorm__forward mnist_pool__forward
uv run robust-kbench --output-dir datasets/robust-kbench --limit 3 --overwrite
```

## Comparison with Original Benchmark (Parity)
Scenario 2 parity experiments ran with **Harbor 0.27.0** on **1x NVIDIA H100 80GB HBM3 (`sm_90`)**. Both sides used `codex@0.118.0` + `openai/gpt-5-mini` (`reasoning_effort=medium`), the identical `instruction.md`, pinned `pytorch/pytorch:2.9.1-cuda12.8-cudnn9-devel`, and `NVIDIA_TF32_OVERRIDE=0`, with **5 runs per side** over all 13 tasks:

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| `codex@0.118.0` | `openai/gpt-5-mini` | Pass Rate (%) | 5 | 13 (100%) | 69.23 ± 6.44 | 75.38 ± 2.88 |
| `codex@0.118.0` | `openai/gpt-5-mini` | `fast_1` (%) | 5 | 13 (100%) | 33.85 ± 6.25 | 40.00 ± 7.46 |

Per-run scores (%):

| Metric | Original runs | Harbor runs |
| :--- | :--- | :--- |
| Pass Rate | 46.15, 69.23, 76.92, 84.62, 69.23 | 84.62, 76.92, 76.92, 69.23, 69.23 |
| `fast_1` | 15.38, 30.77, 38.46, 53.85, 30.77 | 46.15, 61.54, 38.46, 15.38, 38.46 |

The run ranges overlap for both metrics.

Links:
- **Original Benchmark**: [SakanaAI/robust-kbench@078f5ba](https://github.com/SakanaAI/robust-kbench/tree/078f5bab29934a822268d59a4e707d449abf9b4e)
- **Parity Fork (original side)**: [questiondlmarks/robust-kbench@bf42be7 `parity_runner/`](https://github.com/questiondlmarks/robust-kbench/tree/bf42be7b91cbf8801f4aef1fdb4c5f6c8cae0129/parity_runner)
- **Adapter PR**: [harbor-index/adapters#41](https://github.com/harbor-index/adapters/pull/41)
- **Dataset PR**: [harbor-framework/harbor-datasets#326](https://github.com/harbor-framework/harbor-datasets/pull/326)
- **Parity PR / Discussion**: [harborframework/parity-experiments#330](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/330)
- **Raw Parity & Oracle Artifacts**: [questiondlmarks/robust-kbench-parity@d4b7d02](https://huggingface.co/datasets/questiondlmarks/robust-kbench-parity/tree/d4b7d0299f6597e6ddeb87986297a8926c63dbdf/adapters/robust-kbench). These are hosted in a personal HF mirror because the shared repo hit its 1M-file limit (`harbor-framework/adapters#129`).

Reproduce the **original side** with the parity fork. It uses the same image, the same 13 tasks, and the same prompt, and grades with upstream `robust_kbench` in a separate read-only container:
```bash
git clone https://github.com/questiondlmarks/robust-kbench.git
cd robust-kbench
git checkout bf42be7b91cbf8801f4aef1fdb4c5f6c8cae0129
# Harness controls (no API key needed)
python3 parity_runner/run_parity.py --mode oracle
python3 parity_runner/run_parity.py --mode nop --skip-build
# One parity round (repeat 5x)
export OPENAI_API_KEY="..."
python3 parity_runner/run_parity.py --mode codex --model gpt-5-mini --skip-build
```

Reproduce the **Harbor side** (repeat 5x). You can also uncomment the codex block in `run_robust-kbench.yaml`:
```bash
uv tool install harbor==0.27.0
cd src/robust-kbench && uv run robust-kbench --output-dir ../../datasets/robust-kbench && cd ../..
harbor run -p datasets/robust-kbench -a codex -m openai/gpt-5-mini --ak version=0.118.0 --ak reasoning_effort=medium -n 1 --env docker
```

## Notes & Caveats
- **Task Selection Audit (13 Included, 6 Excluded)**: Upstream `tasks/` contains 19 non-KernelBench `(operator, pass)` combinations.
  - **12 included from `highlighted/`**: `layernorm__forward`, `llama_ffw__forward`, `llama_rmsnorm__forward`, `mnist_conv_relu_pool__forward`, `mnist_cross_entropy__{forward,backward}`, `mnist_linear__{forward,backward}`, `mnist_linear_relu__{forward,backward}`, `mnist_pool__backward`, `resnet_block__forward`.
  - **1 included with an upstream bugfix and a self-written oracle**: `mnist_pool__forward`. Upstream `tasks/mnist_pool/func_forward.py` omits `kernel_size` in `Model.__init__`, which causes a `TypeError` on every config. The adapter patches it to `def __init__(self, kernel_size: int = 2):`. Upstream ships no kernel for this task, so the oracle is a plain `__global__` CUDA max-pool (k=2) kernel (`fast_1 = 1`, `1.5617x`).
  - **6 excluded**:
    - `layernorm__backward`: upstream `tasks/layernorm/backward.cu` fails `atol=1e-3` with `max_diff=0.0252`.
    - `mnist_conv_relu_pool__backward`: non-highlighted starter.
    - 4 pairs without any `.cu` file: `llama_rmsnorm__backward`, `unet_conv2d__forward`, `unet_linear__{forward,backward}`.
  - Excluded task data and `highlighted/results.csv` are omitted from the tracked adapter package and remain available at the pinned upstream SHA.
- **KernelBench Deduplication**: Upstream `tasks/kernelbench/` (200 problems) has empty `multi_input_configs`/`multi_init_configs` (`[{}]`) and no `.cu` solutions. It is already covered by `harbor-framework/adapters#111` (`kernelbench`), so it is excluded here.
- **Task IDs**: Task names follow upstream directory and pass names verbatim (`robust-kbench/robust-kbench__mnist_linear__backward`), including underscores. They are kept stable to stay aligned with the published dataset (`harbor-datasets#326`) and the parity artifacts.
- **TF32 Precision Fix**: `NVIDIA_TF32_OVERRIDE=0` and `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE=0` are set in the container. This keeps PyTorch reference runs at full FP32 precision during `atol=1e-3` checks on 4096-dim backward matmuls.
- **Environment & Tolerance**: The upstream paper reports CUDA 12.4 + PyTorch 2.5.1 and uses `1e-5` in some scripts. Upstream `run_kernel.py` defaults to `1e-3`, which this adapter uses. The adapter pins `pytorch/pytorch:2.9.1-cuda12.8-cudnn9-devel` (CUDA 12.8, PyTorch 2.9.1) for H100 (`sm_90`) support.
- **Timing Deviations from Upstream Defaults** (identical on both parity sides):
  - `repetition_time = 2000` timed iterations instead of the upstream default of `10000`. This keeps the four grading stages inside the 900 s verifier budget.
  - The baseline is `torch.compile` for `layernorm__forward` only (`COMPILE_BASELINE` in `grade.py`) and eager PyTorch for every other task. Upstream `highlighted/results.csv` records `layernorm__forward` at `165.68x` vs eager but only `2.05x` vs `torch.compile`, by far the largest eager/compile gap among the highlighted tasks.
  - On PyTorch 2.9.1 / H100, the highlighted `layernorm__forward` oracle reaches only `0.1857x` against this baseline, so `fast_1` is hard to obtain on this task.
- **Upstream-Inherited Grading Loopholes** (kept for fidelity, so scores are comparable to upstream):
  - **Library passthroughs are accepted.** Neither upstream correctness nor this grader rejects PyTorch/ATen passthroughs, i.e. kernels with no `__global__` kernel that call `at::conv2d`, `at::max_pool2d` or `torch.nn.functional` via pybind. The parity artifacts show this on both sides for `resnet_block__forward`: Harbor trial 1 imports `torch.nn.functional`, and original trial 2 wraps `at::conv2d` with `fast_1 = 1`.
  - **Timing can be evaded with a non-default stream.** `sandbox/eval_forward_fn.py` records CUDA events on the default stream and only then calls `torch.cuda.synchronize()`, and the timing stage does not set `CUDA_LAUNCH_BLOCKING=1`. Work launched on a non-default stream can therefore escape the timed window.
  - **Multi-line kernel declarations break timing.** Upstream `forward/cuda_eval.py` extracts the kernel name with `line.split("void")[1]` on every line containing `__global__`. A multi-line `__global__` declaration, or a comment mentioning `__global__` without `void`, raises `IndexError`. A kernel that is otherwise correct then keeps `reward = 1` with `speedup = 0.0` and a `timing.error` entry in `details.json`.
  - **In-sandbox process boundary.** Upstream `cuda_correct` and `cuda_eval` load the candidate kernel and write intermediate stage results inside the same UID `65534` subprocess, while `/logs/verifier`, `/tests`, the baseline, and the network remain isolated outside the sandbox.
- **Agent Network During Parity**: The parity trials ran with `[agent] network_mode = "public"`; the agent-phase allowlist was added afterwards. None of the 65 Harbor `codex.txt` logs or 65 original-side `agent_stdout.log` files in the parity artifacts fetch anything other than agent installation (nvm) and the OpenAI API. In particular, no run fetches `SakanaAI/robust-kbench` or `highlighted/`, so the recorded scores are unaffected.
- **Model Snapshot**: `openai/gpt-5-mini` is a floating alias, and the parity logs do not record a dated snapshot ID.

## Installation / Prerequisites
- Python >= 3.10 and `uv`
- Harbor (`uv tool install harbor`; parity was recorded with `0.27.0`)
- NVIDIA H100 GPU (driver >= 570 for CUDA 12.8)
- Docker with NVIDIA Container Toolkit (`docker run --rm --gpus all ...`)

## Troubleshooting
- **Image Build Timeout**: `pytorch/pytorch:2.9.1-cuda12.8-cudnn9-devel` builds `pycuda==2026.1` from source during `docker build`. Pre-pull or build once before running `harbor run` if network bandwidth is limited (`build_timeout_sec` is set to `1800.0`).
- **Agent Cannot Reach Its Model API**: The agent phase only allows the inference host Harbor infers for the agent. If Harbor logs that it could not determine the inference endpoint (for example with a custom base URL), pass `--allow-agent-host <hostname>` to `harbor run`.
- **GPU Memory / Timing Noise**: Keep `n_concurrent_trials = 1` per GPU (`docker-compose.yaml` reserves 1 GPU per trial) so timing measurements do not contend on the same device.
- **Verifier Error Instead of a Score**: This is intentional for infrastructure problems. `/logs/verifier/details.json` contains `infra_error` or `grader_error`. Common causes:
  - The GPU device nodes are not accessible to UID 65534. NVIDIA Container Toolkit normally creates `/dev/nvidia*` with mode `0666`.
  - The runtime does not allow root in the verifier container to `chmod` `/logs/verifier`, or to `setuid`/`setgroups` (for example, some rootless setups).
  - The PyTorch baseline failed.

## Citation
```bibtex
@article{lange2025robustkbench,
  title={Towards Robust Agentic CUDA Kernel Benchmarking, Verification, and Optimization},
  author={Lange, Robert Tjarko and Sun, Qi and Prasad, Aaditya and Faldor, Maxence and Tang, Yujin and Ha, David},
  journal={arXiv preprint arXiv:2509.14279},
  year={2025}
}
```

## Authors & Contributions
- **Original Benchmark**: Robert Tjarko Lange, Qi Sun, Aaditya Prasad, Maxence Faldor, Yujin Tang, David Ha (Sakana AI)
- **Harbor Adapter Author**: questiondlmarks (255436763+questiondlmarks@users.noreply.github.com)
