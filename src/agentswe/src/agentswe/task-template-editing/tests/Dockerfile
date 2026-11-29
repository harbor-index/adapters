ARG DOCKER_REGISTRY=docker.io
{{BASE_STAGE}}
# Separate verifier: reads the Result the evaluator's formal run published (its run directory arrives as a Harbor
# artifact at the same path) with upstream's own rules for an unscored run.
COPY upstream {{UPSTREAM_ROOT}}
COPY agentswe_editing /opt/agentswe-editing/agentswe_editing
ENV PYTHONPATH=/opt/agentswe-editing \
    PYTHONDONTWRITEBYTECODE=1 \
    AGENTSWE_HOME={{HOME}} \
    AGENTSWE_UPSTREAM_ROOT={{UPSTREAM_ROOT}} \
    AGENTSWE_TASK_ID={{TASK_ID}}
# A bundled separate verifier owns /tests: Harbor does not upload tests/ into it.
COPY test.sh /tests/test.sh
RUN chmod 0755 /tests/test.sh && mkdir -p /var/agentswe-editing
WORKDIR /var/agentswe-editing
