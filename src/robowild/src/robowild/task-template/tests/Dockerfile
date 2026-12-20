FROM nvidia/cuda:12.8.1-devel-ubuntu24.04@sha256:520292dbb4f755fd360766059e62956e9379485d9e073bbd2f6e3c20c270ed66
COPY --from=ghcr.io/astral-sh/uv:0.11.7 /uv /uvx /usr/local/bin/
ENV DEBIAN_FRONTEND=noninteractive NVIDIA_DRIVER_CAPABILITIES=all CUDA_HOME=/usr/local/cuda-12.8
RUN apt-get update && apt-get install -y --no-install-recommends \
    git git-lfs cmake build-essential pkg-config curl ca-certificates unzip ffmpeg \
    libgl1 libegl1 libvulkan1 libx11-xcb1 libxtst6 libxss1 libglu1-mesa libgomp1 \
    libxt6t64 libxi6 libxmu6 libxinerama1 libxcursor1 libxcomposite1 libxdamage1 \
    libxkbcommon0 libxcb-glx0 libxrandr2 python3.12-venv sudo \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/rw
ENV ROBOWILD_CHECKOUT=/opt/rw/robowild ASSETS_DIR=/opt/rw/robowild_assets \
    CUROBO_SOURCE=/opt/rw/robowild/robowild-harness/third_party/curobo
COPY asset-revision /opt/rw/asset-revision
RUN GIT_LFS_SKIP_SMUDGE=1 git clone --no-checkout https://huggingface.co/datasets/xlangai/RoboWild "$ASSETS_DIR" && \
    cd "$ASSETS_DIR" && git lfs install --local && \
    GIT_LFS_SKIP_SMUDGE=1 git checkout --detach "$(cat /opt/rw/asset-revision)" && \
    git lfs pull && git rev-parse HEAD > /opt/rw/revision && \
    test "$(cat /opt/rw/revision)" = "$(cat /opt/rw/asset-revision)"
RUN git clone https://github.com/xlang-ai/RoboWild.git robowild && \
    git -C robowild checkout 46ecbc348ae44e5399480493577f460fafdc24a8 && \
    bash robowild/scripts/install_simulator.sh /opt/rw
RUN uv venv --python /usr/bin/python3.12 --seed /opt/worker && \
    uv pip install --python /opt/worker/bin/python -e /opt/rw/robowild/robowild-harness setuptools==81.0.0
ENV OMNI_KIT_ALLOW_ROOT=1 WORKER_PYTHON=/opt/worker/bin/python
ENV PATH="/opt/rw/.venv/bin:${PATH}"

COPY . /tests/
RUN test -x /tests/test.sh && test -s /tests/pilot.py && test -s /tests/setup.json
