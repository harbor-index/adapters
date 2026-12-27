# ---- Stages shared by the agent image and the verifier image (identical text, so Docker reuses their layers) ----
# Interpreter: CPython 3.12.13 managed by uv, as in NextUnit-Bench runtime/Containerfile.
FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS python
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.11.12@sha256:3a59a3cdd5f7c217faa36e32dbc7fddbb0412889c2a0a5229f6d790e5a019dd7 /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_LINK_MODE=copy UV_INDEX_STRATEGY=unsafe-best-match \
    UV_HTTP_TIMEOUT=300 UV_CONCURRENT_DOWNLOADS=4 PYTHONDONTWRITEBYTECODE=1
RUN uv python install 3.12.13

# NextUnit-Bench v1.0 at a pinned commit; the benchmark definition is checked against its manifest hash.
FROM python AS source
RUN git clone --quiet https://github.com/JialingRichard/nextunit-bench.git /opt/nextunit-bench \
    && git -C /opt/nextunit-bench checkout --quiet --detach {{NEXTUNIT_COMMIT}} \
    && rm -rf /opt/nextunit-bench/.git \
    && cd /opt/nextunit-bench/nextunit/benchmark && sha256sum -c --strict --quiet MANIFEST.sha256 \
    && echo '{{MANIFEST_SHA256}}  MANIFEST.sha256' | sha256sum -c --strict --quiet

# The predictors' runtime: the 208 pinned packages of the paper ({{RUNTIME_VARIANT}} build of PyTorch, see runtime.lock).
FROM python AS runtime
COPY runtime.lock /opt/locks/runtime.lock
RUN uv venv --quiet --python 3.12.13 /opt/runtime \
    && VIRTUAL_ENV=/opt/runtime uv pip sync --quiet /opt/locks/runtime.lock

# Prepared data of {{DATASET}}: download from the recorded routes, verify the raw files, run the fixed converter and
# verify every prepared file against the shipped SHA-256 list (NextUnit-Bench FIELD_MANUAL.md, chapter 1).
FROM source AS data
COPY tools.lock /opt/nextunit-locks/tools.lock
RUN uv venv --quiet --python 3.12.13 /opt/tools \
    && VIRTUAL_ENV=/opt/tools uv pip sync --quiet /opt/nextunit-locks/tools.lock \
    && VIRTUAL_ENV=/opt/tools uv pip install --quiet --no-deps -e /opt/nextunit-bench
WORKDIR /opt/nextunit-bench
RUN /opt/tools/bin/python -m nextunit.data fetch '{{DATASET}}' --raw /data/raw --downloads /data/downloads \
    && /opt/tools/bin/python -m nextunit.data verify-raw '{{DATASET}}' --raw /data/raw \
    && /opt/tools/bin/python -m nextunit.data build '{{DATASET}}' --raw /data/raw --prepared /data/prepared \
    && /opt/tools/bin/python -m nextunit.data verify '{{DATASET}}' --prepared /data/prepared \
    && rm -rf /data/downloads /data/raw
# ---- end of shared stages ----
