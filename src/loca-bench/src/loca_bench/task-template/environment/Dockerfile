FROM node:22-slim AS node

FROM python:3.12-slim

# Only the workspace tools live here. The benchmark's generators, app data and expected
# results are kept in the loca-services container.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git \
    && rm -rf /var/lib/apt/lists/*

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && npm install -g \
        @modelcontextprotocol/server-filesystem@2026.1.14 \
        @modelcontextprotocol/server-memory@2026.1.26

COPY requirements.txt /tmp/requirements.txt
RUN python3 -m venv /opt/loca-tools/venv \
    && /opt/loca-tools/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt \
    && ln -s /opt/loca-tools/venv/bin/uv /usr/local/bin/uv

RUN git init -q /tmp/loca && cd /tmp/loca \
    && git fetch -q --depth 1 https://github.com/hkust-nlp/LOCA-bench.git @@REPO_COMMIT@@ \
    && git checkout -q FETCH_HEAD \
    && cp -r gem/tools/mcp_server/python_execute gem/tools/mcp_server/claim_done /opt/loca-tools/ \
    && rm -rf /tmp/loca

WORKDIR /loca/task/agent_workspace
