ARG DOCKER_REGISTRY=docker.io
{{IMAGE_STAGES}}{{BASE_STAGE}}
# Upstream's uv for the environments its setup builds on the evaluation host (editing_agentloop_v1.ensure_uv).
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN python3 -m venv /tmp/uv-venv \
 && /tmp/uv-venv/bin/pip install -q --index-url "$PIP_INDEX_URL" uv=={{UV_VERSION}} \
 && mkdir -p {{HOME}}/tools/uv-pkg/bin && cp /tmp/uv-venv/bin/uv {{HOME}}/tools/uv-pkg/bin/uv && rm -rf /tmp/uv-venv
COPY upstream {{UPSTREAM_ROOT}}
COPY agentswe_editing/__init__.py agentswe_editing/paths.py agentswe_editing/setup.py agentswe_editing/images.json /opt/agentswe-editing/agentswe_editing/
# Upstream's setup of the task (agentswe setup): the Editing control plane and the task trees rendered into
# AGENTSWE_HOME, the task's a0 and environments, the release source snapshot and the readiness audit.
{{SETUP_ARGS}}
ARG AGENTSWE_PIP_INDEX_URL=$PIP_INDEX_URL
ARG NPM_REGISTRY
ARG NODE_DIST_URL
ARG CONDA_FORGE_URL
ARG CFT_BASE_URL
ARG PLAYWRIGHT_DOWNLOAD_HOST
RUN AGENTSWE_HOME={{HOME}} AGENTSWE_PROFILE={{PROFILE}} AGENTSWE_NPM_REGISTRY=$NPM_REGISTRY \
    AGENTSWE_NODE_DIST_URL=$NODE_DIST_URL AGENTSWE_CONDA_CHANNEL=$CONDA_FORGE_URL AGENTSWE_CFT_BASE_URL=$CFT_BASE_URL \
    AGENTSWE_PLAYWRIGHT_DOWNLOAD_HOST=$PLAYWRIGHT_DOWNLOAD_HOST PYTHONPATH=/opt/agentswe-editing \
    python3 -m agentswe_editing.setup {{TASK_ID}}
{{IMAGE_COPIES}}# The systemd, Docker and Harbor commands of the evaluation host: transient scopes in the evaluator's cgroup v2
# subtree, bubblewrap containers, and no Harbor of its own (the Builder is the trial's agent).
COPY agentswe_editing /opt/agentswe-editing/agentswe_editing
COPY bin /opt/agentswe-editing/bin
RUN chmod 0755 /opt/agentswe-editing/bin/* \
 && ln -s /opt/agentswe-editing/bin/systemd-run /usr/bin/systemd-run \
 && ln -s /opt/agentswe-editing/bin/systemctl /usr/bin/systemctl \
 && ln -s /opt/agentswe-editing/bin/docker /usr/bin/docker \
 && mkdir -p {{HOME}}/harbor/venv-site/bin && cp /opt/agentswe-editing/bin/harbor {{HARBOR_BIN}} \
 && mkdir -p /var/agentswe-editing
ENV PYTHONPATH=/opt/agentswe-editing \
    PYTHONDONTWRITEBYTECODE=1 \
    AGENTSWE_HOME={{HOME}} \
    AGENTSWE_UPSTREAM_ROOT={{UPSTREAM_ROOT}} \
    AGENTSWE_TASK_ID={{TASK_ID}}
WORKDIR /var/agentswe-editing
CMD ["python3", "-m", "agentswe_editing.server"]
