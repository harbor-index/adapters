ARG DOCKER_REGISTRY=docker.io
{{BASE_STAGE}}
# Builder: upstream's Builder image. Upstream's one-stop mounts the Builder task it generates (package, worktree,
# submission directory, controller socket, submit commands) into this container; the evaluator publishes that task
# into two shared volumes when the session starts, and these paths lead there.
COPY with_builder_env.py /usr/local/libexec/agentswe/with_builder_env.py
COPY builder-commands /tmp/builder-commands
RUN {{BUILDER_LAYOUT}} \
 && rm -rf /tmp/builder-commands
WORKDIR {{WORKDIR}}
