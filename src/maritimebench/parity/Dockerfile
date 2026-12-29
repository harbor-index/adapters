# Original side of the parity experiment: upstream OpenCompass at a pinned
# commit, unmodified, with CPU-only PyTorch (no model runs locally; the model is
# called through OpenCompass's OpenAI-compatible API client).
#
#   docker build -t maritimebench-opencompass src/maritimebench/parity
FROM python:3.10-slim@sha256:6ff506466f8b1e981719b468cc0023b8ef000b983cdec0eafe119d01f379e31d

ARG OPENCOMPASS_COMMIT=88cc770542f9074c91aa8bc6b8cac91a3fcbd124

RUN apt-get update \
    && apt-get install -y --no-install-recommends git build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu torch==2.5.1 \
    && pip install --no-cache-dir "git+https://github.com/open-compass/opencompass.git@${OPENCOMPASS_COMMIT}"

# ModelScope client for the dataset download; 1.40.3 works with the datasets
# 3.x that OpenCompass pins.
RUN pip install --no-cache-dir modelscope==1.40.3 addict

# Upstream loads MaritimeBench from ModelScope (opencompass/utils/datasets_info.py
# has no download URL for the local path).
ENV DATASET_SOURCE=ModelScope

WORKDIR /work
COPY eval_maritimebench.py render_prompts.py /work/
