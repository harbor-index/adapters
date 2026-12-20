FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
WORKDIR /workspace
RUN apt-get update \
    && apt-get install -y --no-install-recommends tmux procps \
    && rm -rf /var/lib/apt/lists/*
# The conversation as OpenAI chat messages, exactly as upstream sends it to the model.
COPY messages.json /opt/agentif/messages.json
