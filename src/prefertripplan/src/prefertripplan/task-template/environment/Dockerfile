# Identical for every task, so one build is shared by the whole dataset.
FROM python:3.10-slim-bookworm@sha256:5be5aaecb962a41567bc8041f1e9e3432cb085b037fe057f9a562630b2e4b370

ENV PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir numpy==1.26.4 pandas==2.2.3 requests==2.32.3 tqdm==4.67.1

# Override with a mirror if huggingface.co is unreachable; the archive hash is checked either way.
ARG HF_ENDPOINT=https://huggingface.co
WORKDIR /opt/tripdb
COPY build_db.py ./
RUN python build_db.py "$HF_ENDPOINT" && rm build_db.py

COPY _paths.py db_tools.py schemas.py tripdb.py ./
RUN chmod +x tripdb.py && ln -s /opt/tripdb/tripdb.py /usr/local/bin/tripdb

WORKDIR /app
