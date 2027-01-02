# The agent's container. It holds the question's images and no grader or reference answer.
# python:3.12-slim, pinned so that every run uses the same image.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

WORKDIR /app

# The images are in a directory named after the task; adapter.py says why.
COPY */image* /app/
