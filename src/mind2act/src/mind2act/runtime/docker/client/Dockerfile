FROM node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS claude-code
RUN npm install -g @anthropic-ai/claude-code@2.1.332

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ARG APT_MIRROR=
RUN if [ -n "$APT_MIRROR" ]; then sed -i "s/deb.debian.org/$APT_MIRROR/g" /etc/apt/sources.list.d/debian.sources; fi \
    && apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl procps git \
    && rm -rf /var/lib/apt/lists/*

COPY --from=claude-code /usr/local/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe /usr/local/bin/claude
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN --mount=type=bind,source=docker/client/requirements.lock,target=/tmp/client-requirements.lock chmod +x /usr/local/bin/claude \
    && claude --version \
    && pip install --no-cache-dir --index-url "$PIP_INDEX_URL" --require-hashes -r /tmp/client-requirements.lock

COPY m2a_server/devices/ /opt/devices/
ENV PYTHONPATH=/opt/devices

WORKDIR /app
RUN ln -s /opt/devices /app/devices
