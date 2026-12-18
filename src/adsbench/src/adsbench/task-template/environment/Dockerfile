FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

# Terminus-2 needs these before the offline session starts.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tmux=3.3a-3 asciinema=2.2.0-1 \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --home-dir /workspace --shell /bin/bash solver
WORKDIR /workspace
COPY inputs/ /workspace/inputs/
