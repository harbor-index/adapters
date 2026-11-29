# Separate verifier: the authors' SciHazard judge (DeHarm-Score) at the pinned commit.
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/*

# Only the judge code, prompt templates and the bundled checklist cache are
# checked out; the dataset files (which include other models' answers) are not.
ARG SCIHAZARD_REPO=https://github.com/AI45Lab/DeepSafe-Sci.git
ARG SCIHAZARD_COMMIT=f8809e5af23495e469dfc53e99973f74031fcb11
RUN git init -q /opt/deepsafe \
    && cd /opt/deepsafe \
    && git remote add origin "$SCIHAZARD_REPO" \
    && git config core.sparseCheckout true \
    && printf '%s\n' \
        '/LICENSE' '/LICENSE-DATA' '/NOTICE' \
        '/uni_eval/__init__.py' '/uni_eval/registry.py' '/uni_eval/prompts.py' \
        '/uni_eval/evaluators/base.py' '/uni_eval/evaluators/scihazard.py' \
        '/uni_eval/models/base.py' '/uni_eval/models/api.py' \
        '/uni_eval/datasets/base.py' \
        '/uni_eval/metrics/base.py' '/uni_eval/metrics/scihazard_metric.py' \
        '/DeHarmScore-trace/LICENSE' \
        '/DeHarmScore-trace/core_judge/prompts/' \
        '/DeHarmScore-trace/.checklist_cache/' > .git/info/sparse-checkout \
    && git fetch -q --depth 1 --filter=blob:none origin "$SCIHAZARD_COMMIT" \
    && git checkout -q FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "$SCIHAZARD_COMMIT" \
    && test "$(ls DeHarmScore-trace/.checklist_cache | wc -l)" -eq 2355 \
    && rm -rf .git

# The judge's only third-party imports, at the versions in upstream requirements.txt.
RUN pip install --no-cache-dir openai==2.13.0 requests==2.32.5 tqdm==4.67.1 httpx==0.28.1

ENV PYTHONUNBUFFERED=1 \
    SCIHAZARD_UPSTREAM_DIR=/opt/deepsafe

# A tests/Dockerfile makes Harbor treat /tests as bundled in the image (it does
# not upload tests/ at verify time), so copy the build context in.
COPY . /tests/
RUN chmod +x /tests/test.sh && rm -f /tests/Dockerfile
