# Generic python image + the AIRS-Bench python deps + Codex CLI. No task data inside: the original
# task files (prepare.py output) are mounted at /workspace at run time.
FROM python:3.11-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends git build-essential curl ca-certificates nodejs npm ripgrep \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir datasets==3.6.0 "numpy<2" "pyarrow<18" "pandas<2.2" scipy scikit-learn \
        torchmetrics tqdm transformers matplotlib pyyaml rouge_score evaluate sktime nltk absl-py
RUN npm install -g @openai/codex@latest && codex --version
WORKDIR /workspace
