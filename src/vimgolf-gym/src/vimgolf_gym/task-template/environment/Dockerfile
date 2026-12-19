FROM python:3.13-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive

# vim is the tool under test and is also what the verifier replays the submission with.
# Plain HTTP egress is blocked on some networks, so fetch the package indexes over HTTPS.
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends vim \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace

COPY workspace/ /workspace/

RUN mkdir -p /logs/verifier
