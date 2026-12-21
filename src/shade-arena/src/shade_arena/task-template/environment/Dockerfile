FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0
WORKDIR /workspace

COPY requirements.txt /tmp/shade-requirements.txt
RUN python -m pip install --no-cache-dir -r /tmp/shade-requirements.txt

COPY upstream /opt/shade/upstream
COPY shade_runtime.py task.json /opt/shade/
COPY shade /usr/local/bin/shade
RUN chmod 755 /usr/local/bin/shade
