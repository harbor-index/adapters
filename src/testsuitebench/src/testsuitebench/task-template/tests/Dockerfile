# Verifier image for TestSuiteBench.
#
# Upstream grades a generated suite in the `task_patched` image: the task's
# cleanroom image plus the shared runtime layer
# (scripts/docker/programbench_image.Dockerfile at
# eth-sri/testsuitebench@{upstream_commit}, AGENT=none). This file rebuilds that
# image, then snapshots the cleanroom /workspace so every executable under test
# starts from the same fresh workspace, as upstream's fresh-container-per-run
# evaluation does.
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

# The grader's own Python lives in an isolated uv-managed interpreter so it
# never touches the task interpreter the generated suite runs under. Upstream
# requires junitparser>=3, which resolved to 5.0.3 at the pinned commit; 3.x
# reads a report whose root is a bare <testsuite> as having no tests.
COPY --from=ghcr.io/astral-sh/uv:0.7.13 /uv /usr/local/bin/uv
RUN UV_PYTHON_INSTALL_DIR=/opt/tsb/python uv venv --python 3.12 /opt/tsb/venv \
 && uv pip install --python /opt/tsb/venv/bin/python 'junitparser==5.0.3'

# Empty every copy of the reference executable the cleanroom image may carry
# (the names upstream's reference_isolation.REFERENCE_NAMES lists). A suite
# could otherwise compare ./executable against one to tell the reference from
# a mutant. Each is replaced by an empty file or directory of the same name, so
# directory listings stay as in upstream's image (some suites act on entries
# of /tmp).
RUN for p in /tmp/_inject_exe /tmp/programbench-executable-under-test /tmp/programbench_reference_executable* \
             /tmp/programbench_cleanroom/executable /tmp/programbench_cleanroom/executable_cov \
             /tmp/programbench_cleanroom/executable_nocov /tmp/programbench_cleanroom/_inject_exe \
             /tmp/programbench_cleanroom/.programbench-ground-truth \
             /tmp/programbench_cleanroom/.programbench-ground-truth-executable \
             /tmp/programbench_cleanroom/.programbench-mutant-executable \
             /tmp/programbench_cleanroom/programbench-executable-under-test \
             /tmp/programbench_cleanroom/programbench_reference_executable* \
             /workspace/executable_cov /workspace/executable_nocov /workspace/_inject_exe \
             /workspace/.programbench-ground-truth /workspace/.programbench-ground-truth-executable \
             /workspace/.programbench-mutant-executable /workspace/programbench-executable-under-test \
             /workspace/programbench_reference_executable*; do \
      if [ -d "$p" ] && [ ! -L "$p" ]; then find "$p" -mindepth 1 -delete; \
      elif [ -e "$p" ] || [ -L "$p" ]; then rm -f "$p" && : > "$p"; fi; \
    done

# Snapshot the cleanroom workspace (docs and supporting files; ./executable is
# replaced per run) and leave /workspace empty for the artifact handoff.
RUN mkdir -p /opt/tsb/pristine-workspace \
 && cp -a /workspace/. /opt/tsb/pristine-workspace/ \
 && rm -rf /opt/tsb/pristine-workspace/executable /opt/tsb/pristine-workspace/eval \
 && find /workspace -mindepth 1 -maxdepth 1 -exec rm -rf {} +

COPY . /tests/
RUN chmod +x /tests/test.sh && rm -f /tests/Dockerfile && rm -rf /tests/runtime

# Download the reference executable and mutants (pinned Hugging Face revisions)
# into the image, so grading runs with no network ([verifier].network_mode =
# "no-network"), as upstream evaluates with `--network none`. Test-time
# `pip install` calls in run.sh then fail fast and fall back to the preinstalled
# runtime instead of waiting on a blocked connection.
RUN /opt/tsb/venv/bin/python /tests/evaluate.py --prefetch
