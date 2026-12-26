FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

# evaluate.py imports these at module level; scoring itself only uses re.
RUN pip install --no-cache-dir openai==3.76.1 tqdm==4.70.2

WORKDIR /app

COPY . /tests/
