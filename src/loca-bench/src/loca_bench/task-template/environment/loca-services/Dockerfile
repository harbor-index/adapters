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

# The apps run as this user and must not reach the generators or the answers.
RUN useradd --system --uid 990 loca && chmod 700 /opt/loca-bench/gem /opt/loca-bench/task-configs

COPY serve.py task_config.json /srv/loca/
RUN chmod 700 /srv/loca

CMD ["python3", "/srv/loca/serve.py"]
