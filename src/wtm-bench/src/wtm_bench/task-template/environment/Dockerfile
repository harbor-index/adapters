FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c
RUN pip install --no-cache-dir openpyxl==3.1.5 pandas==3.1.1 numpy==2.5.5 formulas==1.3.4
WORKDIR /workspace
COPY executor.py replay.py /opt/wtm/
COPY WTM-CODE-LICENSE WTM-DATA-LICENSE /opt/wtm/
ENV PYTHONUTF8=1
