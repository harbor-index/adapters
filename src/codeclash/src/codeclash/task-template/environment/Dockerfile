# Trusted control / separate verifier container. Learning code runs in native
# player containers managed by the host coordinator, never in this container.
FROM python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
WORKDIR /codeclash
COPY task-config.json /codeclash/task-config.json
# Seed the agent handoff only. An empty verifier directory alone cannot prove
# that Harbor successfully collected artifacts from a trial with no submission.
RUN mkdir -p /codeclash/evidence && cp /codeclash/task-config.json /codeclash/evidence/unsubmitted-task.json
