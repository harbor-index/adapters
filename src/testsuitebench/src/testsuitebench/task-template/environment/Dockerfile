# Agent image for TestSuiteBench (spec-only test generation).
#
# Mirrors upstream's single runtime image (scripts/docker/programbench_image.Dockerfile
# at eth-sri/testsuitebench@{upstream_commit}) with AGENT=none: Harbor installs the
# agent itself. The verifier image (tests/Dockerfile) applies the same runtime
# layer, so a suite written here sees the same packages when it is graded.
FROM {cleanroom_image}

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git gnupg util-linux \
  && rm -rf /var/lib/apt/lists/*

COPY runtime/apt-flock-wrapper.sh /usr/local/libexec/programbench-apt-flock
RUN chmod 0755 /usr/local/libexec/programbench-apt-flock \
  && ln -sf /usr/local/libexec/programbench-apt-flock /usr/local/bin/apt \
  && ln -sf /usr/local/libexec/programbench-apt-flock /usr/local/bin/apt-get

ARG NODE_MAJOR=24
RUN install -d -m 0755 /etc/apt/keyrings \
  && curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key \
       | gpg --dearmor -o /etc/apt/keyrings/nodesource.gpg \
  && echo "deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_${NODE_MAJOR}.x nodistro main" \
       > /etc/apt/sources.list.d/nodesource.list \
  && apt-get update \
  && apt-get install -y --no-install-recommends nodejs \
  && rm -rf /var/lib/apt/lists/* \
  && node --version

COPY runtime/pip-constraints.txt /opt/programbench/constraints.txt
ENV PIP_CONSTRAINT=/opt/programbench/constraints.txt
COPY runtime/eval-runtime-requirements.txt /opt/programbench/requirements.txt
RUN python3 -m pip install -q -r /opt/programbench/requirements.txt

COPY runtime/ /tmp/programbench-runtime/
RUN if [ -f /tmp/programbench-runtime/eval_deps.sh ]; then \
        bash /tmp/programbench-runtime/eval_deps.sh; \
    fi \
 && rm -rf /tmp/programbench-runtime

ENV PATH=/root/.local/bin:${PATH}
ENV NPM_CONFIG_UPDATE_NOTIFIER=false
ENV NO_UPDATE_NOTIFIER=1
ENV DISABLE_AUTOUPDATER=1
ENV DISABLE_TELEMETRY=1
ENV IS_SANDBOX=1

# Spec-only staging (upstream reference_isolation.solve_workspace_setup with
# mode="spec-only"): remove every reference artifact and the cleanroom
# workspace, then stage the task's specification directory (spec.md and any
# fixtures it references), as upstream's --spec-dir staging does.
RUN rm -rf /workspace/executable /workspace/executable_cov /workspace/executable_nocov \
      /workspace/_inject_exe /workspace/.git /workspace/programbench_reference_executable* \
      /tmp/programbench_cleanroom /tmp/_inject_exe /tmp/programbench-executable-under-test \
  && mkdir -p /workspace \
  && find /workspace -mindepth 1 -maxdepth 1 -exec rm -rf {} +
COPY spec/ /workspace/
WORKDIR /workspace
