FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive
ENV TZ=UTC

# ── System packages, databases, and Python 3.12 ──────────────────────
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl wget git vim nano unzip jq ripgrep ca-certificates gnupg lsb-release \
        software-properties-common \
        build-essential pkg-config libssl-dev libffi-dev \
        postgresql postgresql-client libpq-dev \
        redis-server sqlite3 libsqlite3-dev nginx \
        tmux \
        sudo locales tzdata \
    && add-apt-repository -y ppa:deadsnakes/ppa \
    && apt-get update && apt-get install -y --no-install-recommends \
        python3.12 python3.12-venv python3.12-dev \
    && update-alternatives --install /usr/bin/python3 python3 /usr/bin/python3.12 1 \
    && update-alternatives --install /usr/bin/python python /usr/bin/python3.12 1 \
    && curl -sS https://bootstrap.pypa.io/get-pip.py | python3.12 \
    && locale-gen en_US.UTF-8 \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

ENV LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8

# ── Node.js 20 LTS ───────────────────────────────────────────────────
RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y nodejs \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

# ── Node tooling and agent CLIs ──────────────────────────────────────
RUN npm install -g \
        pnpm yarn typescript ts-node \
        @playwright/cli@0.1.24 \
        @anthropic-ai/claude-code@2.1.221 \
        @openai/codex \
        @google/gemini-cli

# ── Python packages and agent CLIs ───────────────────────────────────
RUN pip install --no-cache-dir --ignore-installed \
        flask fastapi uvicorn[standard] django \
        requests httpx aiohttp \
        sqlalchemy psycopg2-binary redis pymongo \
        celery \
        pytest black ruff \
        playwright==1.65.2 \
        openhands

# ── Browser used by `playwright-cli open` ─────────────────────────────
# Google provides this Linux package for amd64. On arm64, use the native
# Chromium bundled with Playwright, configured below after installation.
RUN case "$(dpkg --print-architecture)" in \
        amd64) wget -q -O /tmp/chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb \
            && apt-get update && apt-get install -y /tmp/chrome.deb \
            && apt-get clean && rm -rf /var/lib/apt/lists/* /tmp/chrome.deb ;; \
        arm64) ;; \
        *) echo "Unsupported browser architecture" >&2; exit 1 ;; \
    esac

# ── Playwright browsers and skills ───────────────────────────────────
RUN playwright-cli install-browser --with-deps chromium \
    && playwright install chromium \
    && playwright-cli install --skills claude --global \
    && playwright-cli install --skills agents --global

# Keep the existing amd64 browser selection. The CLI's global config also
# applies to `docker exec` and to workspaces copied into a fresh container.
RUN if [ "$(dpkg --print-architecture)" = arm64 ]; then \
        mkdir -p /root/.playwright \
        && node -e 'const p = require(require.resolve("playwright", {paths: [process.argv[1]]})); console.log(JSON.stringify({browser: {browserName: "chromium", launchOptions: {executablePath: p.chromium.executablePath()}}}));' "$(npm root -g)/@playwright/cli" \
            > /root/.playwright/cli.config.json; \
    fi

# Maps to Playwright's `chromiumSandbox: false`, i.e. launch Chrome with
ENV PLAYWRIGHT_MCP_SANDBOX=false

WORKDIR /workspace

CMD ["/bin/bash"]
