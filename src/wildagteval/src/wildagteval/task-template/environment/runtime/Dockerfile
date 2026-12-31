FROM python:3.10-slim

# Upstream's conda environment (environment.yml) pins these versions.
RUN pip install --no-cache-dir pyyaml==6.0.2 freezegun==1.5.5 python-dateutil==2.9.0.post0 six==1.17.0

# Upstream WildAGTEval at the pinned commit. Only what the turn-level evaluator
# and analyzer need is kept: the API environments and their data, the
# complexity configs, the prompt files, and the 300 evaluation conversations.
ARG WILDAGTEVAL_COMMIT={upstream_commit}
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && git clone --quiet https://github.com/Demon-JieHao/WildAGTEval.git /opt/wildagteval \
    && git -C /opt/wildagteval checkout --quiet "${WILDAGTEVAL_COMMIT}" \
    && cd /opt/wildagteval \
    && rm -rf .git results API_NoComplexity imgs API_Complexity/results \
       API_Complexity/llm_judge_system API_Complexity/function_uncertainty_references \
    && find API_Complexity/atomic_conversation_units -mindepth 1 -maxdepth 1 ! -name success_conversations -exec rm -rf {} + \
    && find API_Complexity/atomic_conversation_units/success_conversations -mindepth 1 -maxdepth 1 ! -name Combined_transformed -exec rm -rf {} + \
    && find . -name __pycache__ -prune -exec rm -rf {} + \
    && apt-get purge -y git && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WILDAGT_UPSTREAM=/opt/wildagteval/API_Complexity

COPY server.py settle.py /opt/wildagt/
EXPOSE 8000
CMD ["python3", "/opt/wildagt/server.py"]
