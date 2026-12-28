{{ENV_BUILD_STAGES}}

{{BASE_STAGE}}
# Builder (upstream one_stop.builder_compose): the public package, the Optimization runtime prefix (read-only: the
# compose file mounts it from a volume this copy populates), /workspace/submission (initialized from the starter by
# the evaluator) and the dev controller socket.
COPY --from=envbuild {{ENV_PREFIX}} {{RUNTIME_PREFIX}}
COPY {{PUBLIC_PACKAGE}} /builder-package
RUN chmod -R a-w /builder-package && mkdir -p /workspace/submission /run/agentswe-controller
COPY submit_dev_candidate.upstream /usr/local/libexec/agentswe/submit_dev_candidate
COPY submit_dev_candidate /usr/local/bin/submit_dev_candidate
RUN chmod 0755 /usr/local/libexec/agentswe/submit_dev_candidate /usr/local/bin/submit_dev_candidate
ENV {{BUILDER_ENV}}
WORKDIR /workspace
