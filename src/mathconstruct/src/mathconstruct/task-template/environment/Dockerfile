FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    numpy==2.2.3 \
    scipy==1.15.2 \
    sympy==1.13.3 \
    pandas==2.2.3 \
    pydantic==2.10.6 \
    loguru==0.7.3 \
    antlr4-python3-runtime==4.11

WORKDIR /workspace
