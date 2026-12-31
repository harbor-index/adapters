# Verifier image. It runs in a separate container from the agent
# ([verifier].environment_mode = "separate"), so the agent cannot read the constraints or
# change the grader. Harbor copies /workspace/response.txt in before grading.
# Pins: the upstream evaluator imports openai/httpx/requests/tqdm/filelock; a few upstream
# code checks import `regex`.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN pip install --no-cache-dir \
        openai==3.52.0 httpx==0.28.1 requests==2.34.2 tqdm==4.70.1 filelock==4.2.10 \
        regex==2026.11.15
COPY . /tests/
RUN chmod +x /tests/test.sh && rm -f /tests/Dockerfile
