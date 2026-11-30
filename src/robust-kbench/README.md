# Harbor Adapter for Robust-KBench

## Overview
This package is the Harbor adapter for **Robust-KBench** ([SakanaAI/robust-kbench](https://github.com/SakanaAI/robust-kbench), pinned at upstream commit `078f5bab29934a822268d59a4e707d449abf9b4e`; paper: *Towards Robust Agentic CUDA Kernel Benchmarking, Verification, and Optimization*, [arXiv:2509.14279](https://arxiv.org/abs/2509.14279)).

## What is Robust-KBench?
Existing CUDA kernel generation benchmarks evaluate kernels on a single fixed input shape and default initialization, allowing brittle kernels or hardcoded dimensions to pass. Robust-KBench enforces **multi-input tensor shape checks** (`multi_input_configs`) and **multi-initialization variance checks** (`multi_init_configs`) across both forward and backward operators before measuring runtime speedup.

## Adapter Features
- **Strict Robustness Verification**: Explicitly enables `multi_input_settings=True` and `multi_init_settings=True` in `correct_cuda_kernel(..., op_atol=1e-3, op_rtol=1e-3, num_correct_trials=5)`.
- **Correctness Before Speedup**: `tests/grade.py` evaluates correctness first (`reward = 1` only if all multi-input/init checks pass), then measures single-config CUDA-event speedup (`eval_cuda_kernel` vs `torch_eval`, `warmup=25`, `rep=2000`; `torch.compile` baseline for `layernorm__forward`, native PyTorch otherwise) and records `fast_1` and `speedup` in `/logs/verifier/reward.json`.
- **Isolated Separate Verifier**: Uses `[verifier] environment_mode = "separate"`, collecting only `/app/kernel.cu` as an artifact so agents cannot tamper with reference code or grading state.
- **Pinned Reproducible Environment**: Pinned PyTorch CUDA devel image (`pytorch/pytorch:2.9.1-cuda12.8-cudnn9-devel@sha256:39236c0ad9c66baecf01bb2e4f5562543c5b336c0c785887798775d6d6fdbf9a`), `TORCH_CUDA_ARCH_LIST="9.0+PTX"`, `NVIDIA_TF32_OVERRIDE=0`, and `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE=0`.

## Generated Task Structure
Each generated Harbor task directory contains:
- `task.toml`: Task metadata, 6 paper authors, hardware limits (1x H100 GPU, 4 CPUs, 16GB RAM), `environment_mode = "separate"`, and `artifacts = ["/app/kernel.cu"]`.
- `instruction.md`: Prompt specifying `/app/kernel.cu`, required PyBind11 export (`forward` or `backward`), signature rules, H100 target, and grading policy.
- `environment/Dockerfile` & `environment/docker-compose.yaml`: Pinned PyTorch 2.9.1 / CUDA 12.8 environment reserving 1 NVIDIA GPU per trial.
- `tests/test.sh` & `tests/grade.py`: Initializer + grader writing `/logs/verifier/reward.json`, `reward.txt`, and `details.json`.
- `solution/solve.sh` & `solution/reference.cu`: Oracle solution deploying the reference kernel to `/app/kernel.cu`.

## Run Evaluation
To run evaluation locally with Harbor using the reference configuration:
```bash
# 1. Generate the 13 curated tasks
uv run robust-kbench --output-dir datasets/robust-kbench

# 2. Run with the reference YAML config (defaults to oracle, n_concurrent_trials: 1)
harbor run -c src/robust-kbench/run_robust-kbench.yaml

# Or invoke harbor run directly on the generated directory
harbor run -p datasets/robust-kbench -a oracle -n 1
```

## Usage
Inside `src/robust-kbench`:
```bash
# Sync dependencies (pure Python standard library, no GPU deps needed on host)
uv sync

# Generate all 13 curated tasks
uv run robust-kbench --output-dir datasets/robust-kbench

# Generate specific tasks
uv run robust-kbench --output-dir datasets/robust-kbench --task-ids layernorm__forward mnist_pool__forward
```

## Comparison with Original Benchmark
Scenario 2 parity experiments ran on **1x NVIDIA H100 80GB HBM3 (`sm_90`)** using `codex@0.118.0` + `openai/gpt-5-mini` (`reasoning_effort=medium`), identical `instruction.md`, pinned `pytorch/pytorch:2.9.1-cuda12.8-cudnn9-devel`, and `NVIDIA_TF32_OVERRIDE=0` across **5 runs per side** (all 13 tasks):

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| `codex@0.118.0` | `openai/gpt-5-mini` | Pass Rate (%) | 5 | 13 | 69.23 ± 6.44 | 75.38 ± 2.88 |
| `codex@0.118.0` | `openai/gpt-5-mini` | `fast_1` (%) | 5 | 13 | 33.85 ± 6.25 | 40.00 ± 7.46 |

- **Dataset PR**: [harbor-framework/harbor-datasets#326](https://github.com/harbor-framework/harbor-datasets/pull/326)
- **Parity PR / Discussion**: [harborframework/parity-experiments#330](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/330)
- **Raw Parity & Oracle Artifacts** (hosted in a personal HF mirror due to the shared repo 1M-file limit, `harbor-framework/adapters#129`): [questiondlmarks/robust-kbench-parity@ade7810](https://huggingface.co/datasets/questiondlmarks/robust-kbench-parity/tree/ade7810d923f683525e1494cd128c014b5be65ee/adapters/robust-kbench)

To reproduce:
```bash
uv run robust-kbench --output-dir datasets/robust-kbench
harbor run -p datasets/robust-kbench -a codex -m openai/gpt-5-mini --ak version=0.118.0 --ak reasoning_effort=medium -n 1 --env docker
```

## Notes & Caveats
- **Task Selection Audit (13 Included, 6 Excluded)**:
  Out of 19 non-KernelBench `(operator, pass)` combinations in upstream `tasks/`:
  - **12 included from `highlighted/`**: `layernorm__forward`, `llama_ffw__forward`, `llama_rmsnorm__forward`, `mnist_conv_relu_pool__forward`, `mnist_cross_entropy__{forward,backward}`, `mnist_linear__{forward,backward}`, `mnist_linear_relu__{forward,backward}`, `mnist_pool__backward`, `resnet_block__forward`.
  - **1 included with upstream bugfix + ATen oracle**: `mnist_pool__forward` (`tasks/mnist_pool/func_forward.py` omits `kernel_size` in `Model.__init__`, causing `TypeError` on every config; patched to `def __init__(self, kernel_size: int = 2):` with a self-written ATen `at::max_pool2d` oracle).
  - **6 excluded**: `layernorm__backward` (upstream `tasks/layernorm/backward.cu` fails `atol=1e-3` with `max_diff=0.0252`), `mnist_conv_relu_pool__backward` (non-highlighted starter), and 4 pairs without any `.cu` file (`llama_rmsnorm__backward`, `unet_conv2d__forward`, `unet_linear__{forward,backward}`).
- **KernelBench Deduplication**: Upstream `tasks/kernelbench/` (200 problems) has empty `multi_input_configs`/`multi_init_configs` (`[{}]`) and no `.cu` solutions, and is already covered by `harbor-framework/adapters#111` (`kernelbench`), so it is excluded here.
- **TF32 Precision Fix**: `NVIDIA_TF32_OVERRIDE=0` and `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE=0` are set in the container so PyTorch reference runs preserve full FP32 precision during `atol=1e-3` checks on 4096-dim backward matmuls.
- **Environment & Tolerance**: Upstream paper reports CUDA 12.4 + PyTorch 2.5.1 and `1e-5` in some scripts, whereas `run_kernel.py` defaults to `1e-3` and this adapter pins `pytorch/pytorch:2.9.1-cuda12.8-cudnn9-devel` (CUDA 12.8, PyTorch 2.9.1) for H100 (`sm_90`) support.

## Installation / Prerequisites
- Python >= 3.10 and `uv`
- NVIDIA H100 GPU (driver >= 570 for CUDA 12.8)
- Docker with NVIDIA Container Toolkit (`docker run --rm --gpus all ...`)

## Troubleshooting
- **Image Build Timeout**: `pytorch/pytorch:2.9.1-cuda12.8-cudnn9-devel` builds `pycuda==2026.1` from source during `docker build`; pre-pull or build once before running `harbor run` if network bandwidth is limited (`build_timeout_sec` is set to `1800.0`).
- **GPU Memory / Timing Noise**: Keep `n_concurrent_trials = 1` per GPU (`docker-compose.yaml` reserves 1 GPU per trial) so timing measurements do not contend on the same device.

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
