FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN useradd --create-home --shell /bin/bash agent
WORKDIR /workspace
RUN mkdir scratch home .harness && python3 -m venv .venv && \
    .venv/bin/python -m pip install --no-cache-dir setuptools==81.0.0 numpy==1.26.4 Pillow==12.3.0 && \
    chown -R agent:agent scratch home .harness .venv
COPY install_workspace.py claude_hook.py /opt/robowild/
RUN echo 'cd -- /workspace' > /opt/robowild/shell-start.sh
