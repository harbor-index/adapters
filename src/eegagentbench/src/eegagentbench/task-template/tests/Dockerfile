FROM python:3.12-slim-bookworm

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

COPY . /tests/
RUN rm /tests/Dockerfile /tests/requirements.txt
