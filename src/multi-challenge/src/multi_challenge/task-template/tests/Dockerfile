FROM python:3.13.3-slim-bookworm

WORKDIR /workspace

RUN pip install --no-cache-dir openai==1.68.2 pydantic==2.10.6

COPY test.sh judge.py ground_truth.json /tests/
RUN chmod +x /tests/test.sh
