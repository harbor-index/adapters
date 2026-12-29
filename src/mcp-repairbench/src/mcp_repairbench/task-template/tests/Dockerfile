{{BASE_AND_RUN}}
{{VERIFIER_WARMUP}}
# Separate verifier sandbox: only the evaluator toolchain plus the upstream evaluator itself.
# With a tests/Dockerfile the image owns /tests, so copy the whole build context there.
# The agent's /workspace/repo is handed over as an artifact at verification time.
COPY . /tests/
RUN chmod +x /tests/test.sh && rm -f /tests/Dockerfile

WORKDIR /workspace
