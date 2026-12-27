FROM docker:28.4.0-dind AS docker
FROM ghcr.io/astral-sh/uv:0.10.9 AS uv
FROM python:3.13-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends git iproute2 iptables \
    && rm -rf /var/lib/apt/lists/*

# Take the Engine and CLI binaries without the DinD entrypoint, which enables TCP.
COPY --from=docker /usr/local/bin/docker /usr/local/bin/dockerd \
    /usr/local/bin/containerd /usr/local/bin/containerd-shim-runc-v2 \
    /usr/local/bin/docker-init /usr/local/bin/docker-proxy /usr/local/bin/runc \
    /usr/local/bin/
COPY --from=docker /usr/local/libexec/docker/cli-plugins/ /usr/local/libexec/docker/cli-plugins/
COPY --from=uv /uv /usr/local/bin/uv

WORKDIR /opt/testprism
RUN revision=7f1a5b6e5031a141e207e41da9484438ab4bda61 \
    && git init \
    && git fetch --depth=1 https://github.com/TestPrism/TestPrism.git "$revision" \
    && git checkout --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "$revision" \
    && uv sync --locked --no-dev --no-cache --python /usr/local/bin/python3

COPY test.sh replay.py /tests/
COPY data/ /tests/data/
