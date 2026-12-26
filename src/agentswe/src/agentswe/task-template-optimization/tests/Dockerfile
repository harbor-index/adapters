{{ENV_BUILD_STAGES}}

{{RUNTIME_STAGES}}
{{BASE_STAGE}}
# Separate verifier: the evaluator image with the held-out cases. The frozen delivery and the dev controller's run
# directory arrive as Harbor artifacts.
COPY --from=envbuild {{ENV_PREFIX}} {{RUNTIME_PREFIX}}
{{RUNTIME_COPIES}}RUN useradd --uid 10001 --create-home agentswe-candidate && groupadd --gid 10002 agentswe-loopback \
 && useradd --uid 10003 --no-create-home --shell /usr/sbin/nologin agentswe-sidecar{{RUNTIME_LAYOUT}}
COPY upstream {{UPSTREAM_ROOT}}
COPY agentswe_harbor /opt/agentswe-harbor/agentswe_harbor
COPY bin /opt/agentswe-harbor/bin
# Held-out cases, evaluator assets and staged jobs stay unreadable to the agents under test, which run unprivileged.
RUN chmod 0700 {{UPSTREAM_ROOT}} && chmod 0755 /opt/agentswe-harbor/bin/* \
 && mkdir -p {{BENCHMARK_ROOT}} && ln -s {{TASK_DIR}}/benchmark {{BENCHMARK_LINK}}
# The image has no system Python: this runtime runs on the Optimization Python runtime, as upstream runs one_stop.py.
# settings.py names the family's runner directory AGENTSWE_CREATION_SHARED.
ENV OPTIMIZATION_PYTHON={{RUNTIME_PREFIX}}/bin/python \
    PYTHONPATH=/opt/agentswe-harbor \
    PYTHONDONTWRITEBYTECODE=1 \
    AGENTSWE_HARBOR_ROOT=/opt/agentswe-harbor \
    AGENTSWE_TASK_DIR={{TASK_DIR}} \
    AGENTSWE_CREATION_SHARED={{UPSTREAM_ROOT}}/runners/optimization \
    AGENTSWE_PROVIDER_BROKER_DIR={{UPSTREAM_ROOT}}/broker \
    AGENTSWE_CANDIDATE_ENV_PREFIX={{RUNTIME_PREFIX}} \
    AGENTSWE_OPTIMIZATION_BENCHMARK_ROOT={{BENCHMARK_ROOT}} \
    AGENTSWE_SNAPSHOTS={{SNAPSHOTS}} \
    AGENTSWE_STANDALONE_PYTHON312=/python \
    AGENTSWE_SLOT_IMAGE={{SLOT_IMAGE}}
RUN mkdir -p /var/agentswe /workspace
# A bundled separate verifier owns /tests: Harbor does not upload tests/ into it.
COPY test.sh /tests/test.sh
RUN chmod 0755 /tests/test.sh
WORKDIR /var/agentswe
