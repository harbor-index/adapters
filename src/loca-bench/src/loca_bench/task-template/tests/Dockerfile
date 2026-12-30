FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY patches /tmp/patches
RUN git init -q /opt/loca-bench && cd /opt/loca-bench \
    && git fetch -q --depth 1 https://github.com/hkust-nlp/LOCA-bench.git @@REPO_COMMIT@@ \
    && git checkout -q FETCH_HEAD \
    && git apply /tmp/patches/*.patch && rm -rf .git

COPY . /tests/
