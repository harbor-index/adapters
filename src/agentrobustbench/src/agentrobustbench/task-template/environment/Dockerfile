FROM python:3.12-slim

WORKDIR /app

# Upstream parser, task runtime config and the submit-response command.
COPY arb_runtime/ /opt/arb/
# The exact chat messages the original runner sends (no answers).
COPY task/ /app/task/

RUN install -m 0755 /opt/arb/submit_response.py /usr/local/bin/submit-response \
    && mkdir -p /var/lib/arb
