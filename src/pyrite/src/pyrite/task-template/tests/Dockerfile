FROM python:3.11-slim
COPY . /tests/
RUN chmod +x /tests/test.sh && rm -f /tests/Dockerfile && mkdir -p /workspace /logs/verifier
WORKDIR /workspace
