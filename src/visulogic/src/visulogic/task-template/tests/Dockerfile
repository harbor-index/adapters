# The verifier's container. The agent never runs here; only /app/answer.txt is copied in.
# python:3.12-slim, pinned so that every run uses the same image.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

WORKDIR /app

COPY LICENSE-VisuLogic-Eval test.sh upstream_extract.py verify.py /tests/
# The reference answer is in a directory named after the task; adapter.py says why.
COPY */task_data.json /tests/
