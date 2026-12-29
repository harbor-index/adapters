FROM {docker_image}

WORKDIR /testbed

RUN curl -LsSf https://astral.sh/uv/0.7.13/install.sh | sh
RUN mkdir -p /logs /artifacts /opt /rules && chmod 777 /artifacts

COPY probe.sh /opt/probe.sh
COPY collect.sh /opt/collect.sh
RUN chmod +x /opt/probe.sh /opt/collect.sh
{rules_copy_block}
RUN PROBE_REPO_DIR=/testbed \
    PROBE_INSTANCE_ID="{instance_id}" \
    PROBE_BASE_COMMIT="{base_commit}" \
    PROBE_CREATED_AT="{created_at}" \
    RUN_CONDITION="{condition}" \
    RUN_MODEL="unknown" \
    RUN_FRAMEWORK="own-agent" \
    RUN_REASONING="default" \
    RUN_ATTEMPT="1" \
    RUN_DOCS_URL="{probe_docs_url}" \
    HARNESS_DIR=/opt \
    bash /opt/probe.sh && \
    chmod 644 /opt/probe.txt /opt/run_meta.sh /artifacts/probe.txt 2>/dev/null || true
