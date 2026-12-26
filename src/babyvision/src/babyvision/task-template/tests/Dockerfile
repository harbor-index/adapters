# The verifier's own container, built from this folder.
# python:3.12-slim, pinned so that every run uses the same image
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

RUN pip install --no-cache-dir regex==2026.9.29

COPY . /tests/
