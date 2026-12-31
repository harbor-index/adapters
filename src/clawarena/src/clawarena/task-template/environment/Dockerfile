# Agent container: the scenario's Python stack plus the `quiz` client.
# The workspace (/app) is a volume filled by the quizmaster sidecar.
# python:3.12-slim, pinned (multi-arch index digest, 2026-12-30)
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates git \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt
COPY quiz /usr/local/bin/quiz
RUN chmod 755 /usr/local/bin/quiz
ENV QUIZ_URL=http://quizmaster:8000
WORKDIR /app
