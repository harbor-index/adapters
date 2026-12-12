FROM de-bench-upgrade-runtime-locked:5dcfc2b
COPY codex codex-code-mode-host /usr/local/bin/
RUN rm -rf /work && mkdir /work && codex --version
ENV CODEX_HOME=/installed-agent/codex-home
WORKDIR /work
