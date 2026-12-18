FROM {image}
USER root
WORKDIR /
RUN rm -rf /workspace{extras} && mkdir -p /workspace && chmod 1777 /workspace
COPY start.md /workspace/start.md
WORKDIR /workspace
{cleanup}
