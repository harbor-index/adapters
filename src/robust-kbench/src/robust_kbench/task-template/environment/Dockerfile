FROM nvcr.io/nvidia/pytorch:25.01-py3@sha256:96990c82825613c3bdeebb66675c7c91b0123f64a5895623316dc5b824e0d7a9

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1
ENV TORCH_CUDA_ARCH_LIST="9.0+PTX"
ENV TORCH_EXTENSIONS_DIR="/tmp/torch_extensions"
ENV CUDA_HOME="/usr/local/cuda"
ENV PATH="${CUDA_HOME}/bin:${PATH}"

RUN pip install --no-cache-dir \
    ninja==1.11.1.3 \
    dotmap==1.3.30 \
    pycuda==2026.1 \
    pytest==8.3.4

# Disable TF32 to preserve full FP32 precision for numerical parity checks
ENV NVIDIA_TF32_OVERRIDE=0
ENV TORCH_ALLOW_TF32_CUBLAS_OVERRIDE=0

WORKDIR /app
