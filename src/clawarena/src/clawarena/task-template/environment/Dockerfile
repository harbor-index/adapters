# Agent container: the scenario's Python stack plus the `quiz` client.
# The workspace (/app) is a volume filled by the quizmaster sidecar.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates git \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt
COPY quiz /usr/local/bin/quiz
RUN chmod 755 /usr/local/bin/quiz
ENV QUIZ_URL=http://quizmaster:8000
WORKDIR /app
