FROM --platform=linux/amd64 acciolyk/accio_bench@sha256:1e9cf5c72a56794175b7d06ece036b92e296e6b7e9e9a7fa244026f6acea3859

# Strip all baked mock sources, mock state directories, and benchmark private roots
# from the agent container so root inside `main` has zero access to mock internals.
RUN rm -rf /opt/mock_services /var/lib/mocksvc /benchmark \
    && mkdir -p /task /task/outputs /task/tmp /logs/agent /logs/verifier \
    && chmod 0777 /task /task/outputs /task/tmp /logs/agent /logs/verifier

COPY main_assets/ /usr/local/bin/
RUN chmod 0755 /usr/local/bin/cab-* {cli_chmod_targets} \
    && if [ -f /usr/bin/chromium ]; then sed -i 's/! grep -q .sse3\\|pni. \/proc\/cpuinfo/false/' /usr/bin/chromium; fi \
    && mkdir -p /root/.nvm && if [ ! -f /root/.nvm/nvm.sh ]; then printf 'nvm() {{ :; }}\n' > /root/.nvm/nvm.sh; fi

{workspace_copy_instruction}

WORKDIR /task
