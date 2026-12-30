# Original LOCA-bench side of the parity experiment. Build from the adapter directory:
#   docker build -f parity/Dockerfile -t loca-bench-original .
FROM node:22-slim AS node

FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git \
    && rm -rf /var/lib/apt/lists/*

# Same tool versions as the Harbor tasks
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && npm install -g \
        @modelcontextprotocol/server-filesystem@2026.1.14 \
        @modelcontextprotocol/server-memory@2026.1.26

COPY parity/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Same installer and version as Harbor's claude-code agent
ARG CLAUDE_CODE_VERSION=2.1.352
RUN curl -fsSL https://downloads.claude.ai/claude-code-releases/bootstrap.sh \
        | bash -s -- ${CLAUDE_CODE_VERSION}

COPY parity/claude-code-parity.patch /tmp/patches/
COPY src/loca_bench/task-template/tests/patches/ /tmp/patches/
RUN git init -q /opt/loca-bench && cd /opt/loca-bench \
    && git fetch -q --depth 1 https://github.com/hkust-nlp/LOCA-bench.git 8b6fac49d9edd92922593e703b74ea255357c3ec \
    && git checkout -q FETCH_HEAD \
    && git apply /tmp/patches/*.patch

# Upstream starts some servers with uv and uvx, which would fetch the newest packages.
ENV UV_EXCLUDE_NEWER=2026-04-30T00:00:00Z
RUN uv --directory /opt/loca-bench/mcp_convert sync -q \
    && uv tool install -q cli-mcp-server==0.2.5 \
    && uv tool install -q pdf-tools-mcp==0.1.4

# Same Claude Code settings as Harbor
ENV LOCA_CLAUDE_CLI=/root/.local/bin/claude \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
    IS_SANDBOX=1 \
    LOCA_AGENT_TIMEOUT_SEC=7200 \
    ENABLE_TOOL_SEARCH=false \
    CLAUDE_CODE_MCP_STARTUP_WAIT_MS=120000 \
    MCP_SERVER_CONNECTION_BATCH_SIZE=10 \
    MCP_TIMEOUT=120000 \
    PYTHONPATH=/opt/loca-bench

COPY parity/run_original.py /srv/run_original.py
WORKDIR /opt/loca-bench
ENTRYPOINT ["python", "/srv/run_original.py"]
