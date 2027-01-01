FROM python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS runtime
ENV OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt /opt/
RUN --mount=type=bind,source=wheels,target=/wheels \
    if ls /wheels/*.whl >/dev/null 2>&1; then export PIP_NO_INDEX=1; fi && \
    python -m pip install --find-links=/wheels --no-cache-dir --only-binary=:all: --require-hashes -r /opt/requirements.txt

# Only the instrument service receives the upstream simulator and frozen tasks.
FROM runtime AS lab
WORKDIR /opt/opticslab
COPY upstream.tar.gz /tmp/
RUN tar -xzf /tmp/upstream.tar.gz --strip-components=1 && rm /tmp/upstream.tar.gz
COPY server.py public_response.py .
ENTRYPOINT ["python", "-u", "server.py"]

FROM runtime AS client
RUN useradd --create-home --shell /bin/bash scientist
COPY --chmod=755 lab.py /usr/local/bin/opticslab-client
WORKDIR /home/scientist
