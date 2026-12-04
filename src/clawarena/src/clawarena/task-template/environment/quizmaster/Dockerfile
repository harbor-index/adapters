# Quizmaster sidecar: upstream ClawArena (MIT) + this scenario's data, hidden from the agent.
# Checks run here, on the shared workspace, so it carries the same Python stack as the agent.
# Upstream's loop, scoring and report need only the standard library; jsonschema is used
# by hil_s1's schema check when present (stricter validation).
FROM python:3.12-slim
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt jsonschema==4.23.0 \
    && rm /tmp/requirements.txt \
    && useradd --system --no-create-home --shell /usr/sbin/nologin checker
COPY clawarena_src/ /opt/clawarena/src/clawarena/
COPY data/ /opt/clawarena/data/
COPY server.py verifier_token /opt/clawarena/
# Checks run as `checker` (they may execute agent-written code): nothing under
# /opt/clawarena (questions, answer keys, updates, upstream code, results, token) is
# readable by it; server.py stages each check's own eval files in a temporary directory.
RUN chmod 700 /opt/clawarena && chmod 600 /opt/clawarena/verifier_token
ENV PYTHONPATH=/opt/clawarena/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    CLAWARENA_SCENARIO={task_id} CLAWARENA_WORKSPACE_ROOT=/ws
CMD ["python", "/opt/clawarena/server.py"]
