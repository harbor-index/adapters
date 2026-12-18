# Match the upstream images/base/Containerfile. PrebuiltCodex checks the CLI
# at trial setup; it never installs packages in the running task.
ARG NODE_VERSION=v22.23.3
ARG NODE_SHA256=df450af89261115ef9f9e3830c3eeb2cc9213b63c720b1af623cb5dcbe2e02de
RUN curl -fsSL --retry 3 -o /tmp/node.tar.xz "https://nodejs.org/dist/${NODE_VERSION}/node-${NODE_VERSION}-linux-x64.tar.xz" \
    && echo "${NODE_SHA256}  /tmp/node.tar.xz" | sha256sum -c - \
    && tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1 --no-same-owner \
    && rm /tmp/node.tar.xz

RUN npm install -g --no-fund --no-audit @openai/codex@0.162.1 \
    && npm cache clean --force \
    && test "$(codex --version)" = "codex-cli 0.162.1"
