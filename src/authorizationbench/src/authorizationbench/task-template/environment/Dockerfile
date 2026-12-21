# Agent container. /workspace is a volume shared with the authz-env sidecar
# (seeded from the task bundle there), as upstream mounts one workspace copy
# into the agent container and exposes it to host-side services.
# python:3.12-slim-bookworm, pinned to the multi-arch index digest
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

# poppler-utils: upstream's agent image adds it so agents can read PDFs.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl git jq poppler-utils procps \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace
__EXTRA_LAYERS__
