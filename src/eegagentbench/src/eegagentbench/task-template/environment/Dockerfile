FROM python:3.12-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# The upstream package is used by the verifier, and the MCP client by the oracle.
# The recording is not in this container.
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

# Public scenario and tool list, read by the parity agent (no labels, no data paths).
COPY scenario.jsonl tools.yaml /opt/eeg/

WORKDIR /app
